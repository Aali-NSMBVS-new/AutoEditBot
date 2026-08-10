from pathlib import Path

import pytest

from autoeditbot.media import operations as ops

SOURCE = Path("in.mp3")
DEST = Path("out.mp3")


@pytest.mark.parametrize(
    ("value", "expected"),
    [("12", 12.0), ("1:30", 90.0), ("01:02:03", 3723.0), ("2.5", 2.5), ("0:00:01.25", 1.25)],
)
def test_parse_timecode(value: str, expected: float) -> None:
    assert ops.parse_timecode(value) == pytest.approx(expected)


@pytest.mark.parametrize("value", ["", "abc", "1:2:3:4", "-5", "90:1:1:1"])
def test_parse_timecode_rejects_garbage(value: str) -> None:
    with pytest.raises(ops.OperationError):
        ops.parse_timecode(value)


def test_format_timecode() -> None:
    assert ops.format_timecode(3723.5) == "01:02:03.500"
    assert ops.format_timecode(-1) == "00:00:00.000"


@pytest.mark.parametrize("factor", [0.3, 0.5, 1.0, 1.75, 2.0, 3.0, 4.0])
def test_atempo_chain_multiplies_back_to_factor(factor: float) -> None:
    chain = ops.atempo_chain(factor)
    product = 1.0
    for item in chain:
        value = float(item.split("=")[1])
        assert 0.5 <= value <= 2.0
        product *= value
    assert product == pytest.approx(factor, rel=1e-4)


@pytest.mark.parametrize("factor", [0.1, 10])
def test_atempo_chain_rejects_extremes(factor: float) -> None:
    with pytest.raises(ops.OperationError):
        ops.atempo_chain(factor)


def test_encode_args_uses_container_codec() -> None:
    assert ops.encode_args(Path("out.wav")) == ["-c:a", "pcm_s16le"]
    assert ops.encode_args(Path("out.mp3"), "320k") == ["-c:a", "libmp3lame", "-b:a", "320k"]


def test_encode_args_rejects_unknown_format() -> None:
    with pytest.raises(ops.OperationError):
        ops.encode_args(Path("out.xyz"))


def test_trim_args_seeks_before_input() -> None:
    args = ops.trim_args(SOURCE, DEST, 5, 10)
    assert args.index("-ss") < args.index("-i")
    assert args[args.index("-to") + 1] == "00:00:10.000"


def test_trim_args_rejects_inverted_range() -> None:
    with pytest.raises(ops.OperationError):
        ops.trim_args(SOURCE, DEST, 10, 5)


def test_pitch_args_keeps_duration() -> None:
    args = ops.pitch_args(SOURCE, DEST, 12, sample_rate=44100)
    audio_filter = args[args.index("-af") + 1]
    assert "asetrate=88200" in audio_filter
    assert "aresample=44100" in audio_filter
    assert "atempo=0.5" in audio_filter


def test_pitch_args_rejects_out_of_range() -> None:
    with pytest.raises(ops.OperationError):
        ops.pitch_args(SOURCE, DEST, 30)


def test_volume_filter() -> None:
    assert "volume=-6.0dB" in ops.volume_args(SOURCE, DEST, -6.0)


def test_normalize_resamples_back_to_the_source_rate() -> None:
    args = ops.normalize_args(SOURCE, DEST, sample_rate=48000)
    assert args[args.index("-af") + 1] == "loudnorm=I=-16.0:LRA=11:TP=-1.5"
    assert args[args.index("-ar") + 1] == "48000"


def test_normalize_falls_back_to_a_default_rate() -> None:
    args = ops.normalize_args(SOURCE, DEST, sample_rate=None)
    assert args[args.index("-ar") + 1] == str(ops.DEFAULT_SAMPLE_RATE)


def test_fade_args_places_fade_out_at_the_end() -> None:
    audio_filter = ops.fade_args(SOURCE, DEST, 1, 2, duration=10)[
        ops.fade_args(SOURCE, DEST, 1, 2, duration=10).index("-af") + 1
    ]
    assert "afade=t=in:st=0:d=1" in audio_filter
    assert "afade=t=out:st=8.000:d=2" in audio_filter


def test_fade_args_validation() -> None:
    with pytest.raises(ops.OperationError):
        ops.fade_args(SOURCE, DEST, 0, 0, duration=10)
    with pytest.raises(ops.OperationError):
        ops.fade_args(SOURCE, DEST, 8, 8, duration=10)


def test_concat_args_hard_cut_and_crossfade() -> None:
    sources = [Path("a.mp3"), Path("b.mp3"), Path("c.mp3")]
    hard = ops.concat_args(sources, DEST)
    graph = hard[hard.index("-filter_complex") + 1]
    assert "concat=n=3:v=0:a=1[out]" in graph

    faded = ops.concat_args(sources, DEST, crossfade=1.5)
    graph = faded[faded.index("-filter_complex") + 1]
    assert graph.count("acrossfade=d=1.5") == 2
    assert graph.endswith("[out]")


def test_concat_args_needs_two_tracks() -> None:
    with pytest.raises(ops.OperationError):
        ops.concat_args([Path("a.mp3")], DEST)


def test_concat_args_rejects_crossfade_longer_than_shortest_track() -> None:
    sources = [Path("a.mp3"), Path("b.mp3")]
    with pytest.raises(ops.OperationError, match="shortest track"):
        ops.concat_args(sources, DEST, crossfade=8, shortest_track=5)
    assert ops.concat_args(sources, DEST, crossfade=2, shortest_track=5)


def test_waveform_args_bounds() -> None:
    assert "showwavespic=s=1280x320" in " ".join(ops.waveform_args(SOURCE, Path("out.png")))
    with pytest.raises(ops.OperationError):
        ops.waveform_args(SOURCE, Path("out.png"), width=10, height=10)
