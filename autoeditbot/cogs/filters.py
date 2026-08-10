"""Colouring filters: EQ, echo and deliberate destruction."""

from __future__ import annotations

from pathlib import Path

from discord.ext import commands

from autoeditbot.converters import optional_format, output_suffix
from autoeditbot.media import operations as ops
from autoeditbot.media.ffmpeg import MediaInfo
from autoeditbot.pipeline import collect_attachments, run_media_job


def _first_name(ctx: commands.Context[commands.Bot]) -> str:
    attachments = collect_attachments(ctx.message)
    return attachments[0].filename if attachments else "audio.mp3"


class FilterCog(commands.Cog, name="Filters"):
    """Treble, bass, echo and earrape."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.command(help="Boost or cut the highs: treble 8 [format]")
    async def treble(
        self,
        ctx: commands.Context[commands.Bot],
        gain_db: float = 8.0,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.treble(paths[0], destination, gain_db)
            return f"{gain_db:+g} dB treble"

        await run_media_job(ctx, "treble", output_suffix(_first_name(ctx), format), worker)

    @commands.command(help="Boost or cut the lows: bass 8 [format]")
    async def bass(
        self,
        ctx: commands.Context[commands.Bot],
        gain_db: float = 8.0,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.bass(paths[0], destination, gain_db)
            return f"{gain_db:+g} dB bass"

        await run_media_job(ctx, "bass", output_suffix(_first_name(ctx), format), worker)

    @commands.command(help="Add an echo: echo [delay_ms] [decay] [format]")
    async def echo(
        self,
        ctx: commands.Context[commands.Bot],
        delay_ms: float = 500.0,
        decay: float = 0.5,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.echo(paths[0], destination, delay_ms, decay)
            return f"{delay_ms:g}ms delay, {decay:g} decay"

        await run_media_job(ctx, "echo", output_suffix(_first_name(ctx), format), worker)

    @commands.command(help="Ruin it on purpose: earrape [gain_db] [format]")
    async def earrape(
        self,
        ctx: commands.Context[commands.Bot],
        gain_db: float = 30.0,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.earrape(paths[0], destination, gain_db)
            return f"{gain_db:g} dB, bit-crushed"

        await run_media_job(ctx, "earrape", output_suffix(_first_name(ctx), format), worker)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(FilterCog(bot))
