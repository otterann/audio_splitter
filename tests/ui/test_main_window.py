"""Testy interfejsu użytkownika PySide6 (pytest-qt)."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon

from audio_splitter.application.ports import (
    CancellationToken,
    ProgressCallback,
    SegmentClosedCallback,
)
from audio_splitter.application.split_audio import SplitAudioUseCase
from audio_splitter.domain.models import (
    DEFAULT_DURATION_TEXT,
    DEFAULT_SEPARATOR,
    SHORT_FILE_VALIDATION_MESSAGE,
    AudioProbeInfo,
)
from audio_splitter.infrastructure.platform.windows.paths import (
    LocalFileSystemAdapter,
    get_icon_path,
)
from audio_splitter.ui.desktop.controller import MainWindowController
from audio_splitter.ui.desktop.main_window import CLOSE_CONFIRM_MESSAGE, MainWindow


class UiFakeProbe:
    def __init__(self, duration_seconds: float = 4200.0, codec: str = "mp3") -> None:
        self.duration_seconds = duration_seconds
        self.codec = codec

    def probe(self, input_path: Path) -> AudioProbeInfo:
        return AudioProbeInfo(
            path=input_path,
            duration_seconds=self.duration_seconds,
            codec_name=self.codec,
            container_format="mp3",
        )


class UiControlledBackend:
    def __init__(self, block_on_second_part: bool = False) -> None:
        self.block_on_second_part = block_on_second_part
        self.entered_second_part = threading.Event()
        self._release = threading.Event()

    def split_segments(
        self,
        *,
        input_path: Path,
        work_dir: Path,
        extension: str,
        segment_times: tuple[float, ...],
        total_duration: float,
        total_parts: int,
        cancel_token: CancellationToken,
        on_segment_closed: SegmentClosedCallback,
        on_progress: ProgressCallback | None = None,
    ) -> None:
        cancel_token.register_callback(self._release.set)
        for idx in range(total_parts):
            if idx == 1 and self.block_on_second_part:
                (work_dir / f"partial_{idx}{extension}").write_bytes(b"unfinished")
                self.entered_second_part.set()
                self._release.wait(timeout=10.0)
                if cancel_token.is_cancelled():
                    return

            seg = work_dir / f"seg_{idx:06d}{extension}"
            seg.write_bytes(b"audio-bytes")
            on_segment_closed(idx, seg)


def _build_window(
    qtbot: object,
    *,
    duration_seconds: float = 4200.0,
    block_on_second_part: bool = False,
) -> tuple[MainWindow, UiControlledBackend]:
    backend = UiControlledBackend(block_on_second_part=block_on_second_part)
    use_case = SplitAudioUseCase(
        probe_port=UiFakeProbe(duration_seconds=duration_seconds),
        splitter_port=backend,
        fs_port=LocalFileSystemAdapter(),
    )
    controller = MainWindowController(use_case)
    icon = QIcon(str(get_icon_path()))
    window = MainWindow(controller, app_icon=icon)
    qtbot.addWidget(window)  # type: ignore[attr-defined]
    window.show()
    return window, backend


class TestMainWindowUi:
    def test_initial_defaults_and_icon(self, qtbot: object) -> None:
        window, _ = _build_window(qtbot)
        assert window.duration_edit.text() == DEFAULT_DURATION_TEXT == "30:00"
        assert window.separator_edit.text() == DEFAULT_SEPARATOR == "_part_"
        assert not window.start_button.isEnabled()
        assert not window.cancel_button.isEnabled()
        assert not window.windowIcon().isNull()

    def test_file_selection_populates_folder_preview_and_parts(
        self, qtbot: object, tmp_path: Path
    ) -> None:
        window, _ = _build_window(qtbot, duration_seconds=4200.0)  # 70 min -> 3 części po 30:00
        sample = tmp_path / "wyklad_ekonomia.mp3"
        sample.write_bytes(b"ID3-sample-audio")

        with qtbot.waitSignal(window._controller.probe_completed, timeout=3000):  # type: ignore[attr-defined]
            window.load_file_path(sample)

        assert window.output_dir_edit.text() == str(tmp_path)
        assert window.preview_value_label.text() == "wyklad_ekonomia_part_01.mp3"
        assert "3" in window.parts_count_label.text()
        assert window.start_button.isEnabled()

    def test_empty_separator_and_forbidden_windows_chars_blocked(
        self, qtbot: object, tmp_path: Path
    ) -> None:
        window, _ = _build_window(qtbot, duration_seconds=4200.0)
        sample = tmp_path / "spotkanie.mp3"
        sample.write_bytes(b"ID3-sample-audio")

        with qtbot.waitSignal(window._controller.probe_completed, timeout=3000):  # type: ignore[attr-defined]
            window.load_file_path(sample)

        window.separator_edit.clear()
        assert window.separator_edit.text() == ""
        assert window.preview_value_label.text() == "spotkanie01.mp3"
        assert window.start_button.isEnabled()

        qtbot.keyClicks(window.separator_edit, 'a:b*c?d<e>f"g/h\\i|j')  # type: ignore[attr-defined]
        assert window.separator_edit.text() == "abcdefghij"
        assert window.preview_value_label.text() == "spotkanieabcdefghij01.mp3"

    def test_short_file_shows_exact_validation_message_and_disables_start(
        self, qtbot: object, tmp_path: Path
    ) -> None:
        window, _ = _build_window(qtbot, duration_seconds=1200.0)  # 20 min < 30:00
        sample = tmp_path / "krotkie.mp3"
        sample.write_bytes(b"ID3-sample-audio")

        with qtbot.waitSignal(window._controller.probe_completed, timeout=3000):  # type: ignore[attr-defined]
            window.load_file_path(sample)

        assert not window.start_button.isEnabled()
        assert window.status_banner_label.isVisible()
        assert SHORT_FILE_VALIDATION_MESSAGE in window.status_banner_label.text()

        # Zmiana na 00:59 również blokuje start komunikatem walidacji
        window.duration_edit.setText("00:59")
        assert not window.start_button.isEnabled()
        assert window.status_banner_label.isVisible()

    def test_full_split_flow_and_cancel_and_close_confirmation(
        self, qtbot: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # 1. Pełny sukces
        window, _ = _build_window(qtbot, duration_seconds=3700.0, block_on_second_part=False)
        sample = tmp_path / "seminarium.mp3"
        sample.write_bytes(b"ID3-sample-audio")

        with qtbot.waitSignal(window._controller.probe_completed, timeout=3000):  # type: ignore[attr-defined]
            window.load_file_path(sample)

        out_dir = tmp_path / "wyniki_ui"
        window.output_dir_edit.setText(str(out_dir))

        with qtbot.waitSignal(window._controller.split_completed, timeout=5000):  # type: ignore[attr-defined]
            qtbot.mouseClick(window.start_button, Qt.MouseButton.LeftButton)  # type: ignore[attr-defined]

        assert window.open_output_button.isVisible()
        assert "Gotowe:" in window.status_banner_label.text()
        assert (out_dir / "seminarium_part_01.mp3").is_file()
        assert (out_dir / "seminarium_part_02.mp3").is_file()

        # 2. Zamknięcie okna (X) w trakcie aktywnego dzielenia – najpierw odmowa, potem zgoda
        win_active, backend_active = _build_window(
            qtbot, duration_seconds=5000.0, block_on_second_part=True
        )
        with qtbot.waitSignal(win_active._controller.probe_completed, timeout=3000):  # type: ignore[attr-defined]
            win_active.load_file_path(sample)

        cancel_dir = tmp_path / "wyniki_close"
        win_active.output_dir_edit.setText(str(cancel_dir))
        qtbot.mouseClick(win_active.start_button, Qt.MouseButton.LeftButton)  # type: ignore[attr-defined]
        assert backend_active.entered_second_part.wait(timeout=3.0)
        assert (
            CLOSE_CONFIRM_MESSAGE
            == "Trwa dzielenie nagrania. Przerwać zadanie i zamknąć aplikację?"
        )

        # Odmowa zamknięcia -> zadanie trwa nadal
        monkeypatch.setattr(win_active, "_confirm_close_during_split", lambda: False)
        assert win_active.close() is False
        assert win_active._controller.is_splitting is True

        # Potwierdzenie zamknięcia -> zadanie bezpiecznie anulowane i temp usunięty
        monkeypatch.setattr(win_active, "_confirm_close_during_split", lambda: True)
        assert win_active.close() is True
        assert win_active._controller.is_splitting is False
        assert (cancel_dir / "seminarium_part_01.mp3").is_file()
        assert not any(p.name.startswith(".audio_splitter_tmp_") for p in cancel_dir.iterdir())
