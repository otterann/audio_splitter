"""Parser bloków postępu raportowanych przez FFmpeg (-progress pipe:1)."""

from __future__ import annotations

from bisect import bisect_right

from audio_splitter.domain.models import SplitProgress


def parse_ffmpeg_out_time_seconds(fields: dict[str, str]) -> float | None:
    """Odczytuje aktualny czas przetwarzania w sekundach ze słownika kluczy -progress."""
    raw_us = fields.get("out_time_us")
    if raw_us and raw_us != "N/A":
        try:
            micros = int(raw_us)
            return max(0.0, micros / 1_000_000.0)
        except ValueError:
            pass

    raw_time = fields.get("out_time")
    if raw_time and raw_time != "N/A":
        clean = raw_time.strip()
        if clean.startswith("-"):
            return 0.0
        parts = clean.split(":")
        if len(parts) == 3:
            try:
                hours = int(parts[0])
                minutes = int(parts[1])
                seconds = float(parts[2])
                return max(0.0, hours * 3600 + minutes * 60 + seconds)
            except ValueError:
                return None
    return None


def build_split_progress(
    *,
    processed_seconds: float | None,
    total_duration: float,
    segment_times: tuple[float, ...],
    total_parts: int,
    completed_parts: int,
) -> SplitProgress:
    """Tworzy obiekt SplitProgress na podstawie czasu FFmpeg i liczby zamkniętych segmentów."""
    if processed_seconds is not None and total_duration > 0:
        clamped_time = min(total_duration, max(0.0, processed_seconds))
        percent: float | None = min(99.0, (clamped_time / total_duration) * 100.0)
        by_time_part = bisect_right(segment_times, clamped_time) + 1
        current_part = min(total_parts, max(completed_parts + 1, by_time_part))
    else:
        clamped_time = None
        percent = None
        current_part = min(total_parts, completed_parts + 1)

    message = f"Dzielenie nagrania – część {current_part} z {total_parts}…"
    return SplitProgress(
        processed_seconds=clamped_time,
        total_seconds=total_duration,
        current_part=current_part,
        total_parts=total_parts,
        completed_parts=completed_parts,
        percent=percent,
        message=message,
    )
