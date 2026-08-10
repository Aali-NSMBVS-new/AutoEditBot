"""Slash commands that combine tracks or analyse them."""

from __future__ import annotations

from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from autoeditbot.config import get_settings
from autoeditbot.media import operations as ops
from autoeditbot.media import silence
from autoeditbot.media.ffmpeg import MediaInfo, probe
from autoeditbot.pipeline import download, run_media_job
from autoeditbot.utils.files import human_size, workspace


class ToolsCog(commands.Cog):
    """Joining, silence trimming, waveforms and file inspection."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(description="Join up to five tracks into one file")
    @app_commands.describe(
        first="First track",
        second="Second track",
        crossfade="Seconds of crossfade between tracks (0 for a hard cut)",
    )
    @app_commands.choices(
        format=[app_commands.Choice(name=s.lstrip("."), value=s) for s in ops.CODECS]
    )
    async def concat(
        self,
        interaction: discord.Interaction,
        first: discord.Attachment,
        second: discord.Attachment,
        third: discord.Attachment | None = None,
        fourth: discord.Attachment | None = None,
        fifth: discord.Attachment | None = None,
        crossfade: float = 0.0,
        format: app_commands.Choice[str] | None = None,
    ) -> None:
        extras = [item for item in (second, third, fourth, fifth) if item is not None]

        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            durations = [(await probe(path)).duration for path in paths]
            await ops.concat(paths, destination, crossfade, min(durations))
            return f"{len(paths)} tracks"

        suffix = format.value if format else ".mp3"
        await run_media_job(interaction, first, "joined", suffix, worker, extra_inputs=extras)

    @app_commands.command(description="Automatically cut out silent gaps")
    @app_commands.describe(
        audio="Audio file",
        threshold_db="Anything quieter than this counts as silence (default -35)",
        min_silence="How long a gap must be before it is cut, in seconds",
        padding="Seconds of breathing room kept around each cut",
    )
    @app_commands.rename(threshold_db="threshold")
    async def desilence(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        threshold_db: float = -35.0,
        min_silence: float = 0.6,
        padding: float = 0.15,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            _, segments = await silence.remove_silence(
                paths[0], destination, threshold_db, min_silence, info.duration, padding
            )
            kept = sum(end - start for start, end in segments)
            removed = max(info.duration - kept, 0.0)
            return f"removed {removed:.1f}s of silence across {len(segments)} segments"

        suffix = Path(audio.filename).suffix.lower()
        await run_media_job(
            interaction,
            audio,
            "desilenced",
            suffix if suffix in ops.CODECS else ".mp3",
            worker,
        )

    @app_commands.command(description="Render a waveform image of a track")
    @app_commands.describe(audio="Audio file", width="Image width", height="Image height")
    async def waveform(
        self,
        interaction: discord.Interaction,
        audio: discord.Attachment,
        width: int = 1280,
        height: int = 320,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.waveform(paths[0], destination, width, height)
            return None

        await run_media_job(interaction, audio, "waveform", ".png", worker)

    @app_commands.command(description="Show duration, codec and other details of a track")
    @app_commands.describe(audio="Audio file")
    async def info(self, interaction: discord.Interaction, audio: discord.Attachment) -> None:
        await interaction.response.defer(thinking=True)
        with workspace(get_settings().work_dir) as directory:
            path = await download(audio, directory)
            media = await probe(path)

        embed = discord.Embed(title=audio.filename, colour=discord.Colour.blurple())
        embed.add_field(name="Duration", value=ops.format_timecode(media.duration))
        embed.add_field(name="Size", value=human_size(media.size_bytes))
        embed.add_field(name="Codec", value=media.codec or "unknown")
        embed.add_field(name="Sample rate", value=f"{media.sample_rate or '?'} Hz")
        embed.add_field(name="Channels", value=str(media.channels or "?"))
        await interaction.followup.send(embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ToolsCog(bot))
