"""Thin async wrappers around the ffmpeg/ffprobe binaries."""

from __future__ import annotations

import asyncio
import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from autoeditbot.config import get_settings


class FFmpegError(RuntimeError):
    """Raised when ffmpeg or ffprobe exits with a non-zero status."""

    def __init__(self, command: str, returncode: int, stderr: str) -> None:
        self.command = command
        self.returncode = returncode
        self.stderr = stderr
        super().__init__(f"{command} exited with {returncode}: {tail(stderr)}")


def tail(text: str, lines: int = 8) -> str:
    """Return the last few non-empty lines of ffmpeg output, which hold the actual error."""
    kept = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(kept[-lines:])


@dataclass(frozen=True)
class MediaInfo:
    duration: float
    sample_rate: int | None
    channels: int | None
    codec: str | None
    has_audio: bool
    size_bytes: int


def binaries_available() -> bool:
    settings = get_settings()
    return bool(shutil.which(settings.ffmpeg_path) and shutil.which(settings.ffprobe_path))


async def _run(program: str, args: list[str], timeout: float | None = None) -> str:
    process = await asyncio.create_subprocess_exec(
        program,
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise
    if process.returncode != 0:
        raise FFmpegError(program, process.returncode or -1, stderr.decode(errors="replace"))
    return (
        stdout.decode(errors="replace")
        if program.endswith("probe")
        else stderr.decode(errors="replace")
    )


async def run_ffmpeg(args: list[str], timeout: float | None = None) -> str:
    """Run ffmpeg with the given arguments and return its stderr log."""
    settings = get_settings()
    timeout = timeout if timeout is not None else settings.job_timeout_seconds
    return await _run(settings.ffmpeg_path, ["-hide_banner", "-nostdin", "-y", *args], timeout)


async def run_ffprobe(args: list[str], timeout: float | None = None) -> str:
    settings = get_settings()
    timeout = timeout if timeout is not None else settings.job_timeout_seconds
    return await _run(settings.ffprobe_path, ["-hide_banner", *args], timeout)


def parse_probe_output(payload: str, size_bytes: int) -> MediaInfo:
    data = json.loads(payload)
    streams = data.get("streams", [])
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration_raw = data.get("format", {}).get("duration")
    if duration_raw is None and audio is not None:
        duration_raw = audio.get("duration")
    try:
        duration = float(duration_raw)
    except (TypeError, ValueError):
        duration = 0.0
    sample_rate_raw = audio.get("sample_rate") if audio else None
    return MediaInfo(
        duration=duration,
        sample_rate=int(sample_rate_raw) if sample_rate_raw else None,
        channels=audio.get("channels") if audio else None,
        codec=audio.get("codec_name") if audio else None,
        has_audio=audio is not None,
        size_bytes=size_bytes,
    )


async def probe(path: Path) -> MediaInfo:
    payload = await run_ffprobe(
        ["-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
    )
    return parse_probe_output(payload, path.stat().st_size)
