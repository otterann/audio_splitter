"""Interfejsy (porty) oddzielające przypadek użycia od infrastruktury FFmpeg i systemu plików."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from audio_splitter.domain.models import AudioProbeInfo, SplitProgress

ProgressCallback = Callable[[SplitProgress], None]
SegmentClosedCallback = Callable[[int, Path], None]


class CancellationToken:
    """Bezpieczny wątkowo znacznik anulowania zadania."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[], None]] = []

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        with self._lock:
            already_set = self._event.is_set()
            self._event.set()
            callbacks = list(self._callbacks)
        if not already_set:
            for callback in callbacks:
                try:
                    callback()
                except Exception:
                    pass

    def register_callback(self, callback: Callable[[], None]) -> None:
        invoke_now = False
        with self._lock:
            if self._event.is_set():
                invoke_now = True
            else:
                self._callbacks.append(callback)
        if invoke_now:
            try:
                callback()
            except Exception:
                pass


class AudioProbePort(Protocol):
    """Port odczytu parametrów strumienia audio (np. przez ffprobe)."""

    def probe(self, input_path: Path) -> AudioProbeInfo:
        """Analizuje plik wejściowy i zwraca informacje o czasie trwania i kodeku."""


class AudioSplitterBackendPort(Protocol):
    """Port wykonywania bezstratnego podziału pliku audio na segmenty."""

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
        """Dzieli plik do katalogu roboczego i powiadamia o każdym domkniętym segmencie."""


class FileSystemPort(Protocol):
    """Port operacji na systemie plików potrzebnych dla przypadku użycia."""

    def validate_readable_file(self, path: Path) -> int:
        """Sprawdza istnienie i odczytywalność pliku; zwraca jego rozmiar w bajtach."""

    def ensure_writable_output_dir(self, output_dir: Path, required_bytes: int) -> Path:
        """Tworzy folder docelowy (jeśli potrzeba), weryfikuje miejsce i tworzy katalog roboczy."""

    def path_exists(self, path: Path) -> bool:
        """Sprawdza, czy wskazana ścieżka już istnieje."""

    def move_without_overwrite(self, src: Path, dst: Path) -> None:
        """Przenosi gotowy segment pod nazwę docelową bez prawa nadpisania istniejącego pliku."""

    def cleanup_work_dir(self, work_dir: Path) -> None:
        """Bezpiecznie usuwa tymczasowy katalog roboczy wraz z niedokończonymi plikami."""
