import re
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


@pytest.mark.parametrize("factor", [0.24, 4.1, 0])
def test_pitch_factor_rejects_extremes(factor: float) -> None:
    with pytest.raises(ops.OperationError):
        ops.pitch_factor_args(SOURCE, DEST, factor)


def test_pitch_factor_resamples_around_the_default_rate() -> None:
    chain = ops.pitch_factor_args(SOURCE, DEST, 2.0)[
        ops.pitch_factor_args(SOURCE, DEST, 2.0).index("-af") + 1
    ]
    assert chain == f"asetrate={ops.DEFAULT_SAMPLE_RATE * 2},aresample={ops.DEFAULT_SAMPLE_RATE}"


def test_pitch_transition_interpolates_between_the_two_factors() -> None:
    args = ops.pitch_transition_args(SOURCE, DEST, 1.0, 2.0, duration=8, steps=5)
    graph = args[args.index("-filter_complex") + 1]
    rates = [int(value) for value in re.findall(r"asetrate=(\d+)", graph)]
    assert rates == sorted(rates)
    assert rates[0] == ops.DEFAULT_SAMPLE_RATE
    assert rates[-1] == ops.DEFAULT_SAMPLE_RATE * 2
    assert graph.count("atrim=start=") == 5
    assert "concat=n=5:v=0:a=1[out]" in graph


def test_pitch_transition_slices_cover_the_whole_track() -> None:
    args = ops.pitch_transition_args(SOURCE, DEST, 1.0, 1.5, duration=10, steps=4)
    graph = args[args.index("-filter_complex") + 1]
    bounds = [float(value) for value in re.findall(r"atrim=start=([\d.]+)", graph)]
    ends = [float(value) for value in re.findall(r"atrim=start=[\d.]+:end=([\d.]+)", graph)]
    assert bounds == pytest.approx([0.0, 2.5, 5.0, 7.5])
    assert ends[-1] == pytest.approx(10.0)
    # Each slice is padded and cut back to its own share so the total length is unchanged.
    assert re.findall(r"apad,atrim=end=([\d.]+)", graph) == ["2.5000"] * 4


def test_pitch_transition_rejects_a_zero_length_track() -> None:
    with pytest.raises(ops.OperationError):
        ops.pitch_transition_args(SOURCE, DEST, 1.0, 2.0, duration=0)


@pytest.mark.parametrize(
    ("builder", "expected"),
    [(ops.treble_args, "treble=g=6"), (ops.bass_args, "bass=g=6")],
)
def test_eq_filters(builder: object, expected: str) -> None:
    args = builder(SOURCE, DEST, 6)  # type: ignore[operator]
    assert args[args.index("-af") + 1] == expected


@pytest.mark.parametrize("builder", [ops.treble_args, ops.bass_args])
def test_eq_filters_reject_absurd_gain(builder: object) -> None:
    with pytest.raises(ops.OperationError):
        builder(SOURCE, DEST, 40)  # type: ignore[operator]


def test_echo_args() -> None:
    args = ops.echo_args(SOURCE, DEST, 350, 0.6)
    assert args[args.index("-af") + 1] == "aecho=0.8:0.88:350:0.6"


@pytest.mark.parametrize(("delay", "decay"), [(0, 0.5), (6000, 0.5), (500, 0), (500, 1.5)])
def test_echo_rejects_bad_parameters(delay: float, decay: float) -> None:
    with pytest.raises(ops.OperationError):
        ops.echo_args(SOURCE, DEST, delay, decay)


def test_earrape_gains_then_crushes() -> None:
    chain = ops.earrape_args(SOURCE, DEST, 30)
    audio_filter = chain[chain.index("-af") + 1]
    assert audio_filter.startswith("volume=30dB,")
    assert "acrusher=" in audio_filter


@pytest.mark.parametrize("gain", [5, 80])
def test_earrape_rejects_gain_outside_the_band(gain: float) -> None:
    with pytest.raises(ops.OperationError):
        ops.earrape_args(SOURCE, DEST, gain)


@pytest.mark.parametrize("sample_rate", [None, 48000])
def test_pitch_ops_resample_around_the_input_rate(sample_rate: int | None) -> None:
    """A ratio built against the wrong rate shifts by the wrong amount, see rate_of()."""
    expected = ops.rate_of(sample_rate)
    factor_args = ops.pitch_factor_args(SOURCE, DEST, 2.0, expected)
    assert f"asetrate={expected * 2}" in factor_args[factor_args.index("-af") + 1]
    assert f"aresample={expected}" in factor_args[factor_args.index("-af") + 1]

    transition = ops.pitch_transition_args(SOURCE, DEST, 1.0, 1.0, 4, sample_rate=expected)
    graph = transition[transition.index("-filter_complex") + 1]
    assert set(re.findall(r"asetrate=(\d+)", graph)) == {str(expected)}
    assert set(re.findall(r"aresample=(\d+)", graph)) == {str(expected)}


def test_pitch_transition_undoes_the_tempo_change_of_every_slice() -> None:
    """Each slice's atempo must cancel its asetrate, or the sweep drags the tempo with it."""
    args = ops.pitch_transition_args(SOURCE, DEST, 0.5, 2.0, duration=8, steps=4, sample_rate=48000)
    graph = args[args.index("-filter_complex") + 1]
    for slice_chain in graph.split(";")[:-1]:
        rate = int(re.search(r"asetrate=(\d+)", slice_chain).group(1))  # type: ignore[union-attr]
        tempo = 1.0
        for value in re.findall(r"atempo=([\d.]+)", slice_chain):
            tempo *= float(value)
        assert tempo == pytest.approx(48000 / rate, rel=1e-3)
