"""Wspólne fikstury testów integracyjnych generujące syntetyczne pliki MP3 i M4A."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from audio_splitter.application.split_audio import SplitAudioUseCase
from audio_splitter.infrastructure.ffmpeg.backend import FfmpegSplitterBackend
from audio_splitter.infrastructure.ffmpeg.probe import SUBPROCESS_FLAGS, FfprobeAdapter
from audio_splitter.infrastructure.platform.windows.paths import (
    LocalFileSystemAdapter,
    resolve_ffmpeg_binaries,
)


@pytest.fixture(scope="session")
def ffmpeg_binaries() -> tuple[Path, Path]:
    return resolve_ffmpeg_binaries()


@pytest.fixture
def probe_adapter(ffmpeg_binaries: tuple[Path, Path]) -> FfprobeAdapter:
    return FfprobeAdapter(ffmpeg_binaries[1])


@pytest.fixture
def splitter_backend(ffmpeg_binaries: tuple[Path, Path]) -> FfmpegSplitterBackend:
    return FfmpegSplitterBackend(ffmpeg_binaries[0])


@pytest.fixture
def use_case(
    probe_adapter: FfprobeAdapter, splitter_backend: FfmpegSplitterBackend
) -> SplitAudioUseCase:
    return SplitAudioUseCase(
        probe_port=probe_adapter,
        splitter_port=splitter_backend,
        fs_port=LocalFileSystemAdapter(),
    )


def generate_audio_sample(
    ffmpeg_path: Path,
    target_path: Path,
    *,
    duration: float,
    codec: str,
    with_cover: bool = False,
    metadata: dict[str, str] | None = None,
) -> Path:
    """Generuje syntetyczny plik MP3 lub M4A (opcjonalnie z okładką PNG i tagami)."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(ffmpeg_path),
        "-hide_banner",
        "-nostdin",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:sample_rate=44100:duration={duration}",
    ]
    if with_cover:
        cmd.extend(
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=navy:s=64x64:d=1",
                "-map",
                "0:a:0",
                "-map",
                "1:v:0",
            ]
        )
    else:
        cmd.extend(["-map", "0:a:0"])

    if codec == "mp3":
        cmd.extend(["-c:a", "libmp3lame", "-b:a", "128k", "-id3v2_version", "3"])
    elif codec == "aac":
        cmd.extend(["-c:a", "aac", "-b:a", "128k"])
    else:
        raise ValueError(f"Unsupported test codec: {codec}")

    if with_cover:
        cmd.extend(["-c:v", "png", "-disposition:v:0", "attached_pic"])

    for key, value in (metadata or {}).items():
        cmd.extend(["-metadata", f"{key}={value}"])

    cmd.append(str(target_path))

    res = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=SUBPROCESS_FLAGS,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Failed to synthesize audio {target_path}: {res.stderr}")
    return target_path
