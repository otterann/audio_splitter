"""Modele danych, stałe i wyjątki warstwy domenowej."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".mp3", ".m4a"})
SUPPORTED_CODECS_BY_EXTENSION: dict[str, frozenset[str]] = {
    ".mp3": frozenset({"mp3", "mp3float"}),
    ".m4a": frozenset({"aac", "alac"}),
}
FORBIDDEN_WINDOWS_CHARS: frozenset[str] = frozenset('<>:"/\\|?*')

DEFAULT_DURATION_TEXT = "30:00"
DEFAULT_SEPARATOR = "_part_"

UI_MIN_SEGMENT_SECONDS = 60
UI_MAX_SEGMENT_SECONDS = 3600
MIN_TAIL_SECONDS = 1.0

SHORT_FILE_VALIDATION_MESSAGE = (
    "Plik jest krótszy niż wybrana długość części – nie wymaga dzielenia"
)


class DomainError(Exception):
    """Bazowy wyjątek reguł domenowych i przebiegu dzielenia."""

    def __init__(self, message: str, *, remediation_hint: str | None = None) -> None:
        super().__init__(message)
        self.user_message = message
        self.remediation_hint = remediation_hint


class ValidationError(DomainError):
    """Błąd walidacji danych wejściowych lub ustawień."""


class ShortAudioError(ValidationError):
    """Plik wejściowy jest zbyt krótki, aby wymagał dzielenia."""


class ProbeError(DomainError):
    """Błąd odczytu lub analizy pliku wejściowego przez ffprobe."""


class CollisionDuringSplitError(DomainError):
    """Wykryto nieoczekiwaną kolizję nazwy pliku w trakcie zapisywania części."""


class InsufficientDiskSpaceError(DomainError):
    """Brak wymaganego miejsca na dysku w folderze docelowym."""


class SplitExecutionError(DomainError):
    """Błąd wykonania procesu dzielenia strumienia audio."""


@dataclass(frozen=True, slots=True)
class AudioProbeInfo:
    """Wynik analizy pliku wejściowego."""

    path: Path
    duration_seconds: float
    codec_name: str
    container_format: str
    has_attached_pic: bool = False
    start_time_seconds: float = 0.0
    tags: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SplitRequest:
    """Żądanie podziału pojedynczego pliku audio."""

    input_path: Path
    output_dir: Path
    segment_seconds: float
    separator: str = DEFAULT_SEPARATOR


@dataclass(frozen=True, slots=True)
class SplitPlan:
    """Zweryfikowany plan podziału nagrania przed uruchomieniem FFmpeg."""

    input_info: AudioProbeInfo
    output_dir: Path
    segment_seconds: float
    separator: str
    segment_times: tuple[float, ...]
    effective_base_name: str
    planned_outputs: tuple[Path, ...]

    @property
    def total_parts(self) -> int:
        return len(self.planned_outputs)


@dataclass(frozen=True, slots=True)
class SplitProgress:
    """Informacja o postępie aktywnego zadania."""

    processed_seconds: float | None
    total_seconds: float
    current_part: int
    total_parts: int
    completed_parts: int
    percent: float | None
    message: str


class SplitOutcomeStatus(StrEnum):
    """Końcowy status zadania dzielenia."""

    SUCCESS = "success"
    CANCELLED = "cancelled"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class SplitResult:
    """Rezultat zakończenia zadania dzielenia."""

    status: SplitOutcomeStatus
    created_files: tuple[Path, ...]
    output_dir: Path
    total_planned_parts: int
    message: str
    remediation_hint: str | None = None
    diagnostic_details: str | None = None
