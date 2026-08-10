"""Workspace and attachment helpers."""

from __future__ import annotations

import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from shutil import rmtree

#: Containers we accept as input; video files are allowed and their audio track is used.
AUDIO_SUFFIXES = {
    ".mp3",
    ".wav",
    ".ogg",
    ".oga",
    ".opus",
    ".m4a",
    ".aac",
    ".flac",
    ".wma",
    ".aiff",
    ".webm",
    ".mp4",
    ".mov",
    ".mkv",
}

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(name: str, fallback: str = "input") -> str:
    cleaned = _UNSAFE.sub("_", Path(name).name).strip("._") or fallback
    return cleaned[:80]


def human_size(num_bytes: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(num_bytes) < 1024 or unit == "GB":
            return f"{num_bytes:.1f}{unit}"
        num_bytes /= 1024
    return f"{num_bytes:.1f}GB"


def output_name(source_name: str, operation: str, suffix: str) -> str:
    return f"{Path(safe_name(source_name)).stem}_{operation}{suffix}"


@contextmanager
def workspace(root: Path) -> Iterator[Path]:
    """Create a scratch directory that is always removed, even on failure."""
    root.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="job_", dir=root))
    try:
        yield directory
    finally:
        rmtree(directory, ignore_errors=True)
