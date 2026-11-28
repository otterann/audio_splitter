"""Składanie zależności (Dependency Injection) i uruchamianie aplikacji desktopowej."""

from __future__ import annotations

import ctypes
import logging
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from audio_splitter import __version__
from audio_splitter.application.split_audio import SplitAudioUseCase
from audio_splitter.domain.models import DomainError
from audio_splitter.infrastructure.ffmpeg.backend import FfmpegSplitterBackend
from audio_splitter.infrastructure.ffmpeg.probe import FfprobeAdapter, query_binary_version_line
from audio_splitter.infrastructure.platform.windows.paths import (
    LocalFileSystemAdapter,
    get_icon_path,
    get_stylesheet_path,
    resolve_ffmpeg_binaries,
)
from audio_splitter.logging_config import configure_logging
from audio_splitter.ui.desktop.controller import MainWindowController
from audio_splitter.ui.desktop.main_window import MainWindow

logger = logging.getLogger(__name__)


def _set_windows_app_user_model_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            f"AudioSplitter.Desktop.{__version__}"
        )
    except Exception:
        pass


def run_app(argv: list[str] | None = None) -> int:
    """Inicjalizuje logi, wyszukuje FFmpeg, buduje okno główne i uruchamia pętlę Qt."""
    log_file = configure_logging()
    _set_windows_app_user_model_id()

    app_args = argv if argv is not None else sys.argv
    app = QApplication.instance() or QApplication(app_args)
    app.setApplicationName("Audio Splitter")
    app.setApplicationVersion(__version__)

    icon_path = get_icon_path()
    app_icon = QIcon(str(icon_path)) if icon_path.is_file() else QIcon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    qss_path = get_stylesheet_path()
    if qss_path.is_file():
        try:
            app.setStyleSheet(qss_path.read_text(encoding="utf-8"))
        except OSError:
            logger.warning("Nie udało się wczytać arkusza stylów %s", qss_path)

    logger.info("Start aplikacji Audio Splitter v%s (log=%s)", __version__, log_file)

    try:
        ffmpeg_path, ffprobe_path = resolve_ffmpeg_binaries()
    except DomainError as exc:
        logger.error("Brak wymaganych binariów FFmpeg/FFprobe: %s", exc)
        msg = exc.user_message
        if exc.remediation_hint:
            msg = f"{msg}\n\n{exc.remediation_hint}"
        QMessageBox.critical(None, "Audio Splitter – błąd uruchomienia", msg)
        return 1

    logger.info("Używane ffmpeg: %s (%s)", ffmpeg_path, query_binary_version_line(ffmpeg_path))
    logger.info("Używane ffprobe: %s (%s)", ffprobe_path, query_binary_version_line(ffprobe_path))

    probe_adapter = FfprobeAdapter(ffprobe_path)
    splitter_backend = FfmpegSplitterBackend(ffmpeg_path)
    fs_adapter = LocalFileSystemAdapter()

    use_case = SplitAudioUseCase(
        probe_port=probe_adapter,
        splitter_port=splitter_backend,
        fs_port=fs_adapter,
    )
    controller = MainWindowController(use_case)
    window = MainWindow(controller, app_icon=app_icon)
    window.show()

    return int(app.exec())
