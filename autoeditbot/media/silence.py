"""Silence detection and removal built on ffmpeg's silencedetect filter."""

from __future__ import annotations

import re
from pathlib import Path

from autoeditbot.media.ffmpeg import run_ffmpeg
from autoeditbot.media.operations import OperationError, encode_args

Segment = tuple[float, float]

_SILENCE_START = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_SILENCE_END = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")


def silencedetect_args(source: Path, noise_db: float, min_silence: float) -> list[str]:
    return [
        "-i",
        str(source),
        "-af",
        f"silencedetect=noise={noise_db}dB:d={min_silence}",
        "-f",
        "null",
        "-",
    ]


def parse_silences(log: str, duration: float) -> list[Segment]:
    """Pair up the silence_start/silence_end markers ffmpeg writes to stderr."""
    silences: list[Segment] = []
    pending: float | None = None
    for line in log.splitlines():
        start = _SILENCE_START.search(line)
        if start:
            pending = max(float(start.group(1)), 0.0)
        end = _SILENCE_END.search(line)
        if end and pending is not None:
            silences.append((pending, float(end.group(1))))
            pending = None
    if pending is not None:
        silences.append((pending, duration))
    return silences


def merge_segments(segments: list[Segment], gap: float = 0.0) -> list[Segment]:
    merged: list[Segment] = []
    for start, end in sorted(segments):
        if merged and start - merged[-1][1] <= gap:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def keep_segments(
    silences: list[Segment],
    duration: float,
    padding: float = 0.15,
    min_segment: float = 0.3,
) -> list[Segment]:
    """Invert detected silences into the audible parts worth keeping."""
    kept: list[Segment] = []
    cursor = 0.0
    for start, end in merge_segments(silences):
        segment_end = min(start + padding, duration)
        if segment_end - cursor >= min_segment:
            kept.append((cursor, segment_end))
        cursor = max(end - padding, cursor)
    if duration - cursor >= min_segment:
        kept.append((cursor, duration))
    return [(round(start, 3), round(end, 3)) for start, end in kept if end > start]


def cut_filter(segments: list[Segment]) -> str:
    """Build an atrim/concat graph that keeps only ``segments``."""
    if not segments:
        raise OperationError("everything was detected as silence, try a lower threshold")
    chains = [
        f"[0:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS[a{index}]"
        for index, (start, end) in enumerate(segments)
    ]
    labels = "".join(f"[a{index}]" for index in range(len(segments)))
    chains.append(f"{labels}concat=n={len(segments)}:v=0:a=1[out]")
    return ";".join(chains)


def cut_args(source: Path, destination: Path, segments: list[Segment]) -> list[str]:
    return [
        "-i",
        str(source),
        "-filter_complex",
        cut_filter(segments),
        "-map",
        "[out]",
        *encode_args(destination),
        str(destination),
    ]


async def detect_silences(
    source: Path, noise_db: float, min_silence: float, duration: float
) -> list[Segment]:
    log = await run_ffmpeg(silencedetect_args(source, noise_db, min_silence))
    return parse_silences(log, duration)


async def remove_silence(
    source: Path,
    destination: Path,
    noise_db: float,
    min_silence: float,
    duration: float,
    padding: float = 0.15,
) -> tuple[Path, list[Segment]]:
    silences = await detect_silences(source, noise_db, min_silence, duration)
    segments = keep_segments(silences, duration, padding)
    await run_ffmpeg(cut_args(source, destination, segments))
    return destination, segments
