"""The bot exposes every command as a prefix command, under both prefixes."""

from __future__ import annotations

from typing import Any

import pytest

from autoeditbot.bot import PREFIXES, AutoEditBot
from autoeditbot.config import Settings
from autoeditbot.converters import output_suffix

EXPECTED = {
    "edit",
    "trim",
    "speed",
    "pitch",
    "pitchtransition",
    "pitchsemitones",
    "volume",
    "normalize",
    "fade",
    "fadein",
    "fadeout",
    "convert",
    "denoise",
    "reverse",
    "treble",
    "bass",
    "echo",
    "earrape",
    "concat",
    "removesilence",
    "waveform",
    "info",
}

ALIASES = {
    "rev": "reverse",
    "pp": "speed",
    "preservedpitch": "speed",
    "pitchtrans": "pitchtransition",
    "semitones": "pitchsemitones",
    "join": "concat",
    "desilence": "removesilence",
}


@pytest.fixture
async def bot() -> Any:
    instance = AutoEditBot(Settings(discord_token="x"))
    await instance._async_setup_hook()  # type: ignore[attr-defined]
    await instance.setup_hook()
    try:
        yield instance
    finally:
        await instance.close()


async def test_every_command_is_registered(bot: AutoEditBot) -> None:
    assert {command.name for command in bot.commands} >= EXPECTED


async def test_aliases_point_at_the_right_commands(bot: AutoEditBot) -> None:
    for alias, target in ALIASES.items():
        command = bot.get_command(alias)
        assert command is not None, f"{alias} is not registered"
        assert command.name == target


async def test_no_slash_commands_are_registered(bot: AutoEditBot) -> None:
    assert bot.tree.get_commands() == []


async def test_edit_takes_the_whole_chain_as_one_argument(bot: AutoEditBot) -> None:
    """Without a keyword-only parameter the chain would be split on spaces."""
    command = bot.get_command("edit")
    assert command is not None
    assert list(command.clean_params) == ["steps"]
    assert command.clean_params["steps"].kind.name == "KEYWORD_ONLY"


def test_both_prefixes_are_offered() -> None:
    assert PREFIXES == ("autoeditbot ", "aeb ")


@pytest.mark.parametrize(
    ("filename", "requested", "expected"),
    [
        ("song.wav", None, ".wav"),
        ("song.wav", ".mp3", ".mp3"),
        ("clip.mp4", None, ".mp3"),
        ("no_extension", None, ".mp3"),
    ],
)
def test_output_suffix_keeps_the_input_format_when_it_can(
    filename: str, requested: str | None, expected: str
) -> None:
    assert output_suffix(filename, requested) == expected
