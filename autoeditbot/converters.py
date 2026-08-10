"""Argument converters shared by the command cogs."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from discord.ext import commands

from autoeditbot.media import operations as ops


class AudioFormat(commands.Converter[str]):
    """Accepts ``mp3`` or ``.mp3`` and returns a suffix we know how to encode."""

    async def convert(self, ctx: commands.Context[Any], argument: str) -> str:
        suffix = "." + argument.strip().lower().lstrip(".")
        if suffix not in ops.CODECS:
            supported = ", ".join(sorted(name.lstrip(".") for name in ops.CODECS))
            raise commands.BadArgument(f"unknown format `{argument}`, use one of: {supported}")
        return suffix


def optional_format() -> Any:
    """Trailing ``[format]`` argument shared by most commands."""
    return commands.parameter(
        # discord.py inspects this at runtime; typing.Optional is what it recognises.
        converter=Optional[AudioFormat],  # noqa: UP045
        default=None,
        description="output format, defaults to the input format",
    )


def required_format() -> Any:
    return commands.parameter(converter=AudioFormat, description="output format")


def output_suffix(source_name: str, requested: str | None) -> str:
    """Keep the input container when we can encode it, otherwise fall back to mp3."""
    if requested is not None:
        return requested
    suffix = Path(source_name).suffix.lower()
    return suffix if suffix in ops.CODECS else ".mp3"
