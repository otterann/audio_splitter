"""Ścieżki danych lokalnych (%LOCALAPPDATA%), zasobów, FFmpeg oraz operacje na plikach."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from audio_splitter.domain.models import (
    CollisionDuringSplitError,
    InsufficientDiskSpaceError,
    SplitExecutionError,
    ValidationError,
)
from audio_splitter.infrastructure.platform.windows.packaging import (
    get_executable_dir,
    get_meipass_dir,
    is_frozen_app,
)

APP_DATA_FOLDER_NAME = "AudioSplitter"
WORK_DIR_PREFIX = ".audio_splitter_tmp_"


def get_app_local_data_dir() -> Path:
    """Zwraca katalog %LOCALAPPDATA%\\AudioSplitter."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        base = Path(local_app_data)
    else:
        base = Path.home() / "AppData" / "Local"
    return base / APP_DATA_FOLDER_NAME


def get_log_file_path() -> Path:
    """Zwraca ścieżkę pliku logów %LOCALAPPDATA%\\AudioSplitter\\logs\\app.log."""
    return get_app_local_data_dir() / "logs" / "app.log"


def get_resources_dir() -> Path:
    """Lokalizuje katalog resources aplikacji zarówno w trybie dev, jak i PyInstaller."""
    if is_frozen_app():
        candidates: list[Path] = []
        meipass = get_meipass_dir()
        exe_dir = get_executable_dir()
        if meipass is not None:
            candidates.extend(
                [
                    meipass / "audio_splitter" / "resources",
                    meipass / "resources",
                ]
            )
        candidates.extend(
            [
                exe_dir / "_internal" / "audio_splitter" / "resources",
                exe_dir / "audio_splitter" / "resources",
                exe_dir / "resources",
            ]
        )
        for candidate in candidates:
            if candidate.is_dir():
                return candidate
    return Path(__file__).resolve().parents[3] / "resources"


def get_icon_path() -> Path:
    """Zwraca ścieżkę do ikony aplikacji app.ico."""
    return get_resources_dir() / "icons" / "app.ico"


def get_stylesheet_path() -> Path:
    """Zwraca ścieżkę do arkusza stylów styles.qss."""
    return get_resources_dir() / "styles.qss"


def resolve_ffmpeg_binaries() -> tuple[Path, Path]:
    """Wyszukuje binaria (ffmpeg.exe, ffprobe.exe) zgodnie z trybem uruchomienia.

    - W trybie spakowanym (frozen): wyłącznie lokalne binaria dołączone do paczki.
    - W trybie deweloperskim: kolejno tools/ffmpeg/windows-x64/, C:\\ffmpeg\\bin, PATH.
    """
    if is_frozen_app():
        search_dirs: list[Path] = []
        exe_dir = get_executable_dir()
        meipass = get_meipass_dir()
        search_dirs.extend([exe_dir, exe_dir / "ffmpeg", exe_dir / "_internal"])
        if meipass is not None:
            search_dirs.extend([meipass, meipass / "ffmpeg"])

        for directory in search_dirs:
            ffmpeg_candidate = directory / "ffmpeg.exe"
            ffprobe_candidate = directory / "ffprobe.exe"
            if ffmpeg_candidate.is_file() and ffprobe_candidate.is_file():
                return ffmpeg_candidate, ffprobe_candidate

        raise SplitExecutionError(
            "Nie znaleziono dołączonych plików ffmpeg.exe i ffprobe.exe w folderze aplikacji.",
            remediation_hint=(
                "Upewnij się, że wypakowano całe archiwum ZIP aplikacji wraz ze wszystkimi plikami."
            ),
        )

    project_root = get_executable_dir()
    dev_dirs = [
        project_root / "tools" / "ffmpeg" / "windows-x64",
        Path(r"C:\ffmpeg\bin"),
    ]
    for directory in dev_dirs:
        ffmpeg_candidate = directory / "ffmpeg.exe"
        ffprobe_candidate = directory / "ffprobe.exe"
        if ffmpeg_candidate.is_file() and ffprobe_candidate.is_file():
            return ffmpeg_candidate, ffprobe_candidate

    ffmpeg_in_path = shutil.which("ffmpeg")
    ffprobe_in_path = shutil.which("ffprobe")
    if ffmpeg_in_path and ffprobe_in_path:
        return Path(ffmpeg_in_path).resolve(), Path(ffprobe_in_path).resolve()

    raise SplitExecutionError(
        "Nie znaleziono narzędzi ffmpeg.exe oraz ffprobe.exe wymaganych do działania programu.",
        remediation_hint=(
            "Umieść ffmpeg.exe i ffprobe.exe w katalogu tools/ffmpeg/windows-x64 "
            "lub C:\\ffmpeg\\bin."
        ),
    )


class LocalFileSystemAdapter:
    """Produkcyjna implementacja FileSystemPort dla lokalnego systemu plików."""

    def validate_readable_file(self, path: Path) -> int:
        if not path.exists():
            raise ValidationError("Wybrany plik źródłowy nie istnieje.")
        if not path.is_file():
            raise ValidationError("Wskazana ścieżka źródłowa nie jest plikiem.")

        try:
            size = path.stat().st_size
            with path.open("rb") as handle:
                handle.read(64)
        except PermissionError as exc:
            raise ValidationError(
                "Brak uprawnień do odczytu wybranego pliku źródłowego.",
                remediation_hint=(
                    "Sprawdź uprawnienia pliku lub czy nie jest zablokowany przez inny program."
                ),
            ) from exc
        except OSError as exc:
            raise ValidationError(
                f"Nie można odczytać pliku źródłowego: {exc.strerror or exc}"
            ) from exc

        if size <= 0:
            raise ValidationError("Wybrany plik źródłowy jest pusty (0 bajtów).")

        return size

    def ensure_writable_output_dir(self, output_dir: Path, required_bytes: int) -> Path:
        if output_dir.exists() and not output_dir.is_dir():
            raise ValidationError("Wskazana ścieżka docelowa istnieje, ale nie jest folderem.")

        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except PermissionError as exc:
            raise ValidationError(
                "Brak uprawnień do utworzenia folderu docelowego.",
                remediation_hint=(
                    "Wybierz inny folder docelowy (np. w Dokumentach lub na Pulpicie)."
                ),
            ) from exc
        except OSError as exc:
            raise ValidationError(
                f"Nie udało się utworzyć folderu docelowego: {exc.strerror or exc}"
            ) from exc

        try:
            usage = shutil.disk_usage(output_dir)
        except OSError:
            usage = None

        if usage is not None and required_bytes > 0 and usage.free < required_bytes:
            free_mb = usage.free / (1024 * 1024)
            req_mb = required_bytes / (1024 * 1024)
            raise InsufficientDiskSpaceError(
                f"Za mało wolnego miejsca na dysku docelowym "
                f"(dostępne ok. {free_mb:.1f} MB, wymagane ok. {req_mb:.1f} MB).",
                remediation_hint="Zwolnij miejsce na dysku lub wybierz folder na innym dysku.",
            )

        try:
            raw_work_dir = tempfile.mkdtemp(prefix=WORK_DIR_PREFIX, dir=output_dir)
            return Path(raw_work_dir)
        except PermissionError as exc:
            raise ValidationError(
                "Folder docelowy nie pozwala na zapis plików.",
                remediation_hint=(
                    "Wybierz folder, do którego Twoje konto użytkownika ma prawo zapisu."
                ),
            ) from exc
        except OSError as exc:
            raise ValidationError(
                f"Nie można zapisać danych w folderze docelowym: {exc.strerror or exc}"
            ) from exc

    def path_exists(self, path: Path) -> bool:
        return path.exists()

    def move_without_overwrite(self, src: Path, dst: Path) -> None:
        if dst.exists():
            raise CollisionDuringSplitError(
                f"W trakcie dzielenia wykryto istniejący plik o nazwie „{dst.name}”. "
                "Zadanie zostało przerwane bez nadpisywania pliku.",
                remediation_hint=(
                    "Zachowano części utworzone wcześniej. Usuń kolidujący plik z folderu "
                    "docelowego lub wybierz inny folder i uruchom zadanie ponownie."
                ),
            )
        try:
            # Na Windows os.rename kończy się błędem FileExistsError, jeśli dst istnieje.
            os.rename(src, dst)
        except FileExistsError as exc:
            raise CollisionDuringSplitError(
                f"W trakcie dzielenia wykryto istniejący plik o nazwie „{dst.name}”. "
                "Zadanie zostało przerwane bez nadpisywania pliku.",
                remediation_hint=(
                    "Zachowano części utworzone wcześniej. Usuń kolidujący plik z folderu "
                    "docelowego lub wybierz inny folder i uruchom zadanie ponownie."
                ),
            ) from exc
        except OSError as exc:
            raise SplitExecutionError(
                f"Nie udało się zapisać części „{dst.name}” w folderze docelowym: "
                f"{exc.strerror or exc}",
                remediation_hint="Sprawdź dostępność dysku docelowego i wolne miejsce.",
            ) from exc

    def cleanup_work_dir(self, work_dir: Path) -> None:
        if work_dir.exists() and work_dir.is_dir() and work_dir.name.startswith(WORK_DIR_PREFIX):
            shutil.rmtree(work_dir, ignore_errors=True)
