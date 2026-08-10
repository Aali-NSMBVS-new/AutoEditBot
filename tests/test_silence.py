from pathlib import Path

import pytest

from autoeditbot.media import silence
from autoeditbot.media.operations import OperationError

LOG = """
[silencedetect @ 0x1] silence_start: 2.5
[silencedetect @ 0x1] silence_end: 4.0 | silence_duration: 1.5
[silencedetect @ 0x1] silence_start: 7.25
[silencedetect @ 0x1] silence_end: 8.5 | silence_duration: 1.25
"""


def test_parse_silences() -> None:
    assert silence.parse_silences(LOG, duration=10) == [(2.5, 4.0), (7.25, 8.5)]


def test_parse_silences_closes_trailing_silence_at_duration() -> None:
    log = "[silencedetect] silence_start: 9.0\n"
    assert silence.parse_silences(log, duration=12) == [(9.0, 12.0)]


def test_merge_segments() -> None:
    assert silence.merge_segments([(0, 1), (1, 2), (5, 6)], gap=0.0) == [(0, 2), (5, 6)]


def test_keep_segments_inverts_silences_with_padding() -> None:
    kept = silence.keep_segments([(2.5, 4.0), (7.25, 8.5)], duration=10, padding=0.1)
    assert kept == [(0.0, 2.6), (3.9, 7.35), (8.4, 10.0)]


def test_keep_segments_drops_slivers() -> None:
    kept = silence.keep_segments([(0.0, 5.0), (5.1, 10.0)], duration=10, padding=0.0)
    assert kept == []


def test_cut_filter_builds_atrim_concat_graph() -> None:
    graph = silence.cut_filter([(0.0, 1.0), (2.0, 3.0)])
    assert "atrim=start=0.0:end=1.0" in graph
    assert graph.endswith("[a0][a1]concat=n=2:v=0:a=1[out]")


def test_cut_filter_requires_segments() -> None:
    with pytest.raises(OperationError):
        silence.cut_filter([])


def test_cut_args_maps_the_concat_output() -> None:
    args = silence.cut_args(Path("in.mp3"), Path("out.mp3"), [(0.0, 1.0), (2.0, 3.0)])
    assert args[args.index("-map") + 1] == "[out]"
