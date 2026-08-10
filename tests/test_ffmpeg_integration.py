"""End-to-end checks that actually shell out to ffmpeg."""

from pathlib import Path

import pytest

from autoeditbot.media import operations as ops
from autoeditbot.media import silence
from autoeditbot.media.ffmpeg import binaries_available, probe, run_ffmpeg

pytestmark = pytest.mark.skipif(not binaries_available(), reason="ffmpeg is not installed")


@pytest.fixture
async def tone(tmp_path: Path) -> Path:
    """Five seconds of audio: 2s tone, 2s silence, 1s tone."""
    path = tmp_path / "tone.wav"
    await run_ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono:duration=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=880:duration=1",
            "-filter_complex",
            "[0:a][1:a][2:a]concat=n=3:v=0:a=1[out]",
            "-map",
            "[out]",
            "-ar",
            "44100",
            "-ac",
            "1",
            str(path),
        ]
    )
    return path


async def test_probe_reads_duration(tone: Path) -> None:
    info = await probe(tone)
    assert info.has_audio
    assert info.duration == pytest.approx(5.0, abs=0.2)


async def test_trim_produces_expected_length(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "trimmed.mp3"
    await ops.trim(tone, out, 1.0, 3.0)
    assert (await probe(out)).duration == pytest.approx(2.0, abs=0.2)


async def test_speed_halves_duration(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "fast.mp3"
    await ops.change_speed(tone, out, 2.0)
    assert (await probe(out)).duration == pytest.approx(2.5, abs=0.3)


async def test_pitch_keeps_duration(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "pitched.wav"
    await ops.shift_pitch(tone, out, 4)
    assert (await probe(out)).duration == pytest.approx(5.0, abs=0.3)


async def test_convert_changes_codec(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "converted.mp3"
    await ops.convert(tone, out, "128k")
    assert (await probe(out)).codec == "mp3"


async def test_fade_and_normalize_run(tone: Path, tmp_path: Path) -> None:
    faded = tmp_path / "faded.wav"
    await ops.fade(tone, faded, 0.5, 0.5, duration=5.0)
    normalized = tmp_path / "normalized.wav"
    await ops.normalize(faded, normalized, -16.0)
    assert normalized.stat().st_size > 0


@pytest.mark.parametrize("suffix", [".wav", ".ogg", ".flac", ".mp3"])
async def test_normalize_keeps_the_source_sample_rate(
    tone: Path, tmp_path: Path, suffix: str
) -> None:
    out = tmp_path / f"normalized{suffix}"
    await ops.normalize(tone, out, -16.0, sample_rate=44100)
    assert (await probe(out)).sample_rate == 44100


async def test_concat_sums_durations(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "joined.mp3"
    await ops.concat([tone, tone], out)
    assert (await probe(out)).duration == pytest.approx(10.0, abs=0.4)


async def test_waveform_renders_png(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "wave.png"
    await ops.waveform(tone, out, 640, 160)
    assert out.read_bytes().startswith(b"\x89PNG")


async def test_remove_silence_drops_the_gap(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "desilenced.wav"
    _, segments = await silence.remove_silence(
        tone, out, noise_db=-40, min_silence=0.5, duration=5.0, padding=0.1
    )
    assert len(segments) == 2
    assert (await probe(out)).duration == pytest.approx(3.2, abs=0.4)
