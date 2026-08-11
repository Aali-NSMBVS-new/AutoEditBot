"""Parsing and running ``aeb edit`` chains.

A chain is a comma-separated list of steps applied in order, where a step is a name with
optional arguments: ``pitch=0.75,pitchtrans=1;1.5,reverse,normalize=-24``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from autoeditbot.media import operations as ops
from autoeditbot.media import silence
from autoeditbot.media.ffmpeg import MediaInfo, probe
from autoeditbot.media.operations import OperationError

MAX_STEPS = 12

#: Applies one step: source, destination and a fresh probe of the source.
Apply = Callable[[Path, Path, MediaInfo, list[float]], Awaitable[None]]


@dataclass(frozen=True)
class Param:
    name: str
    default: float | None = None

    @property
    def required(self) -> bool:
        return self.default is None


@dataclass(frozen=True)
class Step:
    name: str
    apply: Apply
    params: tuple[Param, ...] = ()
    aliases: tuple[str, ...] = ()

    def usage(self) -> str:
        if not self.params:
            return self.name
        arguments = ";".join(
            param.name if param.required else f"[{param.name}]" for param in self.params
        )
        return f"{self.name}={arguments}"


@dataclass(frozen=True)
class ParsedStep:
    step: Step
    values: list[float] = field(default_factory=list)

    def describe(self) -> str:
        if not self.values:
            return self.step.name
        return f"{self.step.name}={';'.join(f'{value:g}' for value in self.values)}"


async def _pitch(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.shift_pitch_factor(source, destination, values[0], info.sample_rate)


async def _pitch_transition(
    source: Path, destination: Path, info: MediaInfo, values: list[float]
) -> None:
    await ops.pitch_transition(
        source, destination, values[0], values[1], info.duration, info.sample_rate
    )


async def _semitones(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.shift_pitch(source, destination, values[0], info.sample_rate)


async def _speed(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.change_speed(source, destination, values[0])


async def _volume(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.change_volume(source, destination, values[0])


async def _normalize(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.normalize(source, destination, values[0], info.sample_rate)


async def _fade(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.fade(source, destination, values[0], values[1], info.duration)


async def _fade_in(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.fade(source, destination, values[0], 0.0, info.duration)


async def _fade_out(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.fade(source, destination, 0.0, values[0], info.duration)


async def _trim(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.trim(source, destination, values[0], values[1])


async def _reverse(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.reverse(source, destination)


async def _denoise(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.denoise(source, destination, values[0])


async def _treble(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.treble(source, destination, values[0])


async def _bass(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.bass(source, destination, values[0])


async def _echo(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.echo(source, destination, values[0], values[1])


async def _earrape(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await ops.earrape(source, destination, values[0])


async def _desilence(source: Path, destination: Path, info: MediaInfo, values: list[float]) -> None:
    await silence.remove_silence(
        source, destination, values[0], values[1], info.duration, values[2]
    )


STEPS: tuple[Step, ...] = (
    Step("pitch", _pitch, (Param("factor"),)),
    Step(
        "pitchtransition",
        _pitch_transition,
        (Param("from"), Param("to")),
        aliases=("pitchtrans",),
    ),
    Step("pitchsemitones", _semitones, (Param("semitones"),), aliases=("semitones",)),
    Step("speed", _speed, (Param("factor"),), aliases=("preservedpitch", "pp")),
    Step("volume", _volume, (Param("gain_db"),)),
    Step("normalize", _normalize, (Param("lufs", -16.0),)),
    Step("fade", _fade, (Param("in"), Param("out"))),
    Step("fadein", _fade_in, (Param("seconds", 2.0),)),
    Step("fadeout", _fade_out, (Param("seconds", 2.0),)),
    Step("trim", _trim, (Param("start"), Param("end"))),
    Step("reverse", _reverse, aliases=("rev",)),
    Step("denoise", _denoise, (Param("strength", 12.0),)),
    Step("treble", _treble, (Param("gain_db", 8.0),)),
    Step("bass", _bass, (Param("gain_db", 8.0),)),
    Step("echo", _echo, (Param("delay_ms", 500.0), Param("decay", 0.5))),
    Step("earrape", _earrape, (Param("gain_db", 30.0),)),
    Step(
        "removesilence",
        _desilence,
        (Param("threshold_db", -35.0), Param("min_silence", 0.6), Param("padding", 0.15)),
        aliases=("desilence",),
    ),
)

BY_NAME: dict[str, Step] = {}
for _step in STEPS:
    for _name in (_step.name, *_step.aliases):
        BY_NAME[_name] = _step


def step_names() -> list[str]:
    return [step.usage() for step in STEPS]


def split_format(text: str) -> tuple[str | None, str]:
    """Pull an optional ``format=wav`` out of the chain, wherever it appears."""
    requested: str | None = None
    kept: list[str] = []
    for piece in text.split(","):
        name, separator, argument = piece.strip().partition("=")
        if name.strip().lower() != "format":
            kept.append(piece)
            continue
        suffix = "." + argument.strip().lower().lstrip(".")
        if not separator or suffix not in ops.CODECS:
            supported = ", ".join(sorted(item.lstrip(".") for item in ops.CODECS))
            raise OperationError(f"`{piece.strip()}` is not a format I know, use: {supported}")
        requested = suffix
    return requested, ",".join(kept)


def _parse_value(step: Step, param: Param, raw: str) -> float:
    if step.name == "trim":
        return ops.parse_timecode(raw)
    try:
        return float(raw)
    except ValueError:
        raise OperationError(f"`{raw}` is not a number for `{step.name}`'s {param.name}") from None


def parse_step(text: str) -> ParsedStep:
    name, separator, argument = text.partition("=")
    name = name.strip().lower()
    step = BY_NAME.get(name)
    if step is None:
        raise OperationError(f"unknown step `{name}`, run `aeb help edit` for the list")

    raw_values = [item.strip() for item in argument.split(";")] if separator and argument else []
    raw_values = [item for item in raw_values if item]
    if len(raw_values) > len(step.params):
        raise OperationError(f"`{name}` takes at most {len(step.params)} args: `{step.usage()}`")

    values: list[float] = []
    for index, param in enumerate(step.params):
        if index < len(raw_values):
            values.append(_parse_value(step, param, raw_values[index]))
        elif param.default is not None:
            values.append(param.default)
        else:
            raise OperationError(f"`{name}` needs {param.name}: `{step.usage()}`")
    return ParsedStep(step, values)


def parse_chain(text: str) -> list[ParsedStep]:
    """Turn ``pitch=0.75,reverse`` into the steps to run, in order."""
    pieces = [piece.strip() for piece in text.split(",")]
    pieces = [piece for piece in pieces if piece]
    if not pieces:
        raise OperationError("give me at least one step, for example `aeb edit reverse,bass=6`")
    if len(pieces) > MAX_STEPS:
        raise OperationError(f"that is {len(pieces)} steps, the limit is {MAX_STEPS}")
    return [parse_step(piece) for piece in pieces]


async def run_chain(
    steps: list[ParsedStep],
    source: Path,
    destination: Path,
    directory: Path,
    info: MediaInfo,
) -> None:
    """Apply every step in order, keeping lossless wav between them."""
    current = source
    for index, parsed in enumerate(steps):
        last = index == len(steps) - 1
        target = destination if last else directory / f"chain{index}.wav"
        current_info = await probe(current) if index else info
        try:
            await parsed.step.apply(current, target, current_info, parsed.values)
        except OperationError as error:
            raise OperationError(f"step {index + 1} (`{parsed.describe()}`): {error}") from None
        current = target
