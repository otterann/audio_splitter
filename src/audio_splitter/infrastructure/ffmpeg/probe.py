"""Odczyt czasu trwania, strumieni i metadanych audio za pomocą ffprobe.exe."""

from __future__ import annotations

import json
import logging
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

from audio_splitter.domain.models import AudioProbeInfo, ProbeError

logger = logging.getLogger(__name__)

SUBPROCESS_FLAGS: int = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def query_binary_version_line(binary_path: Path) -> str:
    """Pobiera pierwszą linię wersji z ffmpeg.exe / ffprobe.exe na potrzeby logu."""
    try:
        completed = subprocess.run(
            [str(binary_path), "-version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=SUBPROCESS_FLAGS,
            check=False,
        )
        first_line = (completed.stdout or "").splitlines()
        return first_line[0].strip() if first_line else "unknown"
    except OSError as exc:
        return f"unavailable ({exc})"


class FfprobeAdapter:
    """Implementacja AudioProbePort oparta na wywołaniu ffprobe.exe."""

    def __init__(self, ffprobe_path: Path) -> None:
        self._ffprobe_path = ffprobe_path

    @property
    def binary_path(self) -> Path:
        return self._ffprobe_path

    def probe(self, input_path: Path) -> AudioProbeInfo:
        command = [
            str(self._ffprobe_path),
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(input_path),
        ]
        logger.info("Analiza pliku przez ffprobe: %s", input_path)

        try:
            completed = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                creationflags=SUBPROCESS_FLAGS,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            logger.error("Przekroczono czas analizy ffprobe dla %s", input_path)
            raise ProbeError(
                "Analiza pliku przekroczyła dopuszczalny czas oczekiwania.",
                remediation_hint="Sprawdź, czy plik znajduje się na sprawnym nośniku lokalnym.",
            ) from exc
        except OSError as exc:
            logger.error("Nie udało się uruchomić ffprobe (%s): %s", self._ffprobe_path, exc)
            raise ProbeError(
                "Nie udało się uruchomić narzędzia analizy audio (ffprobe.exe).",
                remediation_hint="Sprawdź kompletność plików w folderze aplikacji.",
            ) from exc

        stderr_text = (completed.stderr or "").strip()
        if completed.returncode != 0:
            logger.error(
                "ffprobe zwrócił kod %d dla %s. stderr: %s",
                completed.returncode,
                input_path,
                stderr_text,
            )
            raise ProbeError(
                "Nie udało się odczytać pliku audio. "
                "Plik może być uszkodzony lub w nieobsługiwanym formacie.",
                remediation_hint="Sprawdź, czy plik daje się odtworzyć w odtwarzaczu audio.",
            )

        try:
            payload: dict[str, Any] = json.loads(completed.stdout or "{}")
        except json.JSONDecodeError as exc:
            logger.error("Nieprawidłowy JSON z ffprobe dla %s: %s", input_path, exc)
            raise ProbeError("Otrzymano nieczytelny wynik analizy pliku audio.") from exc

        streams: list[dict[str, Any]] = payload.get("streams") or []
        format_info: dict[str, Any] = payload.get("format") or {}

        audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
        if not audio_streams:
            logger.error("Brak strumienia audio w pliku %s (streams=%d)", input_path, len(streams))
            raise ProbeError(
                "Wybrany plik nie zawiera żadnego czytelnego strumienia dźwiękowego.",
                remediation_hint="Wybierz prawidłowe nagranie audio w formacie .mp3 lub .m4a.",
            )

        primary_audio = audio_streams[0]
        codec_name = str(primary_audio.get("codec_name") or "").strip().lower()
        if not codec_name:
            raise ProbeError("Nie udało się rozpoznać formatu strumienia dźwiękowego w pliku.")

        has_attached_pic = any(
            bool((s.get("disposition") or {}).get("attached_pic")) for s in streams
        )

        duration = _extract_positive_float(
            format_info.get("duration"),
            primary_audio.get("duration"),
        )
        if duration is None:
            logger.error(
                "Nie udało się ustalić czasu trwania pliku %s (format=%r, stream=%r)",
                input_path,
                format_info.get("duration"),
                primary_audio.get("duration"),
            )
            raise ProbeError(
                "Nie udało się ustalić długości nagrania. Plik może mieć uszkodzony nagłówek.",
                remediation_hint="Spróbuj użyć innego pliku lub naprawić nagłówek nagrania.",
            )

        start_time = _parse_optional_float(
            primary_audio.get("start_time"),
            format_info.get("start_time"),
            default=0.0,
        )

        merged_tags: dict[str, str] = {}
        for source_tags in (primary_audio.get("tags"), format_info.get("tags")):
            if isinstance(source_tags, dict):
                for key, val in source_tags.items():
                    if val is not None:
                        merged_tags[str(key)] = str(val)

        container_format = str(format_info.get("format_name") or "").strip()

        info = AudioProbeInfo(
            path=input_path,
            duration_seconds=duration,
            codec_name=codec_name,
            container_format=container_format,
            has_attached_pic=has_attached_pic,
            start_time_seconds=start_time,
            tags=merged_tags,
        )
        logger.info(
            "Wynik ffprobe dla %s: duration=%.3fs, codec=%s, start=%.4fs, attached_pic=%s",
            input_path.name,
            info.duration_seconds,
            info.codec_name,
            info.start_time_seconds,
            info.has_attached_pic,
        )
        return info


def _extract_positive_float(*candidates: Any) -> float | None:
    for raw in candidates:
        if raw is None or raw == "N/A":
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            return value
    return None


def _parse_optional_float(*candidates: Any, default: float = 0.0) -> float:
    for raw in candidates:
        if raw is None or raw == "N/A":
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            return value
    return default
