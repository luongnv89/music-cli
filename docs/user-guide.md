# User Guide

Complete guide to using music-cli (`mc`) for background music while coding.

## Quick Start

```bash
# Install from PyPI
pip install coder-music-cli

# Play context-aware radio (based on time of day)
mc play

# Control playback
mc pause
mc resume
mc stop
```

## Installation

### Requirements
- Python 3.12+ (`pyproject.toml:10`)
- FFmpeg
- **Supported Platforms**: Linux, macOS, Windows 10+

### Install FFmpeg

**macOS:**
```bash
brew install ffmpeg
```

**Ubuntu/Debian:**
```bash
sudo apt install ffmpeg
```

**Arch Linux:**
```bash
sudo pacman -S ffmpeg
```

**Windows:**
```bash
choco install ffmpeg
# or
winget install ffmpeg
# or
scoop install ffmpeg
```

### Install music-cli

```bash
# From PyPI
pip install coder-music-cli

# Or with uv (faster)
uv pip install coder-music-cli

# From source
git clone https://github.com/luongnv89/music-cli
cd music-cli
pip install -e .

# With AI support (~5GB download)
pip install 'coder-music-cli[ai]'

# With cloud studio support (GMI Cloud / MiniMax: mc cloud, mc studio)
pip install 'coder-music-cli[gmi]'
```

### Shell Completion

`mc` completes its commands, options and option values in Bash (4.4+), Zsh and Fish. Generate the script once with `_MC_COMPLETE=bash_source mc`, `_MC_COMPLETE=zsh_source mc` or `_MC_COMPLETE=fish_source mc` and load it from your shell's startup file; see [Shell Completion](../README.md#shell-completion) in the README for each shell's setup.

## Commands Reference

### Playback Control

| Command | Description |
|---------|-------------|
| `mc play` | Start playing (context-aware) |
| `mc stop` | Stop playback |
| `mc pause` | Pause playback |
| `mc resume` | Resume playback |
| `mc next` | Skip to next track (auto-play mode) |
| `mc status` | Show the player dashboard (same as bare `mc`); `--quote` adds a music quote |
| `mc vol` | Show current volume |
| `mc vol <0-100>` | Set volume |

### Radio Stations

| Command | Description |
|---------|-------------|
| `mc radio` | List all radio stations |
| `mc radio list` | List all radio stations |
| `mc radio play <num>` | Play station by number |
| `mc radio add` | Add a new station interactively |
| `mc radio remove <num>` | Remove a station by number |
| `mc radio update` | Update stations after version upgrade |

### AI Music

| Command | Description |
|---------|-------------|
| `mc ai` | List all AI-generated tracks |
| `mc ai list` | List all AI-generated tracks |
| `mc ai play` | Generate and play AI music |
| `mc ai play -p "prompt"` | Generate with custom prompt |
| `mc ai play --lyrics "<lyrics>"` | Generate lyrics-conditioned music |
| `mc ai replay <num>` | Replay a track by number |
| `mc ai remove <num>` | Remove a track |
| `mc ai model` | List available AI models |

### Cloud & Studio

Needs `pip install 'coder-music-cli[gmi]'`, FFmpeg/ffprobe and a GMI Cloud API key authorized for the audio request queue.

| Command | Description |
|---------|-------------|
| `mc cloud key set <provider>` | Store an API key in the OS keyring (`gmi`, `openrouter`) |
| `mc cloud key get\|delete <provider>` | Read back or remove a stored key |
| `mc cloud key list` | List every supported provider with whether a key is stored (`gmi<TAB>true` on a pipe); key values are never shown |
| `mc cloud ping [provider]` | Check that providers are reachable: one record per provider (`provider`, `status`, `model`, `latency_s`, `error`) on stdout; exits 1 when any is unreachable or has no key |
| `mc cloud smoke` | One real call per free MiniMax model; outputs under `dist/_smoke/` |
| `mc studio doctor` | Preflight check with a fix hint for anything missing |
| `mc studio build <brief.yaml>` | Build a mixed, captioned `dist/<project>/premiere.mp4` (see `examples/neon-rain.yaml`) |
| `mc studio build ... --no-h3` | Add captioned static scene cards rendered locally |
| `mc studio build ... --confirm` | Add MiniMax H3 video scenes, allowing spend past the budget cap |
| `mc studio build ... --from-playlist <file.m3u>` | Seed the plan with abstract taste traits (tempo, key, loudness) |
| `mc studio build ... --resume` / `--force` | Resume a failed build / start over with a fresh plan |
| `mc studio revise <project> "<intent>"` | Regenerate only the parts the change affects |
| `mc studio plan <project>` | Print the stored `plan.yaml` as is (`mc --format json studio plan <project>` for the parsed plan) |
| `mc studio trace <project>` | Show the build trace as a responsive table (`mc --format json studio trace <project>` for the full records) |

### YouTube Replay History

| Command | Description |
|---------|-------------|
| `mc yt` | List replay history |
| `mc yt list` | List replay history |
| `mc yt play <num>` | Replay an entry by number (re-extracts the stream) |
| `mc yt remove <num>` | Remove a history entry |
| `mc yt clear` | Clear entire replay history |

Played videos are recorded in `youtube_cache.json` (max 1000 entries,
`music_cli/youtube_history.py:92-104`). Playback streams via a yt-dlp→ffplay
pipe; no audio is downloaded (`music_cli/sources/youtube.py:120`,
`music_cli/player/ffplay.py:156`).

### History

| Command | Description |
|---------|-------------|
| `mc history` | Show recent playback history |
| `mc history list` | Show recent playback history |
| `mc history list -n 5` | Show last 5 entries |
| `mc history play <num>` | Replay an item by number |

### Moods

| Command | Description |
|---------|-------------|
| `mc mood` | List available moods |
| `mc mood <name>` | Start mood-based radio |

### Daemon Control

| Command | Description |
|---------|-------------|
| `mc daemon status` | Check daemon status |
| `mc daemon start` | Start daemon |
| `mc daemon stop` | Stop daemon |
| `mc daemon restart` | Restart daemon |

### Other

| Command | Description |
|---------|-------------|
| `mc config` | Show config file locations |
| `mc --version` | Show installed version |

## Playback Modes

### Smart Play (auto-detection)

`mc play` auto-detects the source type from the argument:

```bash
mc play                              # Context-aware radio (time of day)
mc play ~/song.mp3                   # Auto-detect: local file
mc play "https://youtube.com/..."    # Auto-detect: YouTube URL
mc play "https://some-stream.mp3"   # Auto-detect: radio stream URL
mc play "deep house"                 # Auto-detect: station name
```

### Mood-Based

```bash
mc play -M focus        # Radio matching the focus mood
mc mood focus           # Same — shortcut for mood radio
```

### Local Mode

```bash
# Specific file
mc play ~/Music/song.mp3

# Shuffle with auto-play
mc play -m local --auto
```

### AI Mode

```bash
# Context-aware generation (default: musicgen-small)
mc ai play

# With mood
mc ai play -M focus

# Custom prompt and duration
mc ai play -p "upbeat jazz piano" -d 60
```

For the full AI command suite, see [AI Music Generation](#ai-music-generation) or the comprehensive [AI Playbook](AI_PLAYBOOK.md).

### YouTube Streaming

```bash
# Stream via yt-dlp→ffplay pipe (recorded in replay history)
mc play "https://youtube.com/watch?v=xxx"

# Replay from history
mc yt play 3
```

Audio streams directly to ffplay; nothing is downloaded
(`music_cli/sources/youtube.py:120`, `music_cli/player/ffplay.py:156`).

### History Mode

```bash
# View history
mc history

# Replay by number
mc history play 3

# Also: replay via play command (deprecated alias; removal planned in v1.0)
mc play -m history -i 3
```

> **Note:** the legacy `-m ai` / `-m history` play modes print deprecation
> warnings and are slated for removal in v1.0 (`music_cli/cli/playback.py:128-139`).

## Moods

The eight moods below are defined in the mood context module
(`music_cli/context/mood.py:7-17`):

| Mood | Description |
|------|-------------|
| `focus` | Lo-fi, ambient for concentration |
| `happy` | Upbeat, cheerful |
| `sad` | Melancholic, emotional |
| `excited` | High-energy, fast tempo |
| `relaxed` | Chill, smooth |
| `energetic` | Powerful, driving beats |
| `melancholic` | Bittersweet, nostalgic |
| `peaceful` | Serene, calm |

```bash
mc mood focus
mc play -M focus
mc ai play -M energetic
```

## Configuration

All config files are stored in a platform-specific directory:

- **Linux/macOS**: `~/.config/music-cli/`
- **Windows**: `%LOCALAPPDATA%\music-cli\`

Show paths:

```bash
mc config
```

### config.toml

Main settings file:

```toml
[player]
backend = "ffplay"
volume = 80

[context]
enabled = true
use_ai = false

[display]
format = "text"    # default output format: "text" or "json" (--format overrides it)
no_color = false   # true: no colour and ASCII symbols, like --no-color
theme = "default"  # "default" or "mono" (bold and dim only, no colours)

[mood_radio_map]
focus = "https://streams.example.com/focus.mp3"
happy = "https://streams.example.com/happy.mp3"
sad = "https://streams.example.com/sad.mp3"
excited = "https://streams.example.com/excited.mp3"

[time_radio_map]
morning = "https://streams.example.com/morning.mp3"
afternoon = "https://streams.example.com/afternoon.mp3"
evening = "https://streams.example.com/evening.mp3"
night = "https://streams.example.com/night.mp3"

[ai]
default_model = "musicgen-small"

[ai.cache]
max_models = 2  # Max models to keep in memory (LRU eviction)

# Optional: customize model parameters
[ai.models.audioldm-s-full-v2.extra_params]
num_inference_steps = 10
guidance_scale = 2.5

[youtube.cache]
enabled = true    # reserved default; no runtime effect today (`music_cli/config.py:59-64`)
max_size_gb = 2.0 # read for `mc yt list` stats only (`music_cli/daemon_handlers.py:652`)
```

Defaults live in `music_cli/config.py:42-66`; AI model defaults in
`music_cli/sources/ai_models/model_config.py:235-239`.

### radios.txt

Radio stations (one per line):

```
# Format: name|url or just url
ChillHop|https://streams.ilovemusic.de/iloveradio17.mp3
Deep House|https://streams.ilovemusic.de/iloveradio14.mp3
Top Hits|https://streams.ilovemusic.de/iloveradio1.mp3

# Raw URL (name = URL)
https://some-stream.example.com/stream.mp3
```

### Files Summary

| File | Purpose |
|------|---------|
| `config.toml` | Settings (volume, mood mappings, version) |
| `daemon.log` | Daemon startup errors (stderr) |
| `radios.txt` | Station URLs (`name\|url` format) |
| `history.jsonl` | Playback history |
| `ai_tracks.json` | AI track metadata (prompts, durations) |
| `ai_music/` | AI-generated audio files |
| `youtube_cache.json` | YouTube replay history (`music_cli/config.py:304`) |
| `youtube_cache/` | YouTube cache dir — no automatic writes (`music_cli/platform/paths.py:88-90`) |

## Workflows

### Focus Session

```bash
mc play -M focus    # Start focus radio
mc status           # What's playing
mc pause            # Pause for a meeting
mc resume           # Back to work
mc stop             # End session
```

### Background Shuffle

```bash
mc play -m local --auto   # Shuffle local library
mc next                    # Skip a track
mc history                 # Review what played
```

### AI Music Generation

```bash
# Install AI dependencies (~5GB: PyTorch + Transformers + Diffusers)
pip install 'coder-music-cli[ai]'

# Generate and manage AI music
mc ai play                              # Context-aware (default: musicgen-small)
mc ai play -p "jazz piano"              # Custom prompt
mc ai play -m audioldm-s-full-v2        # Use AudioLDM model
mc ai play -m bark-small -p "Hello!"    # Use Bark for speech
mc ai play -M focus -d 30              # 30-second focus track
mc ai model                             # List available models
mc ai list                              # List all generated tracks
mc ai replay 1                          # Replay track #1
mc ai remove 2                          # Delete track #2
```

### Available AI Models

Sizes are expected download sizes from the model registry
(`music_cli/sources/ai_models/model_config.py:240-363`):

| Model ID | Type | Best For | Size |
|----------|------|----------|------|
| `musicgen-small` | MusicGen | Music generation (default) | ~2 GB |
| `musicgen-medium` | MusicGen | Higher quality music | ~3.5 GB |
| `musicgen-large` | MusicGen | Best quality music | ~7 GB |
| `musicgen-melody` | MusicGen | Melody-conditioned music | ~3.5 GB |
| `audioldm-s-full-v2` | AudioLDM | Sound effects, ambient audio | ~1.5 GB |
| `audioldm-l-full` | AudioLDM | High-quality audio generation | ~3 GB |
| `bark` | Bark | Speech synthesis, audio with voice | ~5 GB |
| `bark-small` | Bark | Faster speech synthesis | ~2 GB |
| `minimax-music3` | MiniMax Music 3 | Lyrics-conditioned songs | ~24 GB |

For detailed prompt writing tips and recipes, see the [AI Playbook](AI_PLAYBOOK.md).

### Version Updates

When you update music-cli, you'll be notified if new radio stations are available:

```bash
mc radio update

# Options:
# [M] Merge     - Add new stations to your list (recommended)
# [O] Overwrite - Replace with new defaults (backs up old file)
# [K] Keep      - Keep your current stations unchanged
```

> **Upgrading to v0.12.0:** choose **Overwrite** to pick up the new stations and the repaired BBC Radio 3 / Italian stream URLs (your old `radios.txt` is backed up). **Merge** only appends new stations and keeps the old dead URLs in place.

The Merge/Overwrite/Keep prompt is implemented in `music_cli/cli/radio.py:210-212`.

## Troubleshooting

### Daemon Issues

```bash
mc daemon status    # Check if running
mc daemon restart   # Restart if stuck

# Manual cleanup (Linux/macOS)
rm ~/.config/music-cli/music-cli.sock
rm ~/.config/music-cli/music-cli.pid

# Manual cleanup (Windows - PowerShell)
Remove-Item "$env:LOCALAPPDATA\music-cli\music-cli.pid"
```

Daemon status checks use a platform-safe PID liveness probe. Stale PID state is
removed automatically, and the Unix socket is cleaned up when applicable.

### No Sound

1. Check FFmpeg is installed: `which ffplay` (Linux/macOS) or `where ffplay` (Windows)
2. Test manually: `ffplay -nodisp -autoexit /path/to/file.mp3`
3. Check volume: `mc vol`

### Radio Not Playing

1. Check URL accessibility: `curl -I <stream-url>`
2. Try a different station: `mc radio`
3. Check your network connection

### AI Mode Not Working

```bash
# Check if AI dependencies are installed
python -c "import transformers; import torch; print('AI ready!')"

# Install if missing
pip install 'coder-music-cli[ai]'

# Check available models
mc ai model
```

**Memory requirements:**
- Minimum 8GB RAM for smaller models
- 16GB recommended for larger models (`musicgen-large`, `bark`)
- LRU cache limits in-memory usage (default: 2 models)

## MiniMax Music 3

The optional `minimax-music3` model uses the official
[MiniMaxAI/MiniMax-Music3](https://huggingface.co/MiniMaxAI/MiniMax-Music3)
Diffusers pipeline for lyrics-conditioned song generation:

```bash
pip install 'coder-music-cli[minimax]'
mc ai play -m minimax-music3 -p "Acoustic pop with warm guitar" \
  --lyrics '[Verse]
Morning light filtering through the pine
[Chorus]
Softly the world begins to breathe' \
  -d 60
```

The model requires non-empty lyrics, CUDA, `bfloat16`, and approximately 24 GB
of VRAM (`music_cli/sources/ai_models/model_config.py:291-304`). The optional
dependency pins the released Diffusers 0.39.x series, which includes
ModularPipeline support (`pyproject.toml:51-57`). Automated tests
mock loading and generation arguments; they do not download model weights or
verify real inference.

## Tips

- **Autostart**: Add `mc daemon start` to your shell profile
- **Aliases**: `alias mplay='mc play'`
- **Focus**: `mc play -M focus` is the fastest way into a coding session
- **History grep**: `grep focus ~/.config/music-cli/history.jsonl`
- **Suppress color/symbols**: `mc --no-color status` or set `NO_COLOR=1`; both turn colour off and switch symbols, meters and frames to ASCII. `FORCE_COLOR=0` turns colour off but keeps Unicode. See *Colour, Symbols & Layout* in the [README](../README.md) for the full precedence and the responsive layouts
- **Per-session overrides**: `MC_FORMAT=text|json` and `MC_THEME=default|mono` override the saved `[display]` `format` and `theme` without changing `config.toml`. `--format` still beats `MC_FORMAT`, and `--no-color`/`NO_COLOR` still turn colour off under any theme. See *Colour, Symbols & Layout* in the [README](../README.md)
- **Output format**: `mc --format text|json <command>` (default `text`). Commands without structured output (`play`, `mood`, `radio`, `ai play`, `ai model`, `history play`, `yt play/remove/clear`, `cloud key set/get/delete`, …) reject `--format json` with a usage error (exit 2) and print nothing on stdout. Prompts and diagnostics go to stderr, and a pipe gets tab-separated records, so stdout stays clean for scripts. See *Output Formats & Scripting* in the [README](../README.md) for the JSON and pipe contracts and how to migrate scripts that parsed the old display text
