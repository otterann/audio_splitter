"""Skrypt budujący kompletną paczkę portable ZIP (PyInstaller + FFmpeg + GPLv3 + source/)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SPEC_FILE = PROJECT_ROOT / "packaging" / "audio_splitter.spec"
ICON_SCRIPT = PROJECT_ROOT / "packaging" / "generate_icon.py"
TOOLS_FFMPEG_DIR = PROJECT_ROOT / "tools" / "ffmpeg" / "windows-x64"
SYSTEM_FFMPEG_DIR = Path(r"C:\ffmpeg\bin")
DIST_DIR = PROJECT_ROOT / "dist"
BUILD_DIR = PROJECT_ROOT / "build"

APP_FOLDER_NAME = "AudioSplitter"
APP_VERSION = "0.1.0"
ZIP_FILENAME = f"AudioSplitter-{APP_VERSION}-windows-x64-portable.zip"

PYSIDE6_LICENSE_NOTICE = """PySide6 / Qt for Python License Notice
=======================================

This distribution bundles runtime libraries from PySide6 (Qt for Python)
developed by The Qt Company Ltd. (https://www.qt.io/qt-for-python).

- Component: PySide6 / shiboken6 / Qt 6 runtime libraries (QtCore, QtGui, QtWidgets)
- License: GNU Lesser General Public License v3.0 (LGPLv3) / GNU General Public License v3.0 (GPLv3)
- Upstream source code: https://code.qt.io/cgit/pyside/pyside-setup.git/ and https://code.qt.io/

Audio Splitter as a whole is distributed under the terms of the GNU General Public
License version 3.0 (GPLv3). Full license text is provided in the `LICENSE` file in
the root folder of this archive, and complete Audio Splitter source code is included
in the `source/` directory.
"""


def _ensure_ffmpeg_in_tools() -> tuple[Path, Path]:
    TOOLS_FFMPEG_DIR.mkdir(parents=True, exist_ok=True)
    ffmpeg_dst = TOOLS_FFMPEG_DIR / "ffmpeg.exe"
    ffprobe_dst = TOOLS_FFMPEG_DIR / "ffprobe.exe"

    if not ffmpeg_dst.is_file() and (SYSTEM_FFMPEG_DIR / "ffmpeg.exe").is_file():
        shutil.copy2(SYSTEM_FFMPEG_DIR / "ffmpeg.exe", ffmpeg_dst)
    if not ffprobe_dst.is_file() and (SYSTEM_FFMPEG_DIR / "ffprobe.exe").is_file():
        shutil.copy2(SYSTEM_FFMPEG_DIR / "ffprobe.exe", ffprobe_dst)

    if not ffmpeg_dst.is_file() or not ffprobe_dst.is_file():
        raise FileNotFoundError(
            f"Brak wymaganych binariów ffmpeg.exe / ffprobe.exe w {TOOLS_FFMPEG_DIR}"
        )
    return ffmpeg_dst, ffprobe_dst


def _copy_source_tree(target_source_dir: Path) -> None:
    target_source_dir.mkdir(parents=True, exist_ok=True)
    ignore_patterns = shutil.ignore_patterns(
        "__pycache__",
        "*.pyc",
        "*.pyo",
        ".pytest_cache",
        ".ruff_cache",
        "*.egg-info",
    )

    for folder_name in ("src", "packaging", "tests"):
        src_folder = PROJECT_ROOT / folder_name
        if src_folder.is_dir():
            shutil.copytree(
                src_folder,
                target_source_dir / folder_name,
                ignore=ignore_patterns,
                dirs_exist_ok=True,
            )

    for file_name in ("pyproject.toml", "README.md", "LICENSE", "SPECYFIKACJA.md"):
        src_file = PROJECT_ROOT / file_name
        if src_file.is_file():
            shutil.copy2(src_file, target_source_dir / file_name)


def build_portable_zip() -> Path:
    print("[1/5] Sprawdzanie ikony oraz binariów FFmpeg...")
    subprocess.run([sys.executable, str(ICON_SCRIPT)], check=True)
    ffmpeg_bin, ffprobe_bin = _ensure_ffmpeg_in_tools()

    license_file = PROJECT_ROOT / "LICENSE"
    if not license_file.is_file():
        raise FileNotFoundError(f"Brak pliku licencji GNU GPL v3.0: {license_file}")

    print("[2/5] Budowanie aplikacji za pomocą PyInstallera (--onedir --windowed)...")
    pyinstaller_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR / "pyinstaller"),
        str(SPEC_FILE),
    ]
    subprocess.run(pyinstaller_cmd, check=True)

    pyinstaller_app_dir = DIST_DIR / APP_FOLDER_NAME
    if not (pyinstaller_app_dir / "AudioSplitter.exe").is_file():
        raise RuntimeError("PyInstaller nie wygenerował pliku AudioSplitter.exe.")

    print("[3/5] Składanie folderu dystrybucyjnego (FFmpeg, LICENSE, LICENSES/, source/)...")
    staging_root = DIST_DIR / "_staging_portable"
    if staging_root.exists():
        shutil.rmtree(staging_root)

    bundle_dir = staging_root / APP_FOLDER_NAME
    shutil.copytree(pyinstaller_app_dir, bundle_dir)

    # Binaria FFmpeg bezpośrednio obok pliku .exe
    shutil.copy2(ffmpeg_bin, bundle_dir / "ffmpeg.exe")
    shutil.copy2(ffprobe_bin, bundle_dir / "ffprobe.exe")

    # Plik LICENSE (GNU GPL v3.0) oraz instrukcja użytkownika
    shutil.copy2(license_file, bundle_dir / "LICENSE")
    win_readme = PROJECT_ROOT / "packaging" / "windows" / "README.md"
    if win_readme.is_file():
        shutil.copy2(win_readme, bundle_dir / "README.md")

    # Katalog LICENSES/ (FFmpeg + PySide6/Qt + kopia GPLv3)
    licenses_dir = bundle_dir / "LICENSES"
    licenses_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg_notice = TOOLS_FFMPEG_DIR / "LICENSES.txt"
    if ffmpeg_notice.is_file():
        shutil.copy2(ffmpeg_notice, licenses_dir / "FFMPEG_LICENSE_NOTICE.txt")
    if Path(r"C:\ffmpeg\README.txt").is_file():
        shutil.copy2(Path(r"C:\ffmpeg\README.txt"), licenses_dir / "FFMPEG_BUILD_INFO.txt")
    (licenses_dir / "PYSIDE6_QT_LICENSE_NOTICE.txt").write_text(
        PYSIDE6_LICENSE_NOTICE, encoding="utf-8"
    )
    shutil.copy2(license_file, licenses_dir / "GPL-3.0.txt")

    # Katalog source/ z pełnym kodem źródłowym aplikacji
    _copy_source_tree(bundle_dir / "source")

    print("[4/5] Tworzenie archiwum portable ZIP...")
    zip_path = DIST_DIR / ZIP_FILENAME
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(
        zip_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as zf:
        for item in sorted(bundle_dir.rglob("*")):
            arcname = item.relative_to(staging_root)
            zf.write(item, arcname=str(arcname))

    shutil.rmtree(staging_root, ignore_errors=True)

    print("[5/5] Weryfikacja zawartości paczki ZIP...")
    required_entries = {
        f"{APP_FOLDER_NAME}/AudioSplitter.exe",
        f"{APP_FOLDER_NAME}/ffmpeg.exe",
        f"{APP_FOLDER_NAME}/ffprobe.exe",
        f"{APP_FOLDER_NAME}/LICENSE",
        f"{APP_FOLDER_NAME}/LICENSES/FFMPEG_LICENSE_NOTICE.txt",
        f"{APP_FOLDER_NAME}/LICENSES/PYSIDE6_QT_LICENSE_NOTICE.txt",
        f"{APP_FOLDER_NAME}/source/pyproject.toml",
        f"{APP_FOLDER_NAME}/source/README.md",
        f"{APP_FOLDER_NAME}/source/LICENSE",
        f"{APP_FOLDER_NAME}/source/src/audio_splitter/__main__.py",
        f"{APP_FOLDER_NAME}/source/packaging/build_portable.py",
    }
    with zipfile.ZipFile(zip_path, mode="r") as zf:
        names = set(zf.namelist())
        missing = required_entries - names
        if missing:
            raise RuntimeError(f"W archiwum ZIP brakuje wymaganych plików: {sorted(missing)}")

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"Gotowe! Utworzono paczkę portable: {zip_path} ({size_mb:.1f} MB)")
    return zip_path


if __name__ == "__main__":
    build_portable_zip()
