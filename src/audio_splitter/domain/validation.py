"""Reguły walidacji czasu MM:SS, formatów wejściowych i wyliczania punktów cięcia."""

from __future__ import annotations

import math
import re
from pathlib import Path

from audio_splitter.domain.models import (
    MIN_TAIL_SECONDS,
    SHORT_FILE_VALIDATION_MESSAGE,
    SUPPORTED_CODECS_BY_EXTENSION,
    SUPPORTED_EXTENSIONS,
    UI_MAX_SEGMENT_SECONDS,
    UI_MIN_SEGMENT_SECONDS,
    ShortAudioError,
    ValidationError,
)

_MM_SS_PATTERN = re.compile(r"^(?P<minutes>\d{1,2}):(?P<seconds>\d{2})$")
_EPSILON = 1e-9


def parse_mm_ss(
    raw_value: str,
    *,
    min_seconds: int = UI_MIN_SEGMENT_SECONDS,
    max_seconds: int = UI_MAX_SEGMENT_SECONDS,
) -> int:
    """Parsuje i waliduje długość części w formacie MM:SS, zwracając liczbę sekund."""
    text = raw_value.strip()
    if not text:
        raise ValidationError("Podaj długość części w formacie MM:SS (np. 30:00).")

    match = _MM_SS_PATTERN.match(text)
    if match is None:
        raise ValidationError("Niepoprawny format czasu. Użyj formatu MM:SS (np. 05:00 lub 30:00).")

    minutes = int(match.group("minutes"))
    seconds = int(match.group("seconds"))

    if seconds >= 60:
        raise ValidationError("Liczba sekund w polu MM:SS musi mieścić się w zakresie 00–59.")

    total_seconds = minutes * 60 + seconds
    if total_seconds < min_seconds or total_seconds > max_seconds:
        min_label = format_mm_ss(min_seconds)
        max_label = format_mm_ss(max_seconds)
        raise ValidationError(
            f"Długość części musi mieścić się w zakresie od {min_label} do {max_label}."
        )

    return total_seconds


def format_mm_ss(total_seconds: int) -> str:
    """Formatuje całkowitą liczbę sekund do postaci MM:SS."""
    minutes, seconds = divmod(max(0, int(total_seconds)), 60)
    return f"{minutes:02d}:{seconds:02d}"


def format_duration_human(duration_seconds: float) -> str:
    """Formatuje czas trwania nagrania do czytelnej postaci HH:MM:SS lub MM:SS."""
    if not math.isfinite(duration_seconds) or duration_seconds < 0:
        return "00:00"
    rounded = int(round(duration_seconds))
    hours, rem = divmod(rounded, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def validate_input_extension(path: Path) -> str:
    """Sprawdza, czy rozszerzenie pliku należy do obsługiwanych (.mp3, .m4a)."""
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValidationError(
            "Nieobsługiwany format pliku. Wybierz nagranie w formacie .mp3 lub .m4a."
        )
    return ext


def validate_codec_for_extension(extension: str, codec_name: str) -> None:
    """Weryfikuje zgodność strumienia audio z rozszerzeniem pliku."""
    ext = extension.lower()
    allowed_codecs = SUPPORTED_CODECS_BY_EXTENSION.get(ext)
    if not allowed_codecs:
        raise ValidationError(
            "Nieobsługiwany format pliku. Wybierz nagranie w formacie .mp3 lub .m4a."
        )

    normalized_codec = codec_name.strip().lower()
    if normalized_codec not in allowed_codecs:
        expected = ", ".join(sorted(c.upper() for c in allowed_codecs if c != "mp3float"))
        raise ValidationError(
            f"Plik {ext} zawiera nieobsługiwany strumień audio ({codec_name or 'nieznany'}). "
            f"Oczekiwany format strumienia: {expected}.",
            remediation_hint=(
                "Upewnij się, że rozszerzenie pliku odpowiada jego zawartości i że plik "
                "pochodzi z nagrania MP3 lub M4A."
            ),
        )


def calculate_segment_times(
    duration_seconds: float,
    segment_seconds: float,
    *,
    min_tail_seconds: float = MIN_TAIL_SECONDS,
) -> tuple[float, ...]:
    """Wylicza listę punktów cięcia (-segment_times) z regułą krótkiego ogona (< 1.0 s).

    Rzuca ShortAudioError, gdy plik nie wymaga dzielenia (brak punktów cięcia).
    """
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise ValidationError("Nie udało się ustalić prawidłowej długości nagrania.")

    if not math.isfinite(segment_seconds) or segment_seconds <= 0:
        raise ValidationError("Długość pojedynczej części musi być większa od zera.")

    cuts: list[float] = []
    index = 1
    while True:
        cut_point = round(index * float(segment_seconds), 6)
        if cut_point >= duration_seconds - _EPSILON:
            break
        cuts.append(cut_point)
        index += 1

    while cuts and (duration_seconds - cuts[-1]) < (min_tail_seconds - _EPSILON):
        cuts.pop()

    if not cuts:
        raise ShortAudioError(SHORT_FILE_VALIDATION_MESSAGE)

    return tuple(cuts)


def estimate_parts_count(
    duration_seconds: float,
    segment_seconds: float,
    *,
    min_tail_seconds: float = MIN_TAIL_SECONDS,
) -> int:
    """Zwraca przewidywaną liczbę części dla podanego czasu nagrania i długości segmentu."""
    cuts = calculate_segment_times(
        duration_seconds,
        segment_seconds,
        min_tail_seconds=min_tail_seconds,
    )
    return len(cuts) + 1
