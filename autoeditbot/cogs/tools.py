"""Commands that combine tracks or analyse them."""

from __future__ import annotations

from pathlib import Path

import discord
from discord.ext import commands

from autoeditbot.config import get_settings
from autoeditbot.converters import optional_format, output_suffix
from autoeditbot.media import operations as ops
from autoeditbot.media import silence
from autoeditbot.media.ffmpeg import MediaInfo, probe
from autoeditbot.pipeline import collect_attachments, download, run_media_job
from autoeditbot.utils.files import human_size, workspace

MAX_CONCAT_INPUTS = 5


def _first_name(ctx: commands.Context[commands.Bot]) -> str:
    attachments = collect_attachments(ctx.message)
    return attachments[0].filename if attachments else "audio.mp3"


class ToolsCog(commands.Cog, name="Tools"):
    """Joining, silence trimming, waveforms and file inspection."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.command(
        aliases=["join"],
        help="Join every attached track, in order: concat [crossfade] [format]",
    )
    async def concat(
        self,
        ctx: commands.Context[commands.Bot],
        crossfade: float = 0.0,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            durations = [(await probe(path)).duration for path in paths]
            await ops.concat(paths, destination, crossfade, min(durations))
            return f"{len(paths)} tracks"

        await run_media_job(
            ctx,
            "joined",
            format or ".mp3",
            worker,
            min_inputs=2,
            max_inputs=MAX_CONCAT_INPUTS,
        )

    @commands.command(
        aliases=["desilence"],
        help="Cut silent gaps: removesilence [threshold_db] [min_silence] [padding]",
    )
    async def removesilence(
        self,
        ctx: commands.Context[commands.Bot],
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

        await run_media_job(ctx, "desilenced", output_suffix(_first_name(ctx), None), worker)

    @commands.command(help="Render a waveform image: waveform [width] [height]")
    async def waveform(
        self, ctx: commands.Context[commands.Bot], width: int = 1280, height: int = 320
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.waveform(paths[0], destination, width, height)
            return None

        await run_media_job(ctx, "waveform", ".png", worker)

    @commands.command(help="Show duration, codec, sample rate and channels")
    async def info(self, ctx: commands.Context[commands.Bot]) -> None:
        attachments = collect_attachments(ctx.message)
        if not attachments:
            await ctx.reply(
                "Attach an audio file to your message (or reply to a message with one)."
            )
            return

        async with ctx.typing():
            with workspace(get_settings().work_dir) as directory:
                path = await download(attachments[0], directory)
                media = await probe(path)

        embed = discord.Embed(title=attachments[0].filename, colour=discord.Colour.blurple())
        embed.add_field(name="Duration", value=ops.format_timecode(media.duration))
        embed.add_field(name="Size", value=human_size(media.size_bytes))
        embed.add_field(name="Codec", value=media.codec or "unknown")
        embed.add_field(name="Sample rate", value=f"{media.sample_rate or '?'} Hz")
        embed.add_field(name="Channels", value=str(media.channels or "?"))
        await ctx.reply(embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ToolsCog(bot))
