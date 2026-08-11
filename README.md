# AutoEditBot

A Discord bot that edits audio. Attach a file to a message, prefix it with a command, and the bot
replies with the edited track. Everything runs through `ffmpeg`, so no audio ever leaves your host.

Commands are prefixed with **`autoeditbot `** or **`aeb `** (mentioning the bot works too), and are
case-insensitive:

```
aeb trim 0:10 0:25
aeb pitch 1.25 wav
autoeditbot echo 350 0.6
```

You can also reply to a message that has the audio attached instead of re-uploading it.
`aeb help` lists everything; `aeb help <command>` explains one.

## Chaining edits

`edit` applies several steps in one pass, in the order you write them. Steps are separated by
commas, arguments follow `=`, and steps taking more than one argument separate them with `;`:

```
aeb edit pitch=0.749,pitchtrans=1;1.498,reverse,normalize=-24,reverse,denoise=3.33,rev
aeb edit trim=0:05;0:20,fadein=1,bass=6,format=wav
```

Every step below is available: `pitch`, `pitchtransition`/`pitchtrans`, `pitchsemitones`,
`speed`/`preservedpitch`/`pp`, `volume`, `normalize`, `fade`, `fadein`, `fadeout`, `trim`,
`reverse`/`rev`, `denoise`, `treble`, `bass`, `echo`, `earrape` and `removesilence`/`desilence`.
Arguments are optional wherever the standalone command has a default. Add `format=wav` anywhere to
choose the output format; intermediate steps stay lossless. Up to 12 steps per chain, and a step
that fails tells you which position it was in.

## Commands

### Editing

| Command | What it does |
| --- | --- |
| `edit <steps>` | Apply several steps in one go, see above |
| `trim <start> <end> [format]` | Cut a section out (`ss`, `mm:ss` or `hh:mm:ss`) |
| `speed <factor> [format]` — aliases `preservedpitch`, `pp` | Change tempo, pitch untouched |
| `pitch <factor> [format]` | Tape-style pitch shift; speed follows the pitch |
| `pitchtransition <from> <to> [format]` — alias `pitchtrans` | Slide the pitch across the track, length preserved |
| `pitchsemitones <n> [format]` — alias `semitones` | Pitch shift in semitones, length preserved |
| `volume <gain_db> [format]` | Apply a gain in decibels |
| `normalize [target_lufs] [format]` | Loudness-normalise (EBU R128, default −16 LUFS) |
| `fade <in> <out> [format]` | Fade both ends |
| `fadein [seconds] [format]` | Fade the start in |
| `fadeout [seconds] [format]` | Fade the end out |
| `convert <format> [bitrate]` | Convert between mp3, m4a, ogg, opus, wav and flac |
| `denoise [strength] [format]` | Reduce background noise |
| `reverse [format]` — alias `rev` | Play the track backwards |

### Filters

| Command | What it does |
| --- | --- |
| `treble [gain_db] [format]` | Boost or cut the highs |
| `bass [gain_db] [format]` | Boost or cut the lows |
| `echo [delay_ms] [decay] [format]` | Add an echo |
| `earrape [gain_db] [format]` | Massive gain into a bit crusher, on purpose |

### Tools

| Command | What it does |
| --- | --- |
| `concat [crossfade] [format]` — alias `join` | Join up to five attached tracks, optionally crossfaded |
| `removesilence [threshold_db] [min_silence] [padding]` — alias `desilence` | Cut silent gaps |
| `waveform [width] [height]` | Render a waveform PNG |
| `info` | Duration, codec, sample rate and channel count |

`[format]` is any of `mp3`, `m4a`, `ogg`, `opus`, `wav`, `flac`; it defaults to the input format.
Video files (mp4, mov, mkv, webm) are accepted as input — the bot uses their audio track.

## Setup

Requires Python 3.10+ and `ffmpeg`/`ffprobe` on `PATH`.

```bash
sudo apt-get install ffmpeg          # or: brew install ffmpeg
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env                 # then paste your bot token
python -m autoeditbot
```

### Discord application

1. Create an application at <https://discord.com/developers/applications> and add a bot.
2. Copy the bot token into `DISCORD_TOKEN` in `.env`.
3. **Enable the Message Content Intent** under Bot → Privileged Gateway Intents. Prefix commands
   cannot work without it — the bot simply cannot see what people type.
4. Invite it with the `bot` scope and the *Send Messages*, *Attach Files* and *Read Message
   History* permissions.

### Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DISCORD_TOKEN` | — | Bot token (required) |
| `MAX_INPUT_MB` | `100` | Largest accepted upload |
| `MAX_OUTPUT_MB` | `8` | Largest file the bot will try to send back; raise it for boosted servers |
| `JOB_TIMEOUT_SECONDS` | `300` | Per-job ffmpeg timeout |
| `MAX_CONCURRENT_JOBS` | `2` | How many ffmpeg jobs run at once |
| `WORK_DIR` | `workdir` | Scratch directory, cleaned after every job |
| `FFMPEG_PATH` / `FFPROBE_PATH` | `ffmpeg` / `ffprobe` | Binary locations |

## Development

```bash
ruff check . && ruff format --check .
mypy autoeditbot
pytest
```

The ffmpeg-backed tests generate their own tone files and are skipped when ffmpeg is missing.

## How it works

`autoeditbot/media/operations.py` holds one pure `*_args` builder per edit, so filter graphs are
unit tested without touching ffmpeg, plus a thin coroutine that runs them.
`autoeditbot/pipeline.py` is the shared command path: collect the attachments (from the message or
the one it replies to), validate them, download into a per-job scratch directory, probe, run the
edit under a concurrency semaphore, then upload the result and delete the scratch directory.
