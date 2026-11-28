"""Testy integracyjne zachowania podstawowych metadanych tekstowych (best-effort)."""

from __future__ import annotations

from pathlib import Path

import pytest

from audio_splitter.application.split_audio import SplitAudioUseCase
from audio_splitter.domain.models import SplitOutcomeStatus, SplitRequest
from audio_splitter.infrastructure.ffmpeg.probe import FfprobeAdapter
from tests.integration.conftest import generate_audio_sample


@pytest.mark.parametrize(
    ("ext", "codec"),
    [
        (".mp3", "mp3"),
        (".m4a", "aac"),
    ],
)
def test_preserves_basic_text_tags_and_strips_cover_art(
    tmp_path: Path,
    ffmpeg_binaries: tuple[Path, Path],
    probe_adapter: FfprobeAdapter,
    use_case: SplitAudioUseCase,
    ext: str,
    codec: str,
) -> None:
    source = generate_audio_sample(
        ffmpeg_binaries[0],
        tmp_path / f"wyklad_ historia{ext}",
        duration=12.5,
        codec=codec,
        with_cover=True,
        metadata={
            "title": "Wykład 04 – Historia Nauki",
            "artist": "Prof. Anna Kowalska",
        },
    )
    out_dir = tmp_path / f"out_{codec}"
    result = use_case.execute(
        SplitRequest(input_path=source, output_dir=out_dir, segment_seconds=5.0)
    )

    assert result.status == SplitOutcomeStatus.SUCCESS
    assert len(result.created_files) == 3

    for part_path in result.created_files:
        info = probe_adapter.probe(part_path)
        assert info.has_attached_pic is False
        lower_tags = {k.lower(): v for k, v in info.tags.items()}
        assert lower_tags.get("title") == "Wykład 04 – Historia Nauki"
        assert lower_tags.get("artist") == "Prof. Anna Kowalska"
