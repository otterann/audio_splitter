"""Wykrywanie trybu spakowanej aplikacji PyInstaller i katalogów uruchomieniowych."""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen_app() -> bool:
    """Zwraca True, gdy aplikacja działa z paczki zbudowanej przez PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def get_executable_dir() -> Path:
    """Zwraca katalog zawierający plik .exe (w trybie frozen) lub katalog główny projektu."""
    if is_frozen_app():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[5]


def get_meipass_dir() -> Path | None:
    """Zwraca katalog zasobów PyInstallera (sys._MEIPASS), jeśli jest dostępny."""
    raw = getattr(sys, "_MEIPASS", None)
    if raw:
        return Path(raw).resolve()
    return None
