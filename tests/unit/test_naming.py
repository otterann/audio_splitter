"""Testy jednostkowe nazewnictwa części, separatora, numeracji i kolizji."""

from __future__ import annotations

from pathlib import Path

import pytest

from audio_splitter.domain.models import ValidationError
from audio_splitter.domain.naming import (
    build_preview_filename,
    filter_forbidden_windows_chars,
    format_part_filename,
    resolve_series_output_paths,
    validate_separator,
)


class TestNamingAndSeparators:
    def test_default_separator_format(self) -> None:
        assert (
            format_part_filename("wyklad", "_part_", 1, ".mp3", total_parts=4)
            == "wyklad_part_01.mp3"
        )
        assert (
            format_part_filename("wyklad", "_part_", 4, ".mp3", total_parts=4)
            == "wyklad_part_04.mp3"
        )

    def test_empty_separator_allowed(self) -> None:
        validate_separator("")
        assert format_part_filename("spotkanie", "", 1, ".mp3", total_parts=3) == "spotkanie01.mp3"
        assert format_part_filename("spotkanie", "", 2, ".m4a", total_parts=3) == "spotkanie02.m4a"

    def test_expands_numbering_above_99_parts(self) -> None:
        assert (
            format_part_filename("kurs", "_part_", 1, ".mp3", total_parts=99) == "kurs_part_01.mp3"
        )
        assert (
            format_part_filename("kurs", "_part_", 1, ".mp3", total_parts=100)
            == "kurs_part_001.mp3"
        )
        assert (
            format_part_filename("kurs", "_part_", 125, ".mp3", total_parts=125)
            == "kurs_part_125.mp3"
        )

    def test_preserves_polish_diacritics_and_spaces(self) -> None:
        name = format_part_filename(
            "Wykład 1 – Żółć, Źródło i Ćwiczenia",
            " - część ",
            2,
            ".M4A",
            total_parts=5,
        )
        assert name == "Wykład 1 – Żółć, Źródło i Ćwiczenia - część 02.M4A"

    @pytest.mark.parametrize("bad_char", list('<>:"/\\|?*') + ["\x00", "\x1f", "\n", "\t"])
    def test_rejects_windows_forbidden_chars_in_separator(self, bad_char: str) -> None:
        with pytest.raises(ValidationError):
            validate_separator(f"_czesc{bad_char}_")

    def test_filter_forbidden_chars_helper(self) -> None:
        assert filter_forbidden_windows_chars('a<b>c:d"e/f\\g|h?i*j') == "abcdefghij"

    def test_live_preview_does_not_touch_disk(self) -> None:
        fake_path = Path(r"Z:\nieistniejacy_dysk\wyklad_historia.m4a")
        preview = build_preview_filename(fake_path, "_part_", total_parts=120)
        assert preview == "wyklad_historia_part_001.m4a"


class TestSeriesCollisionResolution:
    def test_no_collision_uses_original_base_name(self, tmp_path: Path) -> None:
        base, paths = resolve_series_output_paths(
            base_name="wyklad",
            separator="_part_",
            extension=".mp3",
            total_parts=3,
            output_dir=tmp_path,
        )
        assert base == "wyklad"
        assert [p.name for p in paths] == [
            "wyklad_part_01.mp3",
            "wyklad_part_02.mp3",
            "wyklad_part_03.mp3",
        ]

    def test_single_colliding_part_shifts_entire_series_base_name(self, tmp_path: Path) -> None:
        # Istnieje wyłącznie część 02 -> cała seria musi przyjąć bazę "wyklad (1)"
        (tmp_path / "wyklad_part_02.mp3").write_bytes(b"existing")

        base, paths = resolve_series_output_paths(
            base_name="wyklad",
            separator="_part_",
            extension=".mp3",
            total_parts=3,
            output_dir=tmp_path,
        )
        assert base == "wyklad (1)"
        assert [p.name for p in paths] == [
            "wyklad (1)_part_01.mp3",
            "wyklad (1)_part_02.mp3",
            "wyklad (1)_part_03.mp3",
        ]

    def test_increments_counter_until_free_series_found(self, tmp_path: Path) -> None:
        (tmp_path / "spotkanie01.m4a").write_bytes(b"existing")
        (tmp_path / "spotkanie (1)03.m4a").write_bytes(b"existing")

        base, paths = resolve_series_output_paths(
            base_name="spotkanie",
            separator="",
            extension=".m4a",
            total_parts=3,
            output_dir=tmp_path,
        )
        assert base == "spotkanie (2)"
        assert [p.name for p in paths] == [
            "spotkanie (2)01.m4a",
            "spotkanie (2)02.m4a",
            "spotkanie (2)03.m4a",
        ]
