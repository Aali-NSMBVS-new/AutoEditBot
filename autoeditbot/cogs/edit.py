"""Commands that transform a single audio attachment."""

from __future__ import annotations

from pathlib import Path

from discord.ext import commands

from autoeditbot import chain
from autoeditbot.converters import optional_format, output_suffix, required_format
from autoeditbot.media import operations as ops
from autoeditbot.media.ffmpeg import MediaInfo
from autoeditbot.pipeline import collect_attachments, run_media_job


def _first_name(ctx: commands.Context[commands.Bot]) -> str:
    attachments = collect_attachments(ctx.message)
    return attachments[0].filename if attachments else "audio.mp3"


EDIT_HELP = """Apply several edits in one go, in order.

Steps are separated by commas, arguments come after `=`, and steps taking more than one
argument separate them with `;`. Add `format=wav` anywhere to pick the output format.

Example: `aeb edit pitch=0.749,pitchtrans=1;1.498,reverse,normalize=-24,denoise=3.33,rev`

Steps: {steps}"""


class EditCog(commands.Cog, name="Editing"):
    """Trimming, speed, pitch, loudness and format conversion."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.command(help=EDIT_HELP.format(steps=", ".join(chain.step_names())))
    async def edit(self, ctx: commands.Context[commands.Bot], *, steps: str) -> None:
        requested_format, chain_text = chain.split_format(steps)
        parsed = chain.parse_chain(chain_text)

        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await chain.run_chain(parsed, paths[0], destination, destination.parent, info)
            return " → ".join(step.describe() for step in parsed)

        await run_media_job(ctx, "edit", output_suffix(_first_name(ctx), requested_format), worker)

    @commands.command(help="Cut a section out: trim 0:10 0:25 [format]")
    async def trim(
        self,
        ctx: commands.Context[commands.Bot],
        start: str,
        end: str,
        format: str | None = optional_format(),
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

        await run_media_job(ctx, "trim", output_suffix(_first_name(ctx), format), worker)

    @commands.command(
        aliases=["preservedpitch", "pp"],
        help="Change tempo, pitch untouched: speed 1.5 [format]",
    )
    async def speed(
        self,
        ctx: commands.Context[commands.Bot],
        factor: float,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.change_speed(paths[0], destination, factor)
            return f"{factor:g}x, pitch preserved"

        await run_media_job(ctx, "speed", output_suffix(_first_name(ctx), format), worker)

    @commands.command(help="Tape-style pitch shift, speed follows: pitch 1.25 [format]")
    async def pitch(
        self,
        ctx: commands.Context[commands.Bot],
        factor: float,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.shift_pitch_factor(paths[0], destination, factor, info.sample_rate)
            return f"{factor:g}x pitch"

        await run_media_job(ctx, "pitch", output_suffix(_first_name(ctx), format), worker)

    @commands.command(
        name="pitchtransition",
        aliases=["pitchtrans"],
        help="Slide the pitch across the track, length kept: pitchtransition 1.0 1.6 [format]",
    )
    async def pitch_transition(
        self,
        ctx: commands.Context[commands.Bot],
        start_factor: float,
        end_factor: float,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.pitch_transition(
                paths[0], destination, start_factor, end_factor, info.duration, info.sample_rate
            )
            return f"{start_factor:g}x → {end_factor:g}x"

        await run_media_job(ctx, "pitchtransition", output_suffix(_first_name(ctx), format), worker)

    @commands.command(
        name="pitchsemitones",
        aliases=["semitones"],
        help="Pitch shift in semitones, length kept: pitchsemitones -3 [format]",
    )
    async def pitch_semitones(
        self,
        ctx: commands.Context[commands.Bot],
        semitones: float,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.shift_pitch(paths[0], destination, semitones, info.sample_rate)
            return f"{semitones:+g} semitones"

        await run_media_job(ctx, "pitch", output_suffix(_first_name(ctx), format), worker)

    @commands.command(help="Gain in decibels: volume -6 [format]")
    async def volume(
        self,
        ctx: commands.Context[commands.Bot],
        gain_db: float,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.change_volume(paths[0], destination, gain_db)
            return f"{gain_db:+g} dB"

        await run_media_job(ctx, "volume", output_suffix(_first_name(ctx), format), worker)

    @commands.command(help="Loudness-normalise: normalize [-16] [format]")
    async def normalize(
        self,
        ctx: commands.Context[commands.Bot],
        target_lufs: float = -16.0,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.normalize(paths[0], destination, target_lufs, info.sample_rate)
            return f"{target_lufs:g} LUFS"

        await run_media_job(ctx, "normalized", output_suffix(_first_name(ctx), format), worker)

    @commands.command(help="Fade both ends: fade 1 2 [format]")
    async def fade(
        self,
        ctx: commands.Context[commands.Bot],
        fade_in: float,
        fade_out: float,
        format: str | None = optional_format(),
    ) -> None:
        await self._fade(ctx, fade_in, fade_out, format, "fade")

    @commands.command(help="Fade the start in: fadein 2 [format]")
    async def fadein(
        self,
        ctx: commands.Context[commands.Bot],
        seconds: float = 2.0,
        format: str | None = optional_format(),
    ) -> None:
        await self._fade(ctx, seconds, 0.0, format, "fadein")

    @commands.command(help="Fade the end out: fadeout 2 [format]")
    async def fadeout(
        self,
        ctx: commands.Context[commands.Bot],
        seconds: float = 2.0,
        format: str | None = optional_format(),
    ) -> None:
        await self._fade(ctx, 0.0, seconds, format, "fadeout")

    async def _fade(
        self,
        ctx: commands.Context[commands.Bot],
        fade_in: float,
        fade_out: float,
        format: str | None,
        operation: str,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.fade(paths[0], destination, fade_in, fade_out, info.duration)
            return f"in {fade_in:g}s / out {fade_out:g}s"

        await run_media_job(ctx, operation, output_suffix(_first_name(ctx), format), worker)

    @commands.command(help="Convert format or bitrate: convert wav [192k]")
    async def convert(
        self,
        ctx: commands.Context[commands.Bot],
        format: str = required_format(),
        bitrate: str | None = None,
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.convert(paths[0], destination, bitrate)
            return bitrate

        await run_media_job(ctx, "converted", format, worker)

    @commands.command(help="Reduce background noise: denoise [12] [format]")
    async def denoise(
        self,
        ctx: commands.Context[commands.Bot],
        strength: float = 12.0,
        format: str | None = optional_format(),
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.denoise(paths[0], destination, strength)
            return None

        await run_media_job(ctx, "denoised", output_suffix(_first_name(ctx), format), worker)

    @commands.command(aliases=["rev"], help="Play it backwards: reverse [format]")
    async def reverse(
        self, ctx: commands.Context[commands.Bot], format: str | None = optional_format()
    ) -> None:
        async def worker(paths: list[Path], destination: Path, info: MediaInfo) -> str | None:
            await ops.reverse(paths[0], destination)
            return None

        await run_media_job(ctx, "reversed", output_suffix(_first_name(ctx), format), worker)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(EditCog(bot))
