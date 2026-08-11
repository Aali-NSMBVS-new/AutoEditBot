"""Audio editing operations expressed as ffmpeg argument lists.

Every operation is split in two: a pure ``*_args`` builder that is easy to unit test, and a
small coroutine that feeds those arguments to ffmpeg.
"""

from __future__ import annotations

import re
from pathlib import Path

from autoeditbot.media.ffmpeg import run_ffmpeg

_TIMECODE = re.compile(r"^(?:(?:(\d+):)?(\d{1,2}):)?(\d{1,2}(?:\.\d+)?)$")

DEFAULT_SAMPLE_RATE = 44100

#: Encoder and default bitrate used for each supported output container.
CODECS: dict[str, tuple[str, str | None]] = {
    ".mp3": ("libmp3lame", "192k"),
    ".m4a": ("aac", "192k"),
    ".ogg": ("libvorbis", "192k"),
    ".opus": ("libopus", "128k"),
    ".wav": ("pcm_s16le", None),
    ".flac": ("flac", None),
}


class OperationError(ValueError):
    """Raised when the requested edit is not valid."""


def parse_timecode(value: str) -> float:
    """Parse ``ss``, ``mm:ss`` or ``hh:mm:ss`` (with optional decimals) into seconds."""
    match = _TIMECODE.match(value.strip())
    if match is None:
        raise OperationError(f"`{value}` is not a valid timestamp, use ss, mm:ss or hh:mm:ss")
    hours, minutes, seconds = match.groups()
    return int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(seconds)


def format_timecode(seconds: float) -> str:
    seconds = max(seconds, 0.0)
    hours, remainder = divmod(int(seconds), 3600)
    minutes, whole_seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}.{int(seconds % 1 * 1000):03d}"


def encode_args(destination: Path, bitrate: str | None = None) -> list[str]:
    """Codec flags for the destination's container."""
    entry = CODECS.get(destination.suffix.lower())
    if entry is None:
        supported = ", ".join(sorted(CODECS))
        raise OperationError(f"unsupported audio format `{destination.suffix}`, use {supported}")
    codec, default_bitrate = entry
    args = ["-c:a", codec]
    chosen = bitrate or default_bitrate
    if chosen is not None:
        args += ["-b:a", chosen]
    return args


def atempo_chain(factor: float) -> list[str]:
    """ffmpeg's atempo filter only accepts 0.5-2.0, so chain several of them."""
    if not 0.25 <= factor <= 4:
        raise OperationError("speed factor must be between 0.25 and 4")
    filters: list[str] = []
    remaining = factor
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    filters.append(f"atempo={remaining:.6f}".rstrip("0").rstrip("."))
    return filters


def _filter_args(source: Path, destination: Path, audio_filter: str) -> list[str]:
    return [
        "-i",
        str(source),
        "-vn",
        "-af",
        audio_filter,
        *encode_args(destination),
        str(destination),
    ]


def trim_args(source: Path, destination: Path, start: float, end: float) -> list[str]:
    if end <= start:
        raise OperationError("end must be greater than start")
    return [
        "-ss",
        format_timecode(start),
        "-to",
        format_timecode(end),
        "-i",
        str(source),
        "-vn",
        *encode_args(destination),
        str(destination),
    ]


def speed_args(source: Path, destination: Path, factor: float) -> list[str]:
    """Change tempo while keeping the original pitch."""
    return _filter_args(source, destination, ",".join(atempo_chain(factor)))


def rate_of(sample_rate: int | None) -> int:
    """Resampling filters need the input's own rate, or they shift by the wrong ratio."""
    return sample_rate or DEFAULT_SAMPLE_RATE


def pitch_args(
    source: Path, destination: Path, semitones: float, sample_rate: int = DEFAULT_SAMPLE_RATE
) -> list[str]:
    """Shift pitch without changing duration: resample, then undo the tempo change."""
    if not -24 <= semitones <= 24:
        raise OperationError("pitch shift must be between -24 and 24 semitones")
    ratio = 2 ** (semitones / 12)
    filters = [
        f"asetrate={int(sample_rate * ratio)}",
        f"aresample={sample_rate}",
        *atempo_chain(1 / ratio),
    ]
    return _filter_args(source, destination, ",".join(filters))


def pitch_factor_args(
    source: Path, destination: Path, factor: float, sample_rate: int = DEFAULT_SAMPLE_RATE
) -> list[str]:
    """Tape-style pitch shift: resampling moves pitch and tempo together."""
    if not 0.25 <= factor <= 4:
        raise OperationError("pitch factor must be between 0.25 and 4")
    filters = [f"asetrate={int(sample_rate * factor)}", f"aresample={sample_rate}"]
    return _filter_args(source, destination, ",".join(filters))


def pitch_transition_args(
    source: Path,
    destination: Path,
    start_factor: float,
    end_factor: float,
    duration: float,
    steps: int = 16,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
) -> list[str]:
    """Slide the pitch from one factor to another without changing the tempo.

    ffmpeg cannot ramp ``asetrate`` continuously, so the track is cut into ``steps`` slices,
    each resampled at its own interpolated factor, then concatenated back together. Each slice
    also gets an ``atempo`` undoing the speed change its resample caused, so the sweep is
    audible but the track keeps its original length.
    """
    for factor in (start_factor, end_factor):
        if not 0.25 <= factor <= 4:
            raise OperationError("pitch factors must be between 0.25 and 4")
    if duration <= 0:
        raise OperationError("cannot pitch-slide a zero-length track")
    if not 2 <= steps <= 64:
        raise OperationError("steps must be between 2 and 64")

    slice_length = duration / steps
    chains: list[str] = []
    for index in range(steps):
        progress = index / (steps - 1)
        factor = start_factor + (end_factor - start_factor) * progress
        start = index * slice_length
        tempo = ",".join(atempo_chain(1 / factor))
        chains.append(
            f"[0:a]atrim=start={start:.4f}:end={start + slice_length:.4f},asetpts=PTS-STARTPTS,"
            f"asetrate={int(sample_rate * factor)},aresample={sample_rate},{tempo},"
            # atempo loses a few ms per slice; pad and cut so every slice is exactly its share.
            f"apad,atrim=end={slice_length:.4f},asetpts=PTS-STARTPTS[p{index}]"
        )
    labels = "".join(f"[p{index}]" for index in range(steps))
    chains.append(f"{labels}concat=n={steps}:v=0:a=1[out]")
    return [
        "-i",
        str(source),
        "-filter_complex",
        ";".join(chains),
        "-map",
        "[out]",
        *encode_args(destination),
        str(destination),
    ]


def treble_args(source: Path, destination: Path, gain_db: float) -> list[str]:
    if not -30 <= gain_db <= 30:
        raise OperationError("treble gain must be between -30 and 30 dB")
    return _filter_args(source, destination, f"treble=g={gain_db}")


def bass_args(source: Path, destination: Path, gain_db: float) -> list[str]:
    if not -30 <= gain_db <= 30:
        raise OperationError("bass gain must be between -30 and 30 dB")
    return _filter_args(source, destination, f"bass=g={gain_db}")


def echo_args(
    source: Path, destination: Path, delay_ms: float = 500, decay: float = 0.5
) -> list[str]:
    if not 1 <= delay_ms <= 5000:
        raise OperationError("echo delay must be between 1 and 5000 ms")
    if not 0 < decay <= 1:
        raise OperationError("echo decay must be between 0 and 1")
    return _filter_args(source, destination, f"aecho=0.8:0.88:{delay_ms:g}:{decay:g}")


def earrape_args(source: Path, destination: Path, gain_db: float = 30.0) -> list[str]:
    """Deliberately destroy the audio: massive gain into a bit crusher."""
    if not 10 <= gain_db <= 60:
        raise OperationError("earrape gain must be between 10 and 60 dB")
    filters = f"volume={gain_db}dB,acrusher=level_in=1:level_out=1:bits=4:mode=log:aa=1"
    return _filter_args(source, destination, filters)


def volume_args(source: Path, destination: Path, gain_db: float) -> list[str]:
    if not -60 <= gain_db <= 30:
        raise OperationError("gain must be between -60 and 30 dB")
    return _filter_args(source, destination, f"volume={gain_db}dB")


def normalize_args(
    source: Path,
    destination: Path,
    target_lufs: float = -16.0,
    true_peak: float = -1.5,
    sample_rate: int | None = None,
) -> list[str]:
    """Loudness-normalise, resampling back down: loudnorm always outputs 192 kHz."""
    if not -70 <= target_lufs <= -5:
        raise OperationError("target loudness must be between -70 and -5 LUFS")
    loudnorm = f"loudnorm=I={target_lufs}:LRA=11:TP={true_peak}"
    args = _filter_args(source, destination, loudnorm)
    return [*args[:-1], "-ar", str(sample_rate or DEFAULT_SAMPLE_RATE), args[-1]]


def fade_args(
    source: Path, destination: Path, fade_in: float, fade_out: float, duration: float
) -> list[str]:
    if fade_in < 0 or fade_out < 0:
        raise OperationError("fade durations cannot be negative")
    if fade_in + fade_out > duration:
        raise OperationError("fades are longer than the track itself")
    filters = []
    if fade_in > 0:
        filters.append(f"afade=t=in:st=0:d={fade_in}")
    if fade_out > 0:
        filters.append(f"afade=t=out:st={max(duration - fade_out, 0):.3f}:d={fade_out}")
    if not filters:
        raise OperationError("set at least one of fade_in or fade_out")
    return _filter_args(source, destination, ",".join(filters))


def convert_args(source: Path, destination: Path, bitrate: str | None = None) -> list[str]:
    return ["-i", str(source), "-vn", *encode_args(destination, bitrate), str(destination)]


def denoise_args(source: Path, destination: Path, strength: float = 12.0) -> list[str]:
    if not 0 < strength <= 97:
        raise OperationError("denoise strength must be between 1 and 97")
    return _filter_args(source, destination, f"afftdn=nr={strength}:nf=-25")


def reverse_args(source: Path, destination: Path) -> list[str]:
    return _filter_args(source, destination, "areverse")


def concat_args(
    sources: list[Path],
    destination: Path,
    crossfade: float = 0.0,
    shortest_track: float | None = None,
) -> list[str]:
    """Concatenate tracks, resampling them to a common format first."""
    if len(sources) < 2:
        raise OperationError("concat needs at least two tracks")
    if crossfade < 0:
        raise OperationError("crossfade cannot be negative")
    if shortest_track is not None and crossfade >= shortest_track:
        raise OperationError(
            f"crossfade of {crossfade:g}s is longer than the shortest track ({shortest_track:.1f}s)"
        )
    inputs: list[str] = []
    chains: list[str] = []
    for index, source in enumerate(sources):
        inputs += ["-i", str(source)]
        chains.append(
            f"[{index}:a]aformat=sample_fmts=fltp:sample_rates=48000:"
            f"channel_layouts=stereo[a{index}]"
        )
    if crossfade > 0:
        current = "[a0]"
        for index in range(1, len(sources)):
            label = "[out]" if index == len(sources) - 1 else f"[x{index}]"
            chains.append(f"{current}[a{index}]acrossfade=d={crossfade}:c1=tri:c2=tri{label}")
            current = label
    else:
        labels = "".join(f"[a{index}]" for index in range(len(sources)))
        chains.append(f"{labels}concat=n={len(sources)}:v=0:a=1[out]")
    return [
        *inputs,
        "-filter_complex",
        ";".join(chains),
        "-map",
        "[out]",
        *encode_args(destination),
        str(destination),
    ]


def waveform_args(
    source: Path, destination: Path, width: int = 1280, height: int = 320, color: str = "5865f2"
) -> list[str]:
    if not 320 <= width <= 3840 or not 80 <= height <= 1080:
        raise OperationError("waveform size must be within 320x80 and 3840x1080")
    return [
        "-i",
        str(source),
        "-filter_complex",
        f"[0:a]aformat=channel_layouts=mono,showwavespic=s={width}x{height}:colors=#{color}[v]",
        "-map",
        "[v]",
        "-frames:v",
        "1",
        str(destination),
    ]


async def trim(source: Path, destination: Path, start: float, end: float) -> Path:
    await run_ffmpeg(trim_args(source, destination, start, end))
    return destination


async def change_speed(source: Path, destination: Path, factor: float) -> Path:
    await run_ffmpeg(speed_args(source, destination, factor))
    return destination


async def shift_pitch(
    source: Path, destination: Path, semitones: float, sample_rate: int | None = None
) -> Path:
    await run_ffmpeg(pitch_args(source, destination, semitones, rate_of(sample_rate)))
    return destination


async def shift_pitch_factor(
    source: Path, destination: Path, factor: float, sample_rate: int | None = None
) -> Path:
    await run_ffmpeg(pitch_factor_args(source, destination, factor, rate_of(sample_rate)))
    return destination


async def pitch_transition(
    source: Path,
    destination: Path,
    start_factor: float,
    end_factor: float,
    duration: float,
    sample_rate: int | None = None,
) -> Path:
    await run_ffmpeg(
        pitch_transition_args(
            source,
            destination,
            start_factor,
            end_factor,
            duration,
            sample_rate=rate_of(sample_rate),
        )
    )
    return destination


async def treble(source: Path, destination: Path, gain_db: float) -> Path:
    await run_ffmpeg(treble_args(source, destination, gain_db))
    return destination


async def bass(source: Path, destination: Path, gain_db: float) -> Path:
    await run_ffmpeg(bass_args(source, destination, gain_db))
    return destination


async def echo(source: Path, destination: Path, delay_ms: float, decay: float) -> Path:
    await run_ffmpeg(echo_args(source, destination, delay_ms, decay))
    return destination


async def earrape(source: Path, destination: Path, gain_db: float) -> Path:
    await run_ffmpeg(earrape_args(source, destination, gain_db))
    return destination


async def change_volume(source: Path, destination: Path, gain_db: float) -> Path:
    await run_ffmpeg(volume_args(source, destination, gain_db))
    return destination


async def normalize(
    source: Path, destination: Path, target_lufs: float, sample_rate: int | None = None
) -> Path:
    await run_ffmpeg(normalize_args(source, destination, target_lufs, sample_rate=sample_rate))
    return destination


async def fade(
    source: Path, destination: Path, fade_in: float, fade_out: float, duration: float
) -> Path:
    await run_ffmpeg(fade_args(source, destination, fade_in, fade_out, duration))
    return destination


async def convert(source: Path, destination: Path, bitrate: str | None = None) -> Path:
    await run_ffmpeg(convert_args(source, destination, bitrate))
    return destination


async def denoise(source: Path, destination: Path, strength: float) -> Path:
    await run_ffmpeg(denoise_args(source, destination, strength))
    return destination


async def reverse(source: Path, destination: Path) -> Path:
    await run_ffmpeg(reverse_args(source, destination))
    return destination


async def concat(
    sources: list[Path],
    destination: Path,
    crossfade: float = 0.0,
    shortest_track: float | None = None,
) -> Path:
    await run_ffmpeg(concat_args(sources, destination, crossfade, shortest_track))
    return destination


async def waveform(source: Path, destination: Path, width: int, height: int) -> Path:
    await run_ffmpeg(waveform_args(source, destination, width, height))
    return destination
