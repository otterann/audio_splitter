"""Wątki robocze Qt wykonujące analizę ffprobe i dzielenie poza wątkiem GUI."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from audio_splitter.application.ports import CancellationToken
from audio_splitter.application.split_audio import SplitAudioUseCase
from audio_splitter.domain.models import (
    AudioProbeInfo,
    DomainError,
    SplitOutcomeStatus,
    SplitRequest,
    SplitResult,
)

logger = logging.getLogger(__name__)


class ProbeWorker(QThread):
    """Wątek analizujący wybrany plik audio bez blokowania okna aplikacji."""

    probe_succeeded = Signal(object)  # AudioProbeInfo
    probe_failed = Signal(str, str)  # (message, remediation_hint)

    def __init__(self, use_case: SplitAudioUseCase, input_path: Path) -> None:
        super().__init__()
        self._use_case = use_case
        self._input_path = input_path

    def run(self) -> None:
        try:
            info: AudioProbeInfo = self._use_case.inspect_input(self._input_path)
            self.probe_succeeded.emit(info)
        except DomainError as exc:
            self.probe_failed.emit(exc.user_message, exc.remediation_hint or "")
        except Exception as exc:
            logger.exception("Nieoczekiwany błąd podczas analizy pliku %s", self._input_path)
            self.probe_failed.emit(
                f"Wystąpił nieoczekiwany błąd podczas odczytu pliku: {exc}",
                "Szczegóły diagnostyczne zapisano w lokalnym pliku logu.",
            )


class SplitWorker(QThread):
    """Wątek wykonujący zadanie dzielenia pliku audio i raportujący postęp."""

    progress_changed = Signal(object)  # SplitProgress
    split_finished = Signal(object)  # SplitResult

    def __init__(
        self,
        *,
        use_case: SplitAudioUseCase,
        request: SplitRequest,
        probed_info: AudioProbeInfo | None,
        cancel_token: CancellationToken,
    ) -> None:
        super().__init__()
        self._use_case = use_case
        self._request = request
        self._probed_info = probed_info
        self._cancel_token = cancel_token

    @property
    def cancel_token(self) -> CancellationToken:
        return self._cancel_token

    def request_cancel(self) -> None:
        self._cancel_token.cancel()

    def run(self) -> None:
        try:
            result = self._use_case.execute(
                self._request,
                probed_info=self._probed_info,
                cancel_token=self._cancel_token,
                on_progress=lambda prog: self.progress_changed.emit(prog),
            )
            self.split_finished.emit(result)
        except Exception as exc:
            logger.exception("Nieoczekiwany błąd wątku dzielenia dla %s", self._request.input_path)
            fallback = SplitResult(
                status=SplitOutcomeStatus.ERROR,
                created_files=(),
                output_dir=self._request.output_dir,
                total_planned_parts=0,
                message=f"Nieoczekiwany błąd podczas dzielenia nagrania: {exc}",
                remediation_hint=(
                    "Sprawdź plik logu w %LOCALAPPDATA%\\AudioSplitter\\logs\\app.log."
                ),
                diagnostic_details=str(exc),
            )
            self.split_finished.emit(fallback)
