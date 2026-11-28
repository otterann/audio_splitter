"""Kontroler łączący główne okno PySide6 z przypadkiem użycia i wątkami roboczymi."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from audio_splitter.application.ports import CancellationToken
from audio_splitter.application.split_audio import SplitAudioUseCase
from audio_splitter.domain.models import (
    DEFAULT_DURATION_TEXT,
    DEFAULT_SEPARATOR,
    AudioProbeInfo,
    DomainError,
    SplitRequest,
    SplitResult,
    ValidationError,
)
from audio_splitter.domain.naming import build_preview_filename, validate_separator
from audio_splitter.domain.validation import estimate_parts_count, parse_mm_ss
from audio_splitter.ui.desktop.workers import ProbeWorker, SplitWorker


@dataclass(frozen=True, slots=True)
class FormEvaluation:
    """Bieżąca ocena formularza do aktualizacji podglądu, liczby części i komunikatów."""

    preview_filename: str
    estimated_parts: int | None
    validation_error: str | None
    can_start: bool


class MainWindowController(QObject):
    """Zarządza stanem wybranego pliku, walidacją formularza i pojedynczym zadaniem w tle."""

    probe_started = Signal(Path)
    probe_completed = Signal(object)  # AudioProbeInfo
    probe_error = Signal(str, str)  # (message, hint)
    split_started = Signal()
    split_progress = Signal(object)  # SplitProgress
    split_completed = Signal(object)  # SplitResult

    def __init__(self, use_case: SplitAudioUseCase, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._use_case = use_case
        self._probed_info: AudioProbeInfo | None = None
        self._probe_error_message: str | None = None
        self._probe_worker: ProbeWorker | None = None
        self._split_worker: SplitWorker | None = None

    @property
    def probed_info(self) -> AudioProbeInfo | None:
        return self._probed_info

    @property
    def is_splitting(self) -> bool:
        return self._split_worker is not None and self._split_worker.isRunning()

    @property
    def is_probing(self) -> bool:
        return self._probe_worker is not None and self._probe_worker.isRunning()

    def select_input_file(self, path: Path) -> None:
        """Rozpoczyna asynchroniczną walidację i odczyt czasu trwania wybranego pliku."""
        if self.is_splitting:
            return

        if self._probe_worker is not None and self._probe_worker.isRunning():
            self._probe_worker.wait(2000)

        self._probed_info = None
        self._probe_error_message = None
        self.probe_started.emit(path)

        worker = ProbeWorker(self._use_case, path)
        worker.probe_succeeded.connect(self._on_probe_succeeded)
        worker.probe_failed.connect(self._on_probe_failed)
        self._probe_worker = worker
        worker.start()

    def _on_probe_succeeded(self, info: AudioProbeInfo) -> None:
        self._probed_info = info
        self._probe_error_message = None
        self.probe_completed.emit(info)

    def _on_probe_failed(self, message: str, hint: str) -> None:
        self._probed_info = None
        self._probe_error_message = message
        self.probe_error.emit(message, hint)

    def evaluate_form(
        self,
        *,
        duration_text: str = DEFAULT_DURATION_TEXT,
        separator_text: str = DEFAULT_SEPARATOR,
        output_dir_text: str = "",
    ) -> FormEvaluation:
        """Oblicza podgląd nazwy, przewidywaną liczbę części oraz ewentualny błąd walidacji."""
        input_path = self._probed_info.path if self._probed_info is not None else None

        sep_error: str | None = None
        try:
            validate_separator(separator_text)
        except ValidationError as exc:
            sep_error = exc.user_message

        duration_seconds: int | None = None
        duration_error: str | None = None
        try:
            duration_seconds = parse_mm_ss(duration_text)
        except ValidationError as exc:
            duration_error = exc.user_message

        estimated_parts: int | None = None
        split_calc_error: str | None = None
        if self._probed_info is not None and duration_seconds is not None:
            try:
                estimated_parts = estimate_parts_count(
                    self._probed_info.duration_seconds,
                    duration_seconds,
                )
            except DomainError as exc:
                split_calc_error = exc.user_message

        preview = build_preview_filename(
            input_path,
            separator_text,
            total_parts=estimated_parts or 1,
        )

        if self._probe_error_message:
            return FormEvaluation(
                preview_filename=preview,
                estimated_parts=None,
                validation_error=self._probe_error_message,
                can_start=False,
            )

        first_error = duration_error or sep_error or split_calc_error
        if first_error:
            return FormEvaluation(
                preview_filename=preview,
                estimated_parts=None,
                validation_error=first_error,
                can_start=False,
            )

        has_output_dir = bool(output_dir_text.strip())
        can_start = (
            not self.is_splitting
            and not self.is_probing
            and self._probed_info is not None
            and estimated_parts is not None
            and has_output_dir
        )
        return FormEvaluation(
            preview_filename=preview,
            estimated_parts=estimated_parts,
            validation_error=None,
            can_start=can_start,
        )

    def start_split(
        self,
        *,
        duration_text: str,
        separator_text: str,
        output_dir_text: str,
    ) -> str | None:
        """Waliduje formularz i uruchamia wątek dzielenia. Zwraca tekst błędu, jeśli zablokowano."""
        if self.is_splitting:
            return "Trwa już aktywne zadanie dzielenia."

        if self._probed_info is None:
            return (
                self._probe_error_message
                or "Wybierz najpierw prawidłowy plik audio (.mp3 lub .m4a)."
            )

        cleaned_dir = output_dir_text.strip()
        if not cleaned_dir:
            return "Wskaż folder docelowy dla podzielonych części."

        try:
            segment_seconds = parse_mm_ss(duration_text)
            validate_separator(separator_text)
            estimate_parts_count(self._probed_info.duration_seconds, segment_seconds)
        except DomainError as exc:
            return exc.user_message

        request = SplitRequest(
            input_path=self._probed_info.path,
            output_dir=Path(cleaned_dir),
            segment_seconds=float(segment_seconds),
            separator=separator_text,
        )

        token = CancellationToken()
        worker = SplitWorker(
            use_case=self._use_case,
            request=request,
            probed_info=self._probed_info,
            cancel_token=token,
        )
        worker.progress_changed.connect(self.split_progress.emit)
        worker.split_finished.connect(self._on_split_finished)
        self._split_worker = worker
        self.split_started.emit()
        worker.start()
        return None

    def _on_split_finished(self, result: SplitResult) -> None:
        self.split_completed.emit(result)

    def cancel_split(self) -> None:
        """Żąda natychmiastowego zatrzymania aktywnego procesu dzielenia."""
        if self._split_worker is not None and self._split_worker.isRunning():
            self._split_worker.request_cancel()

    def cancel_and_wait(self, timeout_ms: int = 10000) -> None:
        """Bezpiecznie przerywa aktywne zadanie i czeka na posprzątanie plików tymczasowych."""
        if self._probe_worker is not None and self._probe_worker.isRunning():
            self._probe_worker.wait(2000)

        if self._split_worker is not None and self._split_worker.isRunning():
            self._split_worker.request_cancel()
            self._split_worker.wait(timeout_ms)
