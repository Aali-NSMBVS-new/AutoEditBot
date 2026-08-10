# AutoEditBot

A Discord bot that edits audio. Attach a file to a slash command and the bot sends the edited
track back in the channel. Everything runs through `ffmpeg`, so no audio ever leaves your host.

## Commands

| Command | What it does |
| --- | --- |
| `/trim audio start end [format]` | Cut a section out of a track (`ss`, `mm:ss` or `hh:mm:ss`) |
| `/speed audio factor [format]` | Speed up or slow down without changing pitch |
| `/pitch audio semitones [format]` | Shift pitch while keeping the original length |
| `/volume audio gain_db [format]` | Apply a gain in decibels |
| `/normalize audio [target_lufs] [format]` | Loudness-normalise (EBU R128, default −16 LUFS) |
| `/fade audio [fade_in] [fade_out] [format]` | Fade in and/or out |
| `/convert audio format [bitrate]` | Convert between mp3, m4a, ogg, opus, wav and flac |
| `/denoise audio [strength] [format]` | Reduce background noise |
| `/reverse audio [format]` | Play the track backwards |
| `/concat first second [third…] [crossfade] [format]` | Join up to five tracks, optionally crossfaded |
| `/desilence audio [threshold] [min_silence] [padding]` | Automatically cut silent gaps |
| `/waveform audio [width] [height]` | Render a waveform PNG |
| `/info audio` | Duration, codec, sample rate and channel count |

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
3. Invite it with the `bot` and `applications.commands` scopes and the *Send Messages* and
   *Attach Files* permissions.
4. Set `DEV_GUILD_ID` while developing: guild commands appear immediately, global ones can take
   up to an hour to propagate.

No privileged gateway intents are needed.

### Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DISCORD_TOKEN` | — | Bot token (required) |
| `DEV_GUILD_ID` | — | Sync slash commands to one guild instantly |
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
`autoeditbot/pipeline.py` is the shared command path: validate the attachment, download it into a
per-job scratch directory, probe it, run the edit under a concurrency semaphore, then upload the
result and delete the scratch directory.
