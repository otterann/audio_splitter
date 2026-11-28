"""Przypadek użycia dzielenia pliku audio na części."""

from __future__ import annotations

import logging
from pathlib import Path

from audio_splitter.application.ports import (
    AudioProbePort,
    AudioSplitterBackendPort,
    CancellationToken,
    FileSystemPort,
    ProgressCallback,
)
from audio_splitter.domain.models import (
    MIN_TAIL_SECONDS,
    AudioProbeInfo,
    CollisionDuringSplitError,
    DomainError,
    SplitExecutionError,
    SplitOutcomeStatus,
    SplitPlan,
    SplitProgress,
    SplitRequest,
    SplitResult,
    ValidationError,
)
from audio_splitter.domain.naming import resolve_series_output_paths, validate_separator
from audio_splitter.domain.validation import (
    calculate_segment_times,
    validate_codec_for_extension,
    validate_input_extension,
)

logger = logging.getLogger(__name__)

_DISK_SPACE_SAFETY_FACTOR = 1.05
_DISK_SPACE_EXTRA_BYTES = 2 * 1024 * 1024


class OperationCancelledException(Exception):
    """Wewnętrzny sygnał przerwania zadania na żądanie użytkownika."""


class SplitAudioUseCase:
    """Orkiestruje walidację wejścia, przygotowanie planu i bezpieczne dzielenie pliku."""

    def __init__(
        self,
        *,
        probe_port: AudioProbePort,
        splitter_port: AudioSplitterBackendPort,
        fs_port: FileSystemPort,
        min_tail_seconds: float = MIN_TAIL_SECONDS,
    ) -> None:
        self._probe_port = probe_port
        self._splitter_port = splitter_port
        self._fs_port = fs_port
        self._min_tail_seconds = min_tail_seconds

    def inspect_input(self, input_path: Path) -> AudioProbeInfo:
        """Waliduje dostępność i format pliku oraz odczytuje informacje przez ffprobe."""
        self._fs_port.validate_readable_file(input_path)
        ext = validate_input_extension(input_path)
        info = self._probe_port.probe(input_path)
        validate_codec_for_extension(ext, info.codec_name)
        return info

    def prepare_plan(
        self,
        request: SplitRequest,
        *,
        probed_info: AudioProbeInfo | None = None,
    ) -> SplitPlan:
        """Buduje kompletny plan podziału i dobiera bezkolizyjne nazwy wyjściowe."""
        ext = validate_input_extension(request.input_path)
        validate_separator(request.separator)

        info = probed_info if probed_info is not None else self.inspect_input(request.input_path)
        validate_codec_for_extension(ext, info.codec_name)

        segment_times = calculate_segment_times(
            info.duration_seconds,
            request.segment_seconds,
            min_tail_seconds=self._min_tail_seconds,
        )
        total_parts = len(segment_times) + 1

        effective_base, planned_outputs = resolve_series_output_paths(
            base_name=request.input_path.stem,
            separator=request.separator,
            extension=request.input_path.suffix,
            total_parts=total_parts,
            output_dir=request.output_dir,
            path_exists=self._fs_port.path_exists,
        )

        return SplitPlan(
            input_info=info,
            output_dir=request.output_dir,
            segment_seconds=request.segment_seconds,
            separator=request.separator,
            segment_times=segment_times,
            effective_base_name=effective_base,
            planned_outputs=planned_outputs,
        )

    def execute(
        self,
        request: SplitRequest,
        *,
        probed_info: AudioProbeInfo | None = None,
        cancel_token: CancellationToken | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> SplitResult:
        """Wykonuje podział nagrania i zwraca jawny wynik (sukces, anulowanie lub błąd)."""
        token = cancel_token if cancel_token is not None else CancellationToken()
        created_files: list[Path] = []
        work_dir: Path | None = None
        plan: SplitPlan | None = None

        try:
            logger.info(
                "Rozpoczynanie zadania dzielenia: input=%s, output_dir=%s, segment_s=%s, sep=%r",
                request.input_path,
                request.output_dir,
                request.segment_seconds,
                request.separator,
            )

            input_size = self._fs_port.validate_readable_file(request.input_path)
            plan = self.prepare_plan(request, probed_info=probed_info)

            if plan.input_info.path.resolve() in {p.resolve() for p in plan.planned_outputs}:
                raise ValidationError(
                    "Nazwa pliku wynikowego koliduje z plikiem źródłowym. "
                    "Zmień separator lub folder."
                )

            required_bytes = int(input_size * _DISK_SPACE_SAFETY_FACTOR) + _DISK_SPACE_EXTRA_BYTES
            work_dir = self._fs_port.ensure_writable_output_dir(request.output_dir, required_bytes)

            # Ponowne sprawdzenie kolizji po utworzeniu katalogu docelowego
            effective_base, planned_outputs = resolve_series_output_paths(
                base_name=request.input_path.stem,
                separator=request.separator,
                extension=request.input_path.suffix,
                total_parts=plan.total_parts,
                output_dir=request.output_dir,
                path_exists=self._fs_port.path_exists,
            )
            plan = SplitPlan(
                input_info=plan.input_info,
                output_dir=plan.output_dir,
                segment_seconds=plan.segment_seconds,
                separator=plan.separator,
                segment_times=plan.segment_times,
                effective_base_name=effective_base,
                planned_outputs=planned_outputs,
            )

            logger.info(
                "Plan podziału gotowy: parts=%d, segment_times=%s, base=%r, work_dir=%s",
                plan.total_parts,
                plan.segment_times,
                plan.effective_base_name,
                work_dir,
            )

            if token.is_cancelled():
                raise OperationCancelledException()

            def handle_segment_closed(segment_index: int, temp_segment_path: Path) -> None:
                if segment_index >= len(plan.planned_outputs):
                    logger.warning(
                        "Pominięto nieoczekiwany dodatkowy segment #%d (%s)",
                        segment_index,
                        temp_segment_path,
                    )
                    return
                target_path = plan.planned_outputs[segment_index]
                self._fs_port.move_without_overwrite(temp_segment_path, target_path)
                created_files.append(target_path)
                logger.info(
                    "Zapisano część %d/%d: %s",
                    segment_index + 1,
                    plan.total_parts,
                    target_path,
                )

            def handle_progress(progress: SplitProgress) -> None:
                if on_progress is not None:
                    updated = SplitProgress(
                        processed_seconds=progress.processed_seconds,
                        total_seconds=progress.total_seconds,
                        current_part=min(
                            plan.total_parts, max(len(created_files) + 1, progress.current_part)
                        ),
                        total_parts=plan.total_parts,
                        completed_parts=len(created_files),
                        percent=progress.percent,
                        message=progress.message,
                    )
                    on_progress(updated)

            if on_progress is not None:
                on_progress(
                    SplitProgress(
                        processed_seconds=0.0,
                        total_seconds=plan.input_info.duration_seconds,
                        current_part=1,
                        total_parts=plan.total_parts,
                        completed_parts=0,
                        percent=0.0,
                        message=f"Dzielenie nagrania – część 1 z {plan.total_parts}…",
                    )
                )

            self._splitter_port.split_segments(
                input_path=request.input_path,
                work_dir=work_dir,
                extension=request.input_path.suffix,
                segment_times=plan.segment_times,
                total_duration=plan.input_info.duration_seconds,
                total_parts=plan.total_parts,
                cancel_token=token,
                on_segment_closed=handle_segment_closed,
                on_progress=handle_progress,
            )

            if token.is_cancelled():
                raise OperationCancelledException()

            if len(created_files) != plan.total_parts:
                raise SplitExecutionError(
                    f"Utworzono {len(created_files)} z {plan.total_parts} planowanych części. "
                    "Strumień audio mógł być niekompletny lub uszkodzony.",
                    remediation_hint=(
                        "Sprawdź integralność pliku źródłowego i szczegóły w pliku logu."
                    ),
                )

            for output_file in created_files:
                if not self._fs_port.path_exists(output_file) or output_file.stat().st_size == 0:
                    raise SplitExecutionError(
                        f"Weryfikacja pliku wynikowego nie powiodła się: {output_file.name}",
                        remediation_hint="Sprawdź dostępność dysku docelowego oraz plik logu.",
                    )

            if on_progress is not None:
                on_progress(
                    SplitProgress(
                        processed_seconds=plan.input_info.duration_seconds,
                        total_seconds=plan.input_info.duration_seconds,
                        current_part=plan.total_parts,
                        total_parts=plan.total_parts,
                        completed_parts=len(created_files),
                        percent=100.0,
                        message=f"Zakończono pomyślnie ({len(created_files)} części).",
                    )
                )

            logger.info(
                "Zadanie zakończone sukcesem: utworzono %d plików w %s",
                len(created_files),
                request.output_dir,
            )
            return SplitResult(
                status=SplitOutcomeStatus.SUCCESS,
                created_files=tuple(created_files),
                output_dir=request.output_dir,
                total_planned_parts=plan.total_parts,
                message=f"Podział zakończony pomyślnie. Utworzono plików: {len(created_files)}.",
            )

        except OperationCancelledException:
            planned_count = plan.total_parts if plan is not None else 0
            completed_count = len(created_files)
            logger.info(
                "Zadanie anulowane przez użytkownika. Zachowano ukończonych części: %d/%d",
                completed_count,
                planned_count,
            )
            if completed_count > 0:
                cancel_msg = (
                    f"Zadanie anulowane – wynik jest częściowy. "
                    f"Zachowano gotowych części: {completed_count} z {planned_count}."
                )
            else:
                cancel_msg = "Zadanie zostało anulowane przed ukończeniem pierwszej części."
            return SplitResult(
                status=SplitOutcomeStatus.CANCELLED,
                created_files=tuple(created_files),
                output_dir=request.output_dir,
                total_planned_parts=planned_count,
                message=cancel_msg,
            )

        except CollisionDuringSplitError as exc:
            planned_count = plan.total_parts if plan is not None else 0
            logger.error("Kolizja nazwy pliku w trakcie pracy: %s", exc, exc_info=True)
            return SplitResult(
                status=SplitOutcomeStatus.ERROR,
                created_files=tuple(created_files),
                output_dir=request.output_dir,
                total_planned_parts=planned_count,
                message=exc.user_message,
                remediation_hint=exc.remediation_hint
                or (
                    f"Zachowano już utworzone części ({len(created_files)}). "
                    "Usuń kolidujący plik lub wybierz inny folder docelowy."
                ),
            )

        except DomainError as exc:
            planned_count = plan.total_parts if plan is not None else 0
            logger.error("Błąd zadania dzielenia: %s", exc, exc_info=True)
            return SplitResult(
                status=SplitOutcomeStatus.ERROR,
                created_files=tuple(created_files),
                output_dir=request.output_dir,
                total_planned_parts=planned_count,
                message=exc.user_message,
                remediation_hint=exc.remediation_hint,
                diagnostic_details=str(exc),
            )

        finally:
            if work_dir is not None:
                self._fs_port.cleanup_work_dir(work_dir)
