"""Wykonywanie podziału strumienia audio przez ffmpeg.exe (-f segment -c copy)."""

from __future__ import annotations

import logging
import subprocess
import threading
from pathlib import Path

from audio_splitter.application.ports import (
    CancellationToken,
    ProgressCallback,
    SegmentClosedCallback,
)
from audio_splitter.domain.models import SplitExecutionError
from audio_splitter.infrastructure.ffmpeg.probe import SUBPROCESS_FLAGS
from audio_splitter.infrastructure.ffmpeg.progress import (
    build_split_progress,
    parse_ffmpeg_out_time_seconds,
)

logger = logging.getLogger(__name__)


def format_segment_times_arg(segment_times: tuple[float, ...]) -> str:
    """Formatuje listę punktów cięcia w sekundach do argumentu -segment_times."""
    formatted: list[str] = []
    for point in segment_times:
        text = f"{point:.6f}".rstrip("0").rstrip(".")
        formatted.append(text if text else "0")
    return ",".join(formatted)


class FfmpegSplitterBackend:
    """Implementacja AudioSplitterBackendPort uruchamiająca ffmpeg.exe bez rekompresji."""

    def __init__(self, ffmpeg_path: Path) -> None:
        self._ffmpeg_path = ffmpeg_path

    @property
    def binary_path(self) -> Path:
        return self._ffmpeg_path

    def build_command(
        self,
        *,
        input_path: Path,
        work_dir: Path,
        extension: str,
        segment_times: tuple[float, ...],
        segment_list_path: Path,
    ) -> list[str]:
        ext = extension if extension.startswith(".") else f".{extension}"
        segment_pattern = work_dir / f"seg_%06d{ext}"

        command: list[str] = [
            str(self._ffmpeg_path),
            "-hide_banner",
            "-nostdin",
            "-y",
            "-i",
            str(input_path),
            "-map",
            "0:a:0",
            "-vn",
            "-sn",
            "-dn",
            "-map_metadata",
            "0",
            "-c",
            "copy",
            "-f",
            "segment",
            "-segment_times",
            format_segment_times_arg(segment_times),
            "-reset_timestamps",
            "1",
            "-segment_list",
            str(segment_list_path),
            "-segment_list_type",
            "flat",
            "-segment_list_flags",
            "+live",
        ]
        if ext.lower() == ".m4a":
            command.extend(["-segment_format", "mp4"])

        command.extend(
            [
                "-stats_period",
                "0.1",
                "-progress",
                "pipe:1",
                "-nostats",
                str(segment_pattern),
            ]
        )
        return command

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
        segment_list_path = work_dir / "segments.list"
        command = self.build_command(
            input_path=input_path,
            work_dir=work_dir,
            extension=extension,
            segment_times=segment_times,
            segment_list_path=segment_list_path,
        )
        logger.info("Uruchamianie FFmpeg: %s", command)

        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=SUBPROCESS_FLAGS,
            )
        except OSError as exc:
            logger.error("Nie udało się uruchomić ffmpeg (%s): %s", self._ffmpeg_path, exc)
            raise SplitExecutionError(
                "Nie udało się uruchomić silnika dzielenia audio (ffmpeg.exe).",
                remediation_hint="Sprawdź kompletność plików w folderze aplikacji.",
            ) from exc

        def terminate_process() -> None:
            if process.poll() is None:
                try:
                    process.terminate()
                except OSError:
                    pass

        cancel_token.register_callback(terminate_process)

        stderr_lines: list[str] = []

        def drain_stderr() -> None:
            if process.stderr is None:
                return
            try:
                for line in process.stderr:
                    stderr_lines.append(line)
            except ValueError:
                pass

        stderr_thread = threading.Thread(target=drain_stderr, name="ffmpeg-stderr", daemon=True)
        stderr_thread.start()

        promoted_count = 0

        def sync_closed_segments() -> None:
            nonlocal promoted_count
            if not segment_list_path.is_file():
                return
            try:
                raw_content = segment_list_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return

            # Tylko linie zakończone znakiem nowej linii gwarantują domknięty segment.
            complete_entries: list[str] = []
            for chunk in raw_content.splitlines(keepends=True):
                if chunk.endswith(("\n", "\r")):
                    stripped = chunk.strip()
                    if stripped:
                        complete_entries.append(stripped)

            while promoted_count < len(complete_entries) and not cancel_token.is_cancelled():
                entry_name = complete_entries[promoted_count]
                temp_segment = work_dir / entry_name
                if not temp_segment.is_file():
                    break
                current_idx = promoted_count
                promoted_count += 1
                on_segment_closed(current_idx, temp_segment)

        progress_fields: dict[str, str] = {}
        try:
            if process.stdout is not None:
                for raw_line in process.stdout:
                    if cancel_token.is_cancelled():
                        terminate_process()
                        break

                    line = raw_line.strip()
                    if "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    key = key.strip()
                    value = value.strip()
                    progress_fields[key] = value

                    if key == "progress":
                        sync_closed_segments()
                        if on_progress is not None and not cancel_token.is_cancelled():
                            processed = parse_ffmpeg_out_time_seconds(progress_fields)
                            progress_obj = build_split_progress(
                                processed_seconds=processed,
                                total_duration=total_duration,
                                segment_times=segment_times,
                                total_parts=total_parts,
                                completed_parts=promoted_count,
                            )
                            on_progress(progress_obj)
                        progress_fields.clear()

            try:
                return_code = process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                return_code = process.wait(timeout=5)

            stderr_thread.join(timeout=3)
            stderr_output = "".join(stderr_lines).strip()

            # Przenieś segmenty zamknięte przed zakończeniem / anulowaniem procesu.
            sync_closed_segments()

            if cancel_token.is_cancelled():
                logger.info("Proces FFmpeg zatrzymany po anulowaniu (returncode=%s).", return_code)
                return

            if return_code != 0:
                logger.error(
                    "Proces FFmpeg zakończył się błędem (kod %d). stderr:\n%s",
                    return_code,
                    stderr_output,
                )
                raise SplitExecutionError(
                    "Proces dzielenia pliku audio zakończył się błędem. "
                    "Kopiowanie strumienia bez utraty jakości nie powiodło się.",
                    remediation_hint=(
                        "Sprawdź, czy plik źródłowy nie jest uszkodzony oraz czy na dysku "
                        "docelowym jest wystarczająco miejsca. Szczegóły zapisano w pliku logu."
                    ),
                )

        except BaseException:
            terminate_process()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
            stderr_thread.join(timeout=2)
            raise
