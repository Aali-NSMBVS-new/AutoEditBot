"""Slash commands that transform a single audio attachment."""

from __future__ import annotations

from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from autoeditbot.media import operations as ops
from autoeditbot.media.ffmpeg import MediaInfo
from autoeditbot.pipeline import run_media_job

FORMAT_CHOICES = [
    app_commands.Choice(name=suffix.lstrip("."), value=suffix) for suffix in ops.CODECS
]


def _suffix(source: Path, requested: app_commands.Choice[str] | None) -> str:
    """Keep the input container when it is one we can encode, otherwise fall back to mp3."""
    if requested is not None:
        return requested.value
    suffix = source.suffix.lower()
    return suffix if suffix in ops.CODECS else ".mp3"


class EditCog(commands.Cog):
    """Single-track edits: trim, speed, pitch, volume, fades and conversion."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(description="Cut a section out of an audio file")
    @app_commands.describe(
        audio="Audio file to trim",
        start="Start timestamp (ss, mm:ss or hh:mm:ss)",
        end="End timestamp (ss, mm:ss or hh:mm:ss)",
        format="Output format (defaults to the input format)",
    )
    @app_commands.choices(format=FORMAT_CHOICES)
    async def trim(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        start: str,
        end: str,
        format: app_commands.Choice[str] | None = None,
    ) -> None:
        begin = ops.parse_timecode(start)
        finish = ops.parse_timecode(end)

        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            if info.duration and begin >= info.duration:
                raise ops.OperationError(
                    f"start is past the end of the track ({ops.format_timecode(info.duration)})"
                )
            await ops.trim(paths[0], destination, begin, finish)
            return f"{ops.format_timecode(finish - begin)} long"

        await run_media_job(
            interaction, audio, "trim", _suffix(Path(audio.filename), format), worker
        )

    @app_commands.command(description="Speed up or slow down audio without changing its pitch")
    @app_commands.describe(audio="Audio file", factor="1.0 is unchanged, 2.0 is twice as fast")
    @app_commands.choices(format=FORMAT_CHOICES)
    async def speed(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        factor: float,
        format: app_commands.Choice[str] | None = None,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.change_speed(paths[0], destination, factor)
            return f"{factor}x"

        await run_media_job(
            interaction, audio, "speed", _suffix(Path(audio.filename), format), worker
        )

    @app_commands.command(description="Shift pitch up or down while keeping the same length")
    @app_commands.describe(audio="Audio file", semitones="Semitones to shift, e.g. 2 or -3")
    @app_commands.choices(format=FORMAT_CHOICES)
    async def pitch(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        semitones: float,
        format: app_commands.Choice[str] | None = None,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.shift_pitch(paths[0], destination, semitones)
            return f"{semitones:+g} semitones"

        await run_media_job(
            interaction, audio, "pitch", _suffix(Path(audio.filename), format), worker
        )

    @app_commands.command(description="Make audio louder or quieter by a number of decibels")
    @app_commands.describe(audio="Audio file", gain_db="Gain in dB, e.g. 6 or -6")
    @app_commands.choices(format=FORMAT_CHOICES)
    async def volume(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        gain_db: float,
        format: app_commands.Choice[str] | None = None,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.change_volume(paths[0], destination, gain_db)
            return f"{gain_db:+g} dB"

        await run_media_job(
            interaction, audio, "volume", _suffix(Path(audio.filename), format), worker
        )

    @app_commands.command(description="Normalise loudness to a target LUFS")
    @app_commands.describe(
        audio="Audio file", target_lufs="Target integrated loudness, -16 suits most platforms"
    )
    @app_commands.choices(format=FORMAT_CHOICES)
    async def normalize(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        target_lufs: float = -16.0,
        format: app_commands.Choice[str] | None = None,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.normalize(paths[0], destination, target_lufs, info.sample_rate)
            return f"{target_lufs:g} LUFS"

        await run_media_job(
            interaction, audio, "normalized", _suffix(Path(audio.filename), format), worker
        )

    @app_commands.command(description="Fade audio in and/or out")
    @app_commands.describe(
        audio="Audio file", fade_in="Seconds to fade in", fade_out="Seconds to fade out"
    )
    @app_commands.choices(format=FORMAT_CHOICES)
    async def fade(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        fade_in: float = 0.0,
        fade_out: float = 0.0,
        format: app_commands.Choice[str] | None = None,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.fade(paths[0], destination, fade_in, fade_out, info.duration)
            return f"in {fade_in:g}s / out {fade_out:g}s"

        await run_media_job(
            interaction, audio, "fade", _suffix(Path(audio.filename), format), worker
        )

    @app_commands.command(description="Convert audio to another format or bitrate")
    @app_commands.describe(audio="Audio file", format="Output format", bitrate="e.g. 128k or 320k")
    @app_commands.choices(format=FORMAT_CHOICES)
    async def convert(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        format: app_commands.Choice[str],
        bitrate: str | None = None,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.convert(paths[0], destination, bitrate)
            return bitrate

        await run_media_job(interaction, audio, "converted", format.value, worker)

    @app_commands.command(description="Reduce background noise")
    @app_commands.describe(audio="Audio file", strength="Noise reduction in dB, 1-97")
    @app_commands.choices(format=FORMAT_CHOICES)
    async def denoise(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        strength: float = 12.0,
        format: app_commands.Choice[str] | None = None,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.denoise(paths[0], destination, strength)
            return None

        await run_media_job(
            interaction, audio, "denoised", _suffix(Path(audio.filename), format), worker
        )

    @app_commands.command(description="Play audio backwards")
    @app_commands.describe(audio="Audio file")
    @app_commands.choices(format=FORMAT_CHOICES)
    async def reverse(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        format: app_commands.Choice[str] | None = None,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.reverse(paths[0], destination)
            return None

        await run_media_job(
            interaction, audio, "reversed", _suffix(Path(audio.filename), format), worker
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(EditCog(bot))
