from __future__ import annotations

import pytest

from autoeditbot import chain
from autoeditbot.media.operations import OperationError

EXAMPLE = "pitch=0.749,pitchtrans=1;1.498,reverse,normalize=-24,reverse,denoise=3.33,rev"


def test_parses_the_documented_example() -> None:
    steps = chain.parse_chain(EXAMPLE)
    assert [step.step.name for step in steps] == [
        "pitch",
        "pitchtransition",
        "reverse",
        "normalize",
        "reverse",
        "denoise",
        "reverse",
    ]
    assert steps[0].values == [0.749]
    assert steps[1].values == [1.0, 1.498]
    assert steps[3].values == [-24.0]
    assert steps[6].values == []


def test_order_is_preserved_and_repeats_are_kept() -> None:
    steps = chain.parse_chain("bass=3,bass=3,treble=-2")
    assert [step.describe() for step in steps] == ["bass=3", "bass=3", "treble=-2"]


def test_whitespace_and_case_are_tolerated() -> None:
    steps = chain.parse_chain(" Reverse , BASS = 4 , ")
    assert [step.describe() for step in steps] == ["reverse", "bass=4"]


def test_optional_arguments_fall_back_to_defaults() -> None:
    assert chain.parse_chain("normalize")[0].values == [-16.0]
    assert chain.parse_chain("echo")[0].values == [500.0, 0.5]
    assert chain.parse_chain("echo=300")[0].values == [300.0, 0.5]


def test_trim_accepts_timecodes() -> None:
    assert chain.parse_chain("trim=0:10;1:00")[0].values == [10.0, 60.0]


def test_missing_required_argument_names_the_parameter() -> None:
    with pytest.raises(OperationError, match="needs factor"):
        chain.parse_chain("pitch")
    with pytest.raises(OperationError, match="needs to"):
        chain.parse_chain("pitchtrans=1")


@pytest.mark.parametrize("text", ["pitch=fast", "bass=lots", "echo=300;loud", "trim=nine;ten"])
def test_non_numeric_arguments_are_rejected(text: str) -> None:
    with pytest.raises(OperationError):
        chain.parse_chain(text)


def test_unknown_step_is_reported() -> None:
    with pytest.raises(OperationError, match="unknown step `nyoom`"):
        chain.parse_chain("reverse,nyoom")


def test_too_many_arguments_is_reported() -> None:
    with pytest.raises(OperationError, match="at most 1"):
        chain.parse_chain("pitch=1;2")


def test_empty_chain_is_rejected() -> None:
    with pytest.raises(OperationError):
        chain.parse_chain("  ,, ")


def test_chain_length_is_capped() -> None:
    with pytest.raises(OperationError, match=f"limit is {chain.MAX_STEPS}"):
        chain.parse_chain(",".join(["reverse"] * (chain.MAX_STEPS + 1)))


def test_every_alias_resolves_to_a_step() -> None:
    for name, step in chain.BY_NAME.items():
        assert chain.parse_chain(f"{name}={';'.join('1' for _ in step.params)}")


@pytest.mark.parametrize(
    ("text", "expected_format", "expected_rest"),
    [
        ("reverse,format=wav", ".wav", "reverse"),
        ("format=ogg,reverse", ".ogg", "reverse"),
        ("reverse", None, "reverse"),
        ("reverse,format=.flac,bass=2", ".flac", "reverse,bass=2"),
    ],
)
def test_split_format(text: str, expected_format: str | None, expected_rest: str) -> None:
    requested, rest = chain.split_format(text)
    assert requested == expected_format
    assert rest.replace(" ", "") == expected_rest


@pytest.mark.parametrize("text", ["format=aiff", "format="])
def test_split_format_rejects_unknown_formats(text: str) -> None:
    with pytest.raises(OperationError):
        chain.split_format(text)
