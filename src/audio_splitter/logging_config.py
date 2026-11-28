"""Konfiguracja logowania diagnostycznego z rotacją 5 MB x 3 w %LOCALAPPDATA%."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from audio_splitter.infrastructure.platform.windows.paths import get_log_file_path

MAX_LOG_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 3


def configure_logging(log_path: Path | None = None) -> Path | None:
    """Konfiguruje logger pakietu audio_splitter z zapisem do pliku rotowanego."""
    target_path = log_path if log_path is not None else get_log_file_path()
    pkg_logger = logging.getLogger("audio_splitter")
    pkg_logger.setLevel(logging.INFO)
    pkg_logger.propagate = False

    for existing in list(pkg_logger.handlers):
        if isinstance(existing, RotatingFileHandler):
            existing.close()
            pkg_logger.removeHandler(existing)

    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            target_path,
            maxBytes=MAX_LOG_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
        formatter = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        pkg_logger.addHandler(handler)
        return target_path
    except OSError:
        if not pkg_logger.handlers:
            pkg_logger.addHandler(logging.NullHandler())
        return None
