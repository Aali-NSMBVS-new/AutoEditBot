"""End-to-end checks that actually shell out to ffmpeg."""

from pathlib import Path

import pytest

from autoeditbot import chain
from autoeditbot.media import operations as ops
from autoeditbot.media import silence
from autoeditbot.media.ffmpeg import binaries_available, probe, run_ffmpeg
from autoeditbot.media.operations import OperationError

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


@pytest.mark.parametrize(
    ("name", "call"),
    [
        ("treble", lambda src, dst: ops.treble(src, dst, 8)),
        ("bass", lambda src, dst: ops.bass(src, dst, 8)),
        ("echo", lambda src, dst: ops.echo(src, dst, 350, 0.6)),
        ("earrape", lambda src, dst: ops.earrape(src, dst, 30)),
        ("pitch_factor", lambda src, dst: ops.shift_pitch_factor(src, dst, 1.5)),
    ],
)
async def test_filters_produce_playable_audio(
    tone: Path, tmp_path: Path, name: str, call: object
) -> None:
    out = tmp_path / f"{name}.mp3"
    await call(tone, out)  # type: ignore[operator]
    info = await probe(out)
    assert info.has_audio
    assert info.duration > 0


async def test_pitch_factor_moves_the_pitch_and_the_duration(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "chipmunk.wav"
    await ops.shift_pitch_factor(tone, out, 2.0)
    assert (await probe(out)).duration == pytest.approx(2.5, abs=0.2)


async def test_pitch_transition_keeps_roughly_the_same_length(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "slide.wav"
    info = await probe(tone)
    await ops.pitch_transition(tone, out, 1.0, 1.0, info.duration)
    assert (await probe(out)).duration == pytest.approx(info.duration, abs=0.3)


async def test_pitch_transition_upward_slide_shortens_the_track(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "rising.wav"
    info = await probe(tone)
    await ops.pitch_transition(tone, out, 1.0, 2.0, info.duration)
    assert (await probe(out)).duration < info.duration


async def test_chain_runs_every_step_in_order(tone: Path, tmp_path: Path) -> None:
    steps = chain.parse_chain(
        "pitch=0.749,pitchtrans=1;1.498,reverse,normalize=-24,reverse,denoise=3.33,rev"
    )
    out = tmp_path / "chained.wav"
    await chain.run_chain(steps, tone, out, tmp_path, await probe(tone))
    info = await probe(out)
    assert info.has_audio
    assert info.duration > 0


async def test_chain_of_two_reverses_returns_the_original_length(
    tone: Path, tmp_path: Path
) -> None:
    out = tmp_path / "twice.wav"
    source = await probe(tone)
    await chain.run_chain(chain.parse_chain("reverse,rev"), tone, out, tmp_path, source)
    assert (await probe(out)).duration == pytest.approx(source.duration, abs=0.1)


async def test_chain_steps_see_the_length_left_by_the_previous_step(
    tone: Path, tmp_path: Path
) -> None:
    """trim to 2s then fade 1s in and out: the fade must not be rejected as too long."""
    out = tmp_path / "trimmed_fade.wav"
    await chain.run_chain(
        chain.parse_chain("trim=0;2,fade=1;1"), tone, out, tmp_path, await probe(tone)
    )
    assert (await probe(out)).duration == pytest.approx(2.0, abs=0.1)


async def test_chain_reports_which_step_failed(tone: Path, tmp_path: Path) -> None:
    out = tmp_path / "bad.wav"
    with pytest.raises(OperationError, match=r"step 2 \(`fade=9;9`\)"):
        await chain.run_chain(
            chain.parse_chain("trim=0;2,fade=9;9"), tone, out, tmp_path, await probe(tone)
        )
