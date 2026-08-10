import json

from autoeditbot.media.ffmpeg import parse_probe_output, tail

PROBE = json.dumps(
    {
        "streams": [
            {
                "codec_type": "audio",
                "codec_name": "mp3",
                "sample_rate": "44100",
                "channels": 2,
            }
        ],
        "format": {"duration": "12.5"},
    }
)


def test_parse_probe_output() -> None:
    info = parse_probe_output(PROBE, size_bytes=2048)
    assert (info.duration, info.codec, info.sample_rate, info.channels) == (12.5, "mp3", 44100, 2)
    assert info.has_audio
    assert info.size_bytes == 2048


def test_parse_probe_output_without_audio_stream() -> None:
    payload = json.dumps({"streams": [{"codec_type": "video"}], "format": {}})
    info = parse_probe_output(payload, size_bytes=0)
    assert not info.has_audio
    assert info.duration == 0.0


def test_tail_keeps_last_lines() -> None:
    assert tail("a\n\nb\nc\n", lines=2) == "b\nc"
