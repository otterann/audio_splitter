"""Testy integracyjne FFmpeg/FFprobe dla plików M4A (AAC), polskich ścieżek i okładek."""

from __future__ import annotations

import hashlib
from pathlib import Path

from audio_splitter.application.split_audio import SplitAudioUseCase
from audio_splitter.domain.models import SplitOutcomeStatus, SplitRequest
from audio_splitter.infrastructure.ffmpeg.probe import FfprobeAdapter
from tests.integration.conftest import generate_audio_sample


class TestFfmpegM4aIntegration:
    def test_splits_m4a_with_diacritics_and_zero_start_time(
        self,
        tmp_path: Path,
        ffmpeg_binaries: tuple[Path, Path],
        probe_adapter: FfprobeAdapter,
        use_case: SplitAudioUseCase,
    ) -> None:
        subdir = tmp_path / "Nagrania z dyktafonu – Łódź"
        source = generate_audio_sample(
            ffmpeg_binaries[0],
            subdir / "Spotkanie zespołu ąęćłńóśźż.m4a",
            duration=13.2,
            codec="aac",
        )
        source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
        out_dir = tmp_path / "Wyniki M4A"

        result = use_case.execute(
            SplitRequest(
                input_path=source,
                output_dir=out_dir,
                segment_seconds=5.0,
                separator="_część_",
            )
        )

        assert result.status == SplitOutcomeStatus.SUCCESS
        assert hashlib.sha256(source.read_bytes()).hexdigest() == source_sha
        assert len(result.created_files) == 3

        expected_durations = [5.0, 5.0, 3.2]
        for part_path, expected_dur in zip(result.created_files, expected_durations, strict=True):
            assert part_path.suffix == ".m4a"
            info = probe_adapter.probe(part_path)
            assert info.codec_name == "aac"
            assert abs(info.start_time_seconds) < 0.05
            assert abs(info.duration_seconds - expected_dur) < 0.25

    def test_splits_m4a_with_attached_cover_art_without_muxer_error(
        self,
        tmp_path: Path,
        ffmpeg_binaries: tuple[Path, Path],
        probe_adapter: FfprobeAdapter,
        use_case: SplitAudioUseCase,
    ) -> None:
        source = generate_audio_sample(
            ffmpeg_binaries[0],
            tmp_path / "podcast_z_okladka.m4a",
            duration=11.8,
            codec="aac",
            with_cover=True,
        )
        src_info = probe_adapter.probe(source)
        assert src_info.has_attached_pic is True

        out_dir = tmp_path / "out_cover"
        result = use_case.execute(
            SplitRequest(input_path=source, output_dir=out_dir, segment_seconds=5.0)
        )

        assert result.status == SplitOutcomeStatus.SUCCESS
        assert len(result.created_files) == 3
        for part in result.created_files:
            part_info = probe_adapter.probe(part)
            assert part_info.has_attached_pic is False
            assert part_info.codec_name == "aac"

    def test_m4a_short_tail_merged_into_penultimate_segment(
        self,
        tmp_path: Path,
        ffmpeg_binaries: tuple[Path, Path],
        probe_adapter: FfprobeAdapter,
        use_case: SplitAudioUseCase,
    ) -> None:
        source = generate_audio_sample(
            ffmpeg_binaries[0],
            tmp_path / "krotki_ogon.m4a",
            duration=10.5,
            codec="aac",
        )
        out_dir = tmp_path / "out_tail_m4a"
        result = use_case.execute(
            SplitRequest(input_path=source, output_dir=out_dir, segment_seconds=5.0)
        )

        assert result.status == SplitOutcomeStatus.SUCCESS
        assert len(result.created_files) == 2
        info_last = probe_adapter.probe(result.created_files[1])
        assert 5.1 <= info_last.duration_seconds <= 5.9
