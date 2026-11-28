"""Testy integracyjne FFmpeg/FFprobe dla plików MP3, kolizji, błędów i anulowania."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from audio_splitter.application.ports import CancellationToken
from audio_splitter.application.split_audio import SplitAudioUseCase
from audio_splitter.domain.models import (
    ProbeError,
    SplitOutcomeStatus,
    SplitRequest,
    ValidationError,
)
from audio_splitter.infrastructure.ffmpeg.probe import FfprobeAdapter
from audio_splitter.infrastructure.platform.windows.paths import LocalFileSystemAdapter
from tests.integration.conftest import generate_audio_sample


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestFfmpegMp3Integration:
    def test_splits_mp3_stream_copy_with_zero_start_time_and_intact_source(
        self,
        tmp_path: Path,
        ffmpeg_binaries: tuple[Path, Path],
        probe_adapter: FfprobeAdapter,
        use_case: SplitAudioUseCase,
    ) -> None:
        source = generate_audio_sample(
            ffmpeg_binaries[0],
            tmp_path / "wyklad_fizyka.mp3",
            duration=13.4,
            codec="mp3",
        )
        original_hash = _sha256(source)
        out_dir = tmp_path / "out"

        result = use_case.execute(
            SplitRequest(
                input_path=source,
                output_dir=out_dir,
                segment_seconds=5.0,
                separator="_part_",
            )
        )

        assert result.status == SplitOutcomeStatus.SUCCESS
        assert _sha256(source) == original_hash
        assert [p.name for p in result.created_files] == [
            "wyklad_fizyka_part_01.mp3",
            "wyklad_fizyka_part_02.mp3",
            "wyklad_fizyka_part_03.mp3",
        ]

        expected_durations = [5.0, 5.0, 3.4]
        for part_path, expected_dur in zip(result.created_files, expected_durations, strict=True):
            info = probe_adapter.probe(part_path)
            assert info.codec_name in {"mp3", "mp3float"}
            assert abs(info.start_time_seconds) < 0.1
            assert abs(info.duration_seconds - expected_dur) < 0.25

    def test_short_tail_under_one_second_stays_in_penultimate_mp3_part(
        self,
        tmp_path: Path,
        ffmpeg_binaries: tuple[Path, Path],
        probe_adapter: FfprobeAdapter,
        use_case: SplitAudioUseCase,
    ) -> None:
        source = generate_audio_sample(
            ffmpeg_binaries[0],
            tmp_path / "spotkanie.mp3",
            duration=10.45,
            codec="mp3",
        )
        out_dir = tmp_path / "out_tail"

        result = use_case.execute(
            SplitRequest(
                input_path=source,
                output_dir=out_dir,
                segment_seconds=5.0,
                separator="",
            )
        )

        assert result.status == SplitOutcomeStatus.SUCCESS
        assert [p.name for p in result.created_files] == [
            "spotkanie01.mp3",
            "spotkanie02.mp3",
        ]
        second_info = probe_adapter.probe(result.created_files[1])
        assert 5.1 <= second_info.duration_seconds <= 5.8

    def test_collision_creates_consistent_series_without_overwriting(
        self,
        tmp_path: Path,
        ffmpeg_binaries: tuple[Path, Path],
        use_case: SplitAudioUseCase,
    ) -> None:
        source = generate_audio_sample(
            ffmpeg_binaries[0],
            tmp_path / "nagranie.mp3",
            duration=12.0,
            codec="mp3",
        )
        out_dir = tmp_path / "out_collision"
        out_dir.mkdir()
        existing_file = out_dir / "nagranie_part_02.mp3"
        existing_file.write_bytes(b"DO_NOT_OVERWRITE")

        result = use_case.execute(
            SplitRequest(input_path=source, output_dir=out_dir, segment_seconds=5.0)
        )

        assert result.status == SplitOutcomeStatus.SUCCESS
        assert existing_file.read_bytes() == b"DO_NOT_OVERWRITE"
        assert [p.name for p in result.created_files] == [
            "nagranie (1)_part_01.mp3",
            "nagranie (1)_part_02.mp3",
            "nagranie (1)_part_03.mp3",
        ]

    def test_corrupted_file_and_fake_extension_fail_cleanly(
        self,
        tmp_path: Path,
        ffmpeg_binaries: tuple[Path, Path],
        use_case: SplitAudioUseCase,
    ) -> None:
        corrupted = tmp_path / "uszkodzony.mp3"
        corrupted.write_bytes(b"NOT_AN_AUDIO_FILE_AT_ALL_1234567890")

        with pytest.raises(ProbeError):
            use_case.inspect_input(corrupted)

        bad_res = use_case.execute(
            SplitRequest(input_path=corrupted, output_dir=tmp_path / "out", segment_seconds=5.0)
        )
        assert bad_res.status == SplitOutcomeStatus.ERROR
        assert len(bad_res.created_files) == 0

        # Plik AAC zapisany pod rozszerzeniem .mp3 -> musi zostać odrzucony przez walidację kodeka
        fake_mp3 = tmp_path / "udawany.mp3"
        aac_real = generate_audio_sample(
            ffmpeg_binaries[0],
            tmp_path / "prawdziwy.m4a",
            duration=8.0,
            codec="aac",
        )
        fake_mp3.write_bytes(aac_real.read_bytes())

        with pytest.raises(ValidationError):
            use_case.inspect_input(fake_mp3)

    def test_cancel_during_real_ffmpeg_execution_cleans_temp_files(
        self,
        tmp_path: Path,
        ffmpeg_binaries: tuple[Path, Path],
        probe_adapter: FfprobeAdapter,
        splitter_backend: object,
    ) -> None:
        source = generate_audio_sample(
            ffmpeg_binaries[0],
            tmp_path / "dlugi_wyklad.mp3",
            duration=60.0,
            codec="mp3",
        )
        out_dir = tmp_path / "out_cancel"
        token = CancellationToken()

        class CancelAfterSecondPartFs(LocalFileSystemAdapter):
            def __init__(self) -> None:
                self.moved = 0

            def move_without_overwrite(self, src: Path, dst: Path) -> None:
                super().move_without_overwrite(src, dst)
                self.moved += 1
                if self.moved >= 2:
                    token.cancel()

        cancel_use_case = SplitAudioUseCase(
            probe_port=probe_adapter,
            splitter_port=splitter_backend,  # type: ignore[arg-type]
            fs_port=CancelAfterSecondPartFs(),
        )

        result = cancel_use_case.execute(
            SplitRequest(input_path=source, output_dir=out_dir, segment_seconds=5.0),
            cancel_token=token,
        )

        assert result.status == SplitOutcomeStatus.CANCELLED
        assert len(result.created_files) == 2
        for saved_part in result.created_files:
            info = probe_adapter.probe(saved_part)
            assert info.duration_seconds > 4.5

        leftover_temps = [p for p in out_dir.iterdir() if p.name.startswith(".audio_splitter_tmp_")]
        assert leftover_temps == []
