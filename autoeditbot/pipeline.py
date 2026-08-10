"""Shared plumbing for commands: collect attachments, run ffmpeg, upload the result."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

import discord
from discord.ext import commands

from autoeditbot.config import get_settings
from autoeditbot.media.ffmpeg import FFmpegError, MediaInfo, probe
from autoeditbot.media.operations import OperationError
from autoeditbot.utils.files import (
    AUDIO_SUFFIXES,
    human_size,
    output_name,
    safe_name,
    workspace,
)

log = logging.getLogger(__name__)

#: Receives the downloaded inputs, the destination path and the probe of the first input.
#: Returns an optional note to show next to the result.
Worker = Callable[[list[Path], Path, MediaInfo], Awaitable[str | None]]

_semaphore: asyncio.Semaphore | None = None


def job_semaphore() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(get_settings().max_concurrent_jobs)
    return _semaphore


def collect_attachments(message: discord.Message) -> list[discord.Attachment]:
    """Attachments on the command message, or on the message it replies to."""
    if message.attachments:
        return list(message.attachments)
    replied = message.reference.resolved if message.reference else None
    if isinstance(replied, discord.Message):
        return list(replied.attachments)
    return []


def unsupported_input(attachments: list[discord.Attachment]) -> str | None:
    for attachment in attachments:
        suffix = Path(attachment.filename).suffix.lower()
        if suffix not in AUDIO_SUFFIXES:
            return f"`{attachment.filename}` is not an audio file I can read."
    return None


async def download(attachment: discord.Attachment, directory: Path, index: int = 0) -> Path:
    path = directory / f"{index}_{safe_name(attachment.filename)}"
    await attachment.save(path)
    return path


async def run_media_job(
    ctx: commands.Context[commands.Bot],
    operation: str,
    out_suffix: str,
    worker: Worker,
    min_inputs: int = 1,
    max_inputs: int = 1,
) -> None:
    """Run one editing job end to end and reply with the result or a readable error."""
    settings = get_settings()
    inputs = collect_attachments(ctx.message)[:max_inputs]

    if len(inputs) < min_inputs:
        noun = "an audio file" if min_inputs == 1 else f"{min_inputs} audio files"
        await ctx.reply(f"Attach {noun} to your message (or reply to a message with one).")
        return

    problem = unsupported_input(inputs)
    if problem is not None:
        await ctx.reply(problem)
        return

    total = sum(item.size for item in inputs)
    if total > settings.max_input_bytes:
        await ctx.reply(f"Input is {human_size(total)}, the limit is {settings.max_input_mb}MB.")
        return

    async with ctx.typing():
        with workspace(settings.work_dir) as directory:
            try:
                paths = [
                    await download(item, directory, index) for index, item in enumerate(inputs)
                ]
                info = await probe(paths[0])
                if not info.has_audio:
                    await ctx.reply(f"`{inputs[0].filename}` has no audio track.")
                    return
                destination = directory / output_name(inputs[0].filename, operation, out_suffix)
                async with job_semaphore():
                    note = await worker(paths, destination, info)
            except OperationError as error:
                await ctx.reply(str(error))
                return
            except asyncio.TimeoutError:
                await ctx.reply(
                    f"`{operation}` timed out after {settings.job_timeout_seconds}s, "
                    "try a shorter clip."
                )
                return
            except FFmpegError as error:
                log.warning("ffmpeg failed for %s: %s", operation, error.stderr)
                await ctx.reply(f"ffmpeg failed:\n```\n{error}\n```"[:1900])
                return

            size = destination.stat().st_size
            if size > settings.max_output_bytes:
                await ctx.reply(
                    f"Result is {human_size(size)} which is over this server's "
                    f"{settings.max_output_mb}MB upload limit. Try a shorter clip or a "
                    "smaller bitrate with `convert`."
                )
                return

            summary = f"`{operation}` done ({human_size(size)})"
            if note:
                summary = f"{summary} — {note}"
            await ctx.reply(content=summary, file=discord.File(destination))
