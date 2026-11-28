"""Zasady tworzenia nazw wyjściowych, numeracji części i rozwiązywania kolizji."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from audio_splitter.domain.models import (
    DEFAULT_SEPARATOR,
    FORBIDDEN_WINDOWS_CHARS,
    ValidationError,
)

MAX_SEPARATOR_LENGTH = 80
_WINDOWS_RESERVED_STEMS = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def has_forbidden_windows_chars(value: str) -> bool:
    """Sprawdza, czy tekst zawiera znaki niedozwolone w nazwach plików Windows."""
    return any(ch in FORBIDDEN_WINDOWS_CHARS or ord(ch) < 32 for ch in value)


def filter_forbidden_windows_chars(value: str) -> str:
    """Usuwa znaki niedozwolone w nazwach plików Windows (np. przy wklejaniu do UI)."""
    return "".join(ch for ch in value if ch not in FORBIDDEN_WINDOWS_CHARS and ord(ch) >= 32)


def validate_separator(separator: str) -> str:
    """Waliduje separator nazwy pliku (dopuszczalna jest również wartość pusta)."""
    if has_forbidden_windows_chars(separator):
        raise ValidationError(
            'Separator zawiera niedozwolone znaki nazwy pliku Windows (< > : " / \\ | ? *).'
        )
    if len(separator) > MAX_SEPARATOR_LENGTH:
        raise ValidationError(
            f"Separator jest zbyt długi (maksymalnie {MAX_SEPARATOR_LENGTH} znaków)."
        )
    return separator


def validate_base_name(base_name: str) -> str:
    """Weryfikuje nazwę bazową pochodzącą z pliku wejściowego."""
    cleaned = base_name.strip()
    if not cleaned:
        raise ValidationError("Nie można wyznaczyć nazwy bazowej z pliku wejściowego.")
    if has_forbidden_windows_chars(base_name):
        raise ValidationError("Nazwa pliku wejściowego zawiera niedozwolone znaki systemu Windows.")
    return base_name


def part_number_width(total_parts: int) -> int:
    """Zwraca szerokość numeracji części (minimum 2 cyfry, automatycznie więcej powyżej 99)."""
    return max(2, len(str(max(1, int(total_parts)))))


def format_part_filename(
    base_name: str,
    separator: str,
    part_number: int,
    extension: str,
    *,
    total_parts: int = 1,
) -> str:
    """Buduje nazwę pojedynczej części według wzoru {nazwa}{separator}{numer}.{ext}."""
    width = part_number_width(total_parts)
    ext = extension if extension.startswith(".") else f".{extension}"
    stem = f"{base_name}{separator}{part_number:0{width}d}"
    if stem.upper() in _WINDOWS_RESERVED_STEMS:
        stem = f"_{stem}"
    return f"{stem}{ext}"


def build_preview_filename(
    input_path: Path | None,
    separator: str = DEFAULT_SEPARATOR,
    *,
    total_parts: int = 1,
) -> str:
    """Tworzy podgląd bazowego wzoru pierwszej nazwy bez odpytywania dysku o kolizje."""
    safe_sep = filter_forbidden_windows_chars(separator)[:MAX_SEPARATOR_LENGTH]
    if input_path is not None and input_path.stem:
        base_name = input_path.stem
        extension = input_path.suffix or ".mp3"
    else:
        base_name = "nagranie"
        extension = ".mp3"
    return format_part_filename(
        base_name,
        safe_sep,
        1,
        extension,
        total_parts=total_parts,
    )


def resolve_series_output_paths(
    *,
    base_name: str,
    separator: str,
    extension: str,
    total_parts: int,
    output_dir: Path,
    path_exists: Callable[[Path], bool] | None = None,
) -> tuple[str, tuple[Path, ...]]:
    """Atomowo dobiera spójną nazwę bazową dla całej serii tak, aby uniknąć kolizji."""
    validate_base_name(base_name)
    validate_separator(separator)
    if total_parts < 1:
        raise ValidationError("Liczba planowanych części musi wynosić co najmniej 1.")

    exists_fn = path_exists if path_exists is not None else Path.exists

    counter = 0
    while True:
        effective_base = base_name if counter == 0 else f"{base_name} ({counter})"
        planned = tuple(
            output_dir
            / format_part_filename(
                effective_base,
                separator,
                index,
                extension,
                total_parts=total_parts,
            )
            for index in range(1, total_parts + 1)
        )
        if not any(exists_fn(candidate) for candidate in planned):
            return effective_base, planned
        counter += 1
