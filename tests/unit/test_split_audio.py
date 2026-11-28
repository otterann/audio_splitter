"""Testy jednostkowe przypadku użycia SplitAudioUseCase, logowania i wyszukiwania FFmpeg."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest

from audio_splitter.application.ports import (
    CancellationToken,
    ProgressCallback,
    SegmentClosedCallback,
)
from audio_splitter.application.split_audio import SplitAudioUseCase
from audio_splitter.domain.models import (
    AudioProbeInfo,
    SplitExecutionError,
    SplitOutcomeStatus,
    SplitRequest,
)
from audio_splitter.infrastructure.platform.windows import paths as win_paths
from audio_splitter.infrastructure.platform.windows.paths import LocalFileSystemAdapter
from audio_splitter.logging_config import LOG_BACKUP_COUNT, MAX_LOG_BYTES, configure_logging


class FakeProbeAdapter:
    def __init__(self, duration: float = 15.0, codec: str = "mp3") -> None:
        self.duration = duration
        self.codec = codec

    def probe(self, input_path: Path) -> AudioProbeInfo:
        return AudioProbeInfo(
            path=input_path,
            duration_seconds=self.duration,
            codec_name=self.codec,
            container_format="mp3",
        )


class FakeSplitterBackend:
    def __init__(self, mode: str = "success", inject_collision_at: int | None = None) -> None:
        self.mode = mode
        self.inject_collision_at = inject_collision_at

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
        for idx in range(total_parts):
            if self.mode == "cancel_after_first" and idx == 1:
                # Pozostaw niedokończony plik tymczasowy dla części 2 i anuluj
                (work_dir / f"incomplete_{idx}{extension}").write_bytes(b"partial")
                cancel_token.cancel()
                return

            if self.mode == "fail_after_first" and idx == 1:
                (work_dir / f"broken_{idx}{extension}").write_bytes(b"partial")
                raise SplitExecutionError("Symulowany błąd strumienia FFmpeg.")

            if self.inject_collision_at == idx:
                # Ktoś utworzył plik docelowy w trakcie działania zadania
                colliding = work_dir.parent / f"{input_path.stem}_part_{idx + 1:02d}{extension}"
                colliding.write_bytes(b"external_file")

            seg = work_dir / f"seg_{idx:06d}{extension}"
            seg.write_bytes(f"audio-part-{idx}".encode())
            on_segment_closed(idx, seg)

            if self.mode == "incomplete_count" and idx == 0:
                return


class TestSplitAudioUseCase:
    def _create_source(self, folder: Path, name: str = "wyklad.mp3") -> Path:
        src = folder / name
        src.write_bytes(b"ID3-fake-mp3-content" * 20)
        return src

    def test_successful_split_creates_all_parts_and_cleans_work_dir(self, tmp_path: Path) -> None:
        src = self._create_source(tmp_path)
        out_dir = tmp_path / "wynik"

        use_case = SplitAudioUseCase(
            probe_port=FakeProbeAdapter(duration=15.4, codec="mp3"),
            splitter_port=FakeSplitterBackend(mode="success"),
            fs_port=LocalFileSystemAdapter(),
        )
        result = use_case.execute(
            SplitRequest(input_path=src, output_dir=out_dir, segment_seconds=5.0)
        )

        assert result.status == SplitOutcomeStatus.SUCCESS
        assert len(result.created_files) == 3
        assert [p.name for p in result.created_files] == [
            "wyklad_part_01.mp3",
            "wyklad_part_02.mp3",
            "wyklad_part_03.mp3",
        ]
        assert not any(p.name.startswith(".audio_splitter_tmp_") for p in out_dir.iterdir())

    def test_backend_error_never_reports_success_and_cleans_temp(self, tmp_path: Path) -> None:
        src = self._create_source(tmp_path)
        out_dir = tmp_path / "wynik"

        use_case = SplitAudioUseCase(
            probe_port=FakeProbeAdapter(duration=15.0, codec="mp3"),
            splitter_port=FakeSplitterBackend(mode="fail_after_first"),
            fs_port=LocalFileSystemAdapter(),
        )
        result = use_case.execute(
            SplitRequest(input_path=src, output_dir=out_dir, segment_seconds=5.0)
        )

        assert result.status == SplitOutcomeStatus.ERROR
        assert "Symulowany błąd" in result.message
        assert [p.name for p in result.created_files] == ["wyklad_part_01.mp3"]
        assert not any(p.name.startswith(".audio_splitter_tmp_") for p in out_dir.iterdir())

    def test_mid_run_collision_aborts_without_overwriting_and_keeps_completed(
        self, tmp_path: Path
    ) -> None:
        src = self._create_source(tmp_path)
        out_dir = tmp_path / "wynik"

        use_case = SplitAudioUseCase(
            probe_port=FakeProbeAdapter(duration=15.0, codec="mp3"),
            splitter_port=FakeSplitterBackend(mode="success", inject_collision_at=1),
            fs_port=LocalFileSystemAdapter(),
        )
        result = use_case.execute(
            SplitRequest(input_path=src, output_dir=out_dir, segment_seconds=5.0)
        )

        assert result.status == SplitOutcomeStatus.ERROR
        assert (out_dir / "wyklad_part_02.mp3").read_bytes() == b"external_file"
        assert [p.name for p in result.created_files] == ["wyklad_part_01.mp3"]
        assert not (out_dir / "wyklad_part_03.mp3").exists()

    def test_cancellation_keeps_completed_parts_and_removes_temp_dir(self, tmp_path: Path) -> None:
        src = self._create_source(tmp_path)
        out_dir = tmp_path / "wynik"
        token = CancellationToken()

        use_case = SplitAudioUseCase(
            probe_port=FakeProbeAdapter(duration=15.0, codec="mp3"),
            splitter_port=FakeSplitterBackend(mode="cancel_after_first"),
            fs_port=LocalFileSystemAdapter(),
        )
        result = use_case.execute(
            SplitRequest(input_path=src, output_dir=out_dir, segment_seconds=5.0),
            cancel_token=token,
        )

        assert result.status == SplitOutcomeStatus.CANCELLED
        assert "częściowy" in result.message
        assert [p.name for p in result.created_files] == ["wyklad_part_01.mp3"]
        assert not any(p.name.startswith(".audio_splitter_tmp_") for p in out_dir.iterdir())

    def test_incomplete_segment_count_fails_verification(self, tmp_path: Path) -> None:
        src = self._create_source(tmp_path)
        out_dir = tmp_path / "wynik"

        use_case = SplitAudioUseCase(
            probe_port=FakeProbeAdapter(duration=15.0, codec="mp3"),
            splitter_port=FakeSplitterBackend(mode="incomplete_count"),
            fs_port=LocalFileSystemAdapter(),
        )
        result = use_case.execute(
            SplitRequest(input_path=src, output_dir=out_dir, segment_seconds=5.0)
        )

        assert result.status == SplitOutcomeStatus.ERROR


class TestPlatformAndLogging:
    def test_rotating_log_handler_configuration(self, tmp_path: Path) -> None:
        log_file = tmp_path / "logs" / "app.log"
        configured = configure_logging(log_file)
        assert configured == log_file

        pkg_logger = logging.getLogger("audio_splitter")
        rotating = [h for h in pkg_logger.handlers if isinstance(h, RotatingFileHandler)]
        assert len(rotating) == 1
        assert rotating[0].maxBytes == MAX_LOG_BYTES == 5 * 1024 * 1024
        assert rotating[0].backupCount == LOG_BACKUP_COUNT == 3

        pkg_logger.info("Testowy wpis diagnostyczny z polskimi znakami: ąęćłńóśźż")
        for h in rotating:
            h.flush()
        assert log_file.is_file()
        assert "ąęćłńóśźż" in log_file.read_text(encoding="utf-8")

    def test_frozen_mode_uses_only_bundled_ffmpeg(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(win_paths, "is_frozen_app", lambda: True)
        monkeypatch.setattr(win_paths, "get_executable_dir", lambda: tmp_path)
        monkeypatch.setattr(win_paths, "get_meipass_dir", lambda: None)

        # Brak lokalnych binariów -> nie wolno sięgać do C:\ffmpeg\bin ani PATH
        with pytest.raises(SplitExecutionError):
            win_paths.resolve_ffmpeg_binaries()

        # Po dodaniu lokalnych binariów obok .exe wyszukiwanie działa
        (tmp_path / "ffmpeg.exe").write_bytes(b"MZ")
        (tmp_path / "ffprobe.exe").write_bytes(b"MZ")
        ffmpeg_p, ffprobe_p = win_paths.resolve_ffmpeg_binaries()
        assert ffmpeg_p == tmp_path / "ffmpeg.exe"
        assert ffprobe_p == tmp_path / "ffprobe.exe"
