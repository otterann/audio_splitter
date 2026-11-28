"""Testy jednostkowe reguł walidacji czasu MM:SS, formatu i krótkiego ogona (< 1 s)."""

from __future__ import annotations

from pathlib import Path

import pytest

from audio_splitter.domain.models import (
    SHORT_FILE_VALIDATION_MESSAGE,
    ShortAudioError,
    ValidationError,
)
from audio_splitter.domain.validation import (
    calculate_segment_times,
    estimate_parts_count,
    format_duration_human,
    parse_mm_ss,
    validate_codec_for_extension,
    validate_input_extension,
)


class TestParseMmSs:
    @pytest.mark.parametrize(
        ("raw", "expected_seconds"),
        [
            ("01:00", 60),
            ("1:00", 60),
            ("01:01", 61),
            ("30:00", 1800),
            ("45:59", 2759),
            ("60:00", 3600),
            (" 15:30 ", 930),
        ],
    )
    def test_accepts_valid_mm_ss_within_bounds(self, raw: str, expected_seconds: int) -> None:
        assert parse_mm_ss(raw) == expected_seconds

    @pytest.mark.parametrize(
        "invalid_raw",
        [
            "",
            "   ",
            "00:00",
            "00:59",
            "60:01",
            "61:00",
            "99:00",
            "01:60",
            "10:99",
            "-01:00",
            "1:5",
            "01:5",
            "01:00:00",
            "30",
            "trzydziesci",
            "12:ab",
        ],
    )
    def test_rejects_out_of_range_and_malformed_values(self, invalid_raw: str) -> None:
        with pytest.raises(ValidationError):
            parse_mm_ss(invalid_raw)


class TestSegmentTimesAndShortTail:
    @pytest.mark.parametrize(
        ("duration", "segment"),
        [
            (60.0, 1800.0),
            (1799.9, 1800.0),
            (1800.0, 1800.0),
            (1800.5, 1800.0),
            (1800.99, 1800.0),
            (5.0, 5.0),
            (5.95, 5.0),
        ],
    )
    def test_blocks_when_file_shorter_or_tail_under_one_second(
        self, duration: float, segment: float
    ) -> None:
        with pytest.raises(ShortAudioError) as exc_info:
            calculate_segment_times(duration, segment)
        assert exc_info.value.user_message == SHORT_FILE_VALIDATION_MESSAGE

    def test_allows_when_second_part_is_at_least_one_second(self) -> None:
        cuts = calculate_segment_times(1801.0, 1800.0)
        assert cuts == (1800.0,)
        assert estimate_parts_count(1801.0, 1800.0) == 2

    def test_exact_multiple_cuts_cleanly(self) -> None:
        cuts = calculate_segment_times(15.0, 5.0)
        assert cuts == (5.0, 10.0)
        assert estimate_parts_count(15.0, 5.0) == 3

    def test_omits_last_cut_when_trailing_tail_under_one_second(self) -> None:
        # 15.6 s przy kroku 5 s: cięcie w 15.0 dałoby ogon 0.6 s (< 1.0 s), więc jest pomijane
        cuts = calculate_segment_times(15.6, 5.0)
        assert cuts == (5.0, 10.0)
        assert estimate_parts_count(15.6, 5.0) == 3

    def test_keeps_last_cut_when_trailing_tail_at_least_one_second(self) -> None:
        cuts = calculate_segment_times(16.0, 5.0)
        assert cuts == (5.0, 10.0, 15.0)
        assert estimate_parts_count(16.0, 5.0) == 4


class TestFormatAndCodecValidation:
    def test_supported_extensions(self) -> None:
        assert validate_input_extension(Path("wyklad.mp3")) == ".mp3"
        assert validate_input_extension(Path("NAGRA.M4A")) == ".m4a"

    @pytest.mark.parametrize("filename", ["plik.wav", "plik.ogg", "plik.mp4", "plik.txt", "plik"])
    def test_rejects_unsupported_extensions(self, filename: str) -> None:
        with pytest.raises(ValidationError):
            validate_input_extension(Path(filename))

    def test_codec_matches_extension(self) -> None:
        validate_codec_for_extension(".mp3", "mp3")
        validate_codec_for_extension(".mp3", "mp3float")
        validate_codec_for_extension(".m4a", "aac")
        validate_codec_for_extension(".m4a", "alac")

    def test_rejects_mismatched_codec(self) -> None:
        with pytest.raises(ValidationError):
            validate_codec_for_extension(".mp3", "aac")
        with pytest.raises(ValidationError):
            validate_codec_for_extension(".m4a", "mp3")
        with pytest.raises(ValidationError):
            validate_codec_for_extension(".mp3", "pcm_s16le")

    def test_format_duration_human(self) -> None:
        assert format_duration_human(45.2) == "00:45"
        assert format_duration_human(3661.0) == "01:01:01"
