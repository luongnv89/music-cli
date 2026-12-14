<p align="center">
  <img src="assets/logo/logo-full.svg" alt="music-cli logo" width="340">
</p>

<p align="center">
  <a href="https://pypi.org/project/coder-music-cli/"><img src="https://img.shields.io/pypi/v/coder-music-cli.svg" alt="PyPI version"></a>
  <a href="https://pepy.tech/project/coder-music-cli"><img src="https://static.pepy.tech/badge/coder-music-cli" alt="PyPI Downloads"></a>
  <a href="https://github.com/luongnv89/music-cli/stargazers"><img src="https://img.shields.io/github/stars/luongnv89/music-cli?style=social" alt="GitHub Stars"></a>
  <a href="https://github.com/luongnv89/music-cli/network/members"><img src="https://img.shields.io/github/forks/luongnv89/music-cli?style=social" alt="GitHub Forks"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.12+-blue.svg" alt="Python 3.12+"></a>
  <a href="https://opensource.org/licenses/MIT"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT"></a>
</p>

<h1 align="center">Your Coding Soundtrack, Without Leaving the Terminal</h1>

<p align="center">
  <strong>mc</strong> (music-cli) is a background music daemon for developers. Radio streams, local MP3s, YouTube audio, and AI-generated music — all from one command. Stay in flow, skip the browser tab.
</p>

<p align="center">
  <a href="#get-started-in-30-seconds"><strong>Get Started in 30 Seconds →</strong></a>
</p>

<p align="center">
  <img src="music-cli-ai.gif" alt="music-cli AI demo" width="600">
</p>

---

## Project Layout

```
music-cli/
├── music_cli/
│   ├── cli/              # CLI command groups (play, radio, ai, cloud, studio)
│   ├── cloud/            # Cloud adapters (GMI, OpenRouter) + secrets
│   ├── studio/           # Creative compiler (director, graph, nodes)
│   │   ├── nodes/        # Processing nodes (ffmpeg, music, speech, video)
│   │   └── ...           # build.py, doctor.py, graph.py, taste.py, trace.py
│   └── ...               # daemon, player, sources, youtube
├── tests/                # Unit + integration tests
├── examples/             # Example studio build definitions
├── docs/                 # Documentation
├── pyproject.toml        # Project config
└── README.md             # You are here
```

---

## Sound Familiar?

- You open Spotify or YouTube to play focus music. Twenty minutes later you're watching a video essay about fonts. Your flow state is gone.
- You want background music while coding, but you don't want *another* app eating RAM and competing for your audio output.
- You finally find the right playlist... and it ends. Or an ad plays. Or the stream dies. Now you're debugging your music instead of your code.

Developers deserve a music player that respects the way they work: in the terminal, in the background, uninterrupted.

## How mc Fixes This

- **Zero context-switching.** Start, pause, and skip tracks without leaving your terminal. Four keystrokes, not four clicks.
- **Always playing.** A persistent background daemon means your music survives terminal closes, SSH sessions, and IDE restarts.
- **100 curated radio stations.** Lo-fi, synthwave, jazz, classical, indie, hip-hop, world music — ready out of the box. No account required.
- **AI-generated music.** Generate unique focus tracks with MusicGen, AudioLDM, or Bark. Your music, your mood, no subscription.
- **YouTube audio streaming.** Paste a URL, get audio — streamed via a yt-dlp→ffplay pipe, nothing downloaded to disk (`music_cli/sources/youtube.py:120`, `music_cli/player/ffplay.py:156`). Played videos land in a replay history you can revisit with `mc yt`.

```bash
mc play -M focus    # Start focus music
mc pause            # Pause for a meeting
mc resume           # Back to coding
mc status           # What's playing (add --quote for a music quote)
```

## How It Works

1. **Install** — one command, no config files to write.
   ```bash
   curl -fsSL https://raw.githubusercontent.com/luongnv89/music-cli/main/install.sh | bash
   ```
2. **Play** — pick a mode: radio, local files, YouTube, or AI.
   ```bash
   mc play -M focus
   ```
3. **Forget about it** — the daemon runs in the background. Control it whenever you need.
   ```bash
   mc pause    # meeting time
   mc resume   # back to work
   ```
4. **Explore** — discover 100 stations, generate AI tracks, or stream from YouTube.
   ```bash
   mc radio                        # Browse stations
   mc ai play -p "jazz piano"     # Generate a track
   mc yt play URL                  # Stream YouTube audio
   ```

<p align="center">
  <a href="#get-started-in-30-seconds"><strong>Start Playing Now →</strong></a>
</p>

## What You Get

| Feature | Details |
|---------|---------|
| **Background daemon** | Music survives terminal closes and IDE restarts |
| **100 radio stations** | Lo-fi, synthwave, jazz, classical, rock, hip-hop, news, plus French, Spanish, Italian, German, Dutch, Portuguese, Asian and world stations — no account needed (100 pre-configured, `music_cli/config.py:207-384`) |
| **AI music generation** | MusicGen, AudioLDM, Bark — generate unique tracks from text prompts, or send them to a remote ACE Music service with `mc ai play -m ace-music-v1-flash` (no local AI models needed; see [ACE Music](docs/ACE_MUSIC.md)) |
| **AI studio** | `mc studio build brief.yaml` turns a written brief into a mixed, captioned `premiere.mp4` with MiniMax models on GMI Cloud; `mc studio revise` changes it in plain words (needs the `[gmi]` extra and a GMI Cloud key; `music_cli/cli/studio.py`) |
| **YouTube audio** | Paste a URL, stream audio via yt-dlp→ffplay. Played videos are kept in a replay history (`mc yt`) for one-command replay (`music_cli/youtube_history.py:92-104`) |
| **Context-aware** | Auto-selects music based on time of day and your mood |
| **Local MP3 playback** | Shuffle your own library with `--auto` |
| **Inspirational quotes** | `mc status --quote` adds a random music quote to the dashboard |
| **Script-friendly output** | `mc --format json <command>` or a pipe gives stable JSON or tab-separated records; save defaults in the `[display]` table of `config.toml` or set `MC_FORMAT` / `MC_THEME` per session (see **Output Formats & Scripting**) |
| **Cross-platform** | Linux, macOS, Windows 10+ |

## Get Started in 30 Seconds

### Quick Install

Download and inspect the script first, then run it (recommended):

```bash
curl -fsSL https://raw.githubusercontent.com/luongnv89/music-cli/main/install.sh -o install.sh
less install.sh   # review
bash install.sh
```

Or pipe it straight into bash:

```bash
curl -fsSL https://raw.githubusercontent.com/luongnv89/music-cli/main/install.sh | bash
```

Or with wget:

```bash
wget -qO- https://raw.githubusercontent.com/luongnv89/music-cli/main/install.sh | bash
```

### Install from PyPI

```bash
pip install coder-music-cli

# FFmpeg is required
brew install ffmpeg       # macOS
sudo apt install ffmpeg   # Ubuntu/Debian
choco install ffmpeg      # Windows
```

### Optional Extras

```bash
# YouTube streaming support (~10MB)
pip install 'coder-music-cli[youtube]'

# AI music generation (~5GB — PyTorch + Transformers + Diffusers)
pip install 'coder-music-cli[ai]'

# MiniMax Music 3 (~24GB VRAM; CUDA/bfloat16 required)
pip install 'coder-music-cli[minimax]'

# GMI Cloud / MiniMax adapters + keyring API key storage (`mc cloud`, `mc studio`)
pip install 'coder-music-cli[gmi]'

# Both
pip install 'coder-music-cli[youtube,ai]'
```

### Shell Completion

`mc` can complete its commands, subcommands, options and option values in Bash, Zsh and Fish, for example `mc radio <Tab>` or `mc --format <Tab>`. The completion script is generated by `mc` itself, so it matches the installed version. Hidden aliases such as `s`, `pp` and `r` still work but are not offered.

Saving the script to a file once keeps new shells fast, because Python does not start every time a shell opens. Run the save command again after upgrading music-cli. Then open a new shell.

**Bash** (4.4 or newer; macOS's `/bin/bash` is 3.2, so use a newer one such as Homebrew's `bash`):

```bash
_MC_COMPLETE=bash_source mc > ~/.mc-complete.bash
echo '. ~/.mc-complete.bash' >> ~/.bashrc

# Or generate it at every shell start instead (add to ~/.bashrc):
eval "$(_MC_COMPLETE=bash_source mc)"
```

**Zsh** (`compinit` must run first: `autoload -Uz compinit && compinit` in `~/.zshrc`, which frameworks such as Oh My Zsh already do):

```zsh
_MC_COMPLETE=zsh_source mc > ~/.mc-complete.zsh
echo '. ~/.mc-complete.zsh' >> ~/.zshrc   # after compinit

# Or generate it at every shell start instead (add to ~/.zshrc after compinit):
eval "$(_MC_COMPLETE=zsh_source mc)"

# Or install it as an autoloaded function named _mc on your fpath:
mkdir -p ~/.zfunc && _MC_COMPLETE=zsh_source mc > ~/.zfunc/_mc
# and in ~/.zshrc, before compinit: fpath=(~/.zfunc $fpath)
```

**Fish** (loaded automatically from the completions directory):

```fish
mkdir -p ~/.config/fish/completions
env _MC_COMPLETE=fish_source mc > ~/.config/fish/completions/mc.fish
```

The long command name `music-cli` uses its own variable: replace `_MC_COMPLETE` with `_MUSIC_CLI_COMPLETE` and `mc` with `music-cli`, for example `_MUSIC_CLI_COMPLETE=bash_source music-cli`.

### Verify the Installer Checksum

Every release publishes a SHA-256 checksum for `install.sh` as a release asset (`install.sh.sha256`). To verify the script you downloaded matches the released one:

```bash
# Download the script and its checksum from the latest release
curl -fsSLO https://github.com/luongnv89/music-cli/releases/latest/download/install.sh
curl -fsSLO https://github.com/luongnv89/music-cli/releases/latest/download/install.sh.sha256

sha256sum -c install.sh.sha256   # must print: install.sh: OK
```

If verification fails, do not run the script — re-download or report it via [SECURITY.md](SECURITY.md).

## FAQ

**Is it free?**
Yes, 100%. music-cli is MIT licensed, open source, and always will be. No accounts, no subscriptions, no ads.

**Does it work on my OS?**
Linux, macOS, and Windows 10+ are all supported. You need Python 3.12+ (`pyproject.toml:10`) and FFmpeg.

**How much disk space does AI music need?**
The base install is tiny. The `[ai]` extra downloads ~5GB (PyTorch + HuggingFace models). Models download on first use, not at install time.

**How does it compare to Spotify/YouTube Music?**
music-cli is not a replacement for your music library. It's a lightweight, terminal-native player for background music while coding. No browser tabs, no electron apps, no accounts.

**Is it actively maintained?**
Yes. The latest release is v0.13.0 (`music_cli/__init__.py:3`). Check the [changelog](CHANGELOG.md) for recent updates.

**Can I add my own radio stations?**
Absolutely. Run `mc radio add` or edit `~/.config/music-cli/radios.txt` directly. Format: `Station Name|stream-url`.

**What AI models are supported?**
MusicGen (small/medium/large/melody), AudioLDM (small/large), Bark (standard/small), optional lyrics-conditioned MiniMax Music 3, and remote endpoint-managed profiles such as ACE Music V1 Flash. See the [AI Playbook](docs/AI_PLAYBOOK.md) and [ACE Music guide](docs/ACE_MUSIC.md) for examples and tips.

## Start Coding with Music

You're one command away from a focus soundtrack that never interrupts you. No signups, no ads, no browser tabs. MIT licensed, open source, and built for developers who live in the terminal.

```bash
curl -fsSL https://raw.githubusercontent.com/luongnv89/music-cli/main/install.sh | bash && mc play -M focus
```

[**Install music-cli →**](#get-started-in-30-seconds)

---

## Documentation

| Document | Description |
|----------|-------------|
| [User Guide](docs/user-guide.md) | Complete usage instructions |
| [AI Playbook](docs/AI_PLAYBOOK.md) | AI music generation guide with examples |
| [ACE Music](docs/ACE_MUSIC.md) | Remote ACE Music V1 Flash setup and endpoint configuration |
| [Architecture](docs/architecture.md) | System design and diagrams |
| [Development](docs/development.md) | Contributing guide |
| [Troubleshooting](docs/troubleshooting.md) | Validated fixes from runbook checks |
| [Decisions Log](docs/DECISIONS.md) | Doc-reconciliation decisions with sources |
| [Changelog](CHANGELOG.md) | Version history and release notes |

<details>
<summary><strong>Command Reference</strong></summary>

```
mc                          # show status
mc play [SOURCE]            # smart play (auto-detects file/URL/station)
mc play -M focus            # mood-based radio
mc stop / mc s              # stop
mc pause / mc pp            # pause
mc resume / mc r            # resume
mc next / mc n              # next track
mc vol [0-100]              # get/set volume
mc status / mc st           # player dashboard (--quote adds a quote)

mc radio / mc radio list    # list stations by category
mc radio play N             # play station #N
mc radio add                # add station
mc radio remove N           # remove station
mc radio update             # update station list

mc yt play URL              # stream YouTube audio
mc yt / mc yt list          # list replay history
mc yt play N                # replay a history entry
mc yt remove N / clear      # manage history

mc ai play [-p PROMPT]      # generate AI music
mc ai play --lyrics LYRICS  # lyrics-conditioned models such as MiniMax Music 3
mc ai / mc ai list          # list generated tracks
mc ai replay N              # replay generated track
mc ai model                 # list/download/delete/default models

mc history / mc h            # show play history
mc history play N            # replay from history
mc mood [MOOD]              # list moods or play mood radio

mc config                   # show config paths
mc cloud key set gmi        # store GMI Cloud API key in the system keyring
mc cloud key get|delete|list # manage stored keys (providers: gmi, openrouter)
mc cloud ping [PROVIDER]    # check each provider is reachable
mc cloud smoke              # one real call per free MiniMax model -> dist/_smoke/

mc studio doctor            # preflight: ffmpeg, keys, budget, endpoint, disk
mc studio build BRIEF.yaml  # brief -> dist/<project>/premiere.mp4 (--resume, --force, --no-h3, --confirm, --from-playlist)
mc studio revise P "INTENT" # regenerate only the parts the change affects
mc studio plan P / trace P  # show a project's plan / build trace

mc daemon start|stop|restart|status # manage daemon

mc --format json status     # one JSON document for scripts (see Output Formats)
mc --no-color status        # no colour, ASCII symbols (see Colour, Symbols & Layout)
```

> **API key requirement:** The GMI Cloud key must be authorized for the **audio queue endpoint**
> (`console.gmicloud.ai/api/v1/ie/requestqueue/apikey/requests`) — not just the text model endpoint
> (`api.gmi-serving.com`). A key scoped only for text models (e.g. `MiniMaxAI/MiniMax-M3` on the
> serving endpoint) will pass `mc cloud ping` but will fail with `HTTP 400` during `mc studio build`
> because Music 3.0 and Speech 2.8 run as async jobs on the queue endpoint. If your key works for
> text but not audio, you need a key with audio-model access.
>
> Check your key with `mc studio doctor` — the `gmi key` check should be `ok` (stored in the OS keyring).

> **Note:** `music-cli` still works as the full command name for all commands.

Use `-h` or `--help` at any level for details (e.g. `mc -h`, `mc play -h`, `mc radio -h`). `mc -h` lists the commands by purpose (Playback, Discover, Create, System) with a few starter examples, and help wraps to your terminal width (at most 80 columns).

`--format` and `--no-color` are options of `mc` itself, so they go before the command: `mc --format json status`, not `mc status --format json`.

</details>

<details>
<summary><strong>Migration Guide (from music-cli v1)</strong></summary>

| Old command | New command |
|---|---|
| `music-cli play -m local -s file.mp3` | `mc play file.mp3` |
| `music-cli play -m youtube -s URL` | `mc yt play URL` |
| `music-cli play -m history -i 3` | `mc history play 3` |
| `music-cli play -m ai` | `mc ai play` |
| `music-cli radios` | `mc radio` |
| `music-cli update-radios` | `mc radio update` |
| `music-cli volume 50` | `mc vol 50` |

All old command names continue to work as hidden aliases; they are simply no longer shown in `--help`.

</details>

<details>
<summary><strong>Play Modes</strong></summary>

```bash
# Smart play (auto-detects source)
mc play                              # Context-aware radio
mc play ~/song.mp3                   # Local file
mc play "https://youtube.com/..."    # YouTube URL
mc play "deep house"                 # Station name

# Mood-based
mc play -M focus                     # By mood

# Local shuffle
mc play -m local --auto              # Shuffle local files

# AI (requires [ai] extras)
mc ai play -p "happy jazz" -d 60    # Generate a 60s track

# YouTube
mc yt play URL                       # Stream YouTube audio

# History
mc history play 3                    # Replay item #3
```

</details>

<details>
<summary><strong>Radio Station Management</strong></summary>

```bash
# List all stations with numbers
mc radio
mc radio list

# Play by station number
mc radio play 5

# Add a new station interactively
mc radio add

# Remove a station
mc radio remove 10
```

### Pre-configured Stations

100 stations across multiple genres and languages (`music_cli/config.py:207-384`), each checked to decode real audio with `scripts/validate_radios.py`:

- **Chill/Lo-fi & Ambient**: ChillHop, SomaFM (Groove Salad, Drone Zone, Deep Space One), Slow Focus [NTS], Ambient Sleeping Pill
- **Electronic**: Deep House, DEF CON Radio, Beat Blender, Techno [rautemusik], Radio FG
- **Pop/Rock/Indie**: Top Hits, 80s Hits, BBC Radio 1/2/6 Music, KEXP, Radio Caroline, Metal [SomaFM]
- **Eclectic**: Radio Paradise, KCRW Eclectic 24, WFMU, NTS Radio 1, Radio Nova, ByteFM
- **Hip-Hop/Soul/Reggae**: BBC Radio 1Xtra, Capital XTRA, Seven Inch Soul, Heavyweight Reggae, FIP Reggae
- **Synthwave**: Nightride FM, Chillsynth FM, Darksynth FM, Datawave FM, Spacesynth FM
- **Jazz & Blues**: Jazz24, Radio Swiss Jazz, WWOZ New Orleans, TSF Jazz, Jazz Radio Blues
- **Country/Folk**: Boot Liquor, 181.fm Kickin' Country, Celtic Music Radio
- **Classical**: Classical (Radio Swiss Classic), BBC Radio 3, Classic FM, Venice Classic Radio, Klassik Radio
- **News/Talk**: BBC World Service, NPR 24 Hour, Deutschlandfunk, France Inter
- **French**: FIP (Radio, Rock, Jazz, Electro, Groove, Monde), France Musique, Mouv
- **Spanish/Latin**: Los 40 Principales, Cadena SER, Cadena 100, Tropical 100 Salsa, Cumbias Inmortales, Argentine Tango Radio
- **Italian**: Radio Italia, RTL 102.5, Radio 105, Virgin Radio Italy, Radio Deejay, RDS, Radio Capital
- **German/Dutch**: 1LIVE, Radio Bob, NPO Radio 2, NPO 3FM
- **Portuguese**: Antena 1 Brasil, Bossa Jazz Brasil, Radio Comercial, Antena 1 Fado
- **Asian & World**: Listen.moe J-Pop/K-Pop, SBS PopAsia, Mirchi Top 20, Suburbs of Goa, LagosJump Radio, Trace FM, Radio Orient

</details>

<details>
<summary><strong>AI Music Generation</strong></summary>

Generate unique audio with multiple AI models via HuggingFace:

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
| `ace-music-v1-flash` | Remote | ACE Music V1 Flash endpoint, optional lyrics | endpoint-managed |

Sizes are the expected download sizes from the model registry (`music_cli/sources/ai_models/model_config.py`).

### AI Command Suite

| Command | Description |
|---------|-------------|
| `mc ai model` | List all available AI models |
| `mc ai list` | Show all AI-generated tracks: full prompt, model, duration, creation time and ready/missing status |
| `mc ai play` | Generate music from current context |
| `mc ai play -m <model>` | Generate with specific model |
| `mc ai play -p "prompt"` | Generate with custom prompt |
| `mc ai play -M focus` | Generate with specific mood |
| `mc ai play -d 30` | Generate 30-second track (default: 15s) |
| `mc ai replay <num>` | Replay track by number (regenerates if file missing) |
| `mc ai remove <num>` | Delete track and audio file |

### AI Features
- **Multiple models** — MusicGen, AudioLDM, Bark, optional MiniMax Music 3, and configurable remote endpoints
- **Smart caching** — LRU cache keeps up to 2 models in memory (configurable)
- **Download progress** — Progress bar shown during model downloads
- **GPU memory management** — Automatic cleanup when switching models
- **Context-aware** — Uses time of day, day of week, and session mood
- **Custom prompts** — Generate exactly what you want with `-p`
- **Seamless looping** — All tracks engineered for infinite playback
- **Track management** — List, replay, and remove generated tracks
- **Regeneration** — Missing files can be regenerated with original prompt

### AI Requirements
- ~5GB disk space minimum (PyTorch + Transformers + Diffusers)
- ~8GB RAM minimum for generation (16GB recommended for larger models)
- MiniMax Music 3 uses `pip install 'coder-music-cli[minimax]'`, requires CUDA, bfloat16, and approximately 24GB VRAM
- Models are downloaded on first use

### AI Configuration

Configure in `~/.config/music-cli/config.toml`:

```toml
[ai]
default_model = "musicgen-small"  # Default model for generation

[ai.cache]
max_models = 2  # Max models to keep in memory (LRU eviction)

[ai.models.audioldm-s-full-v2.extra_params]
num_inference_steps = 10  # More = better quality, slower
guidance_scale = 2.5      # How closely to follow prompt
```

</details>

<details>
<summary><strong>YouTube Audio Streaming &amp; Replay History</strong></summary>

Stream audio directly from YouTube URLs; every video you play is recorded in a replay history:

```bash
# Stream audio from a URL (recorded in replay history)
mc play "https://youtube.com/watch?v=..."
mc play "https://youtu.be/..."

# Manage replay history
mc yt                    # List replay history
mc yt list               # Same as above
mc yt play 3             # Replay history entry #3 (re-extracts the stream)
mc yt remove 1           # Remove history entry #1
mc yt clear              # Clear entire history
```

### YouTube Command Suite

| Command | Description |
|---------|-------------|
| `mc yt` | List replay history (default) |
| `mc yt list` | List replay history entries |
| `mc yt play <num>` | Replay an entry by number |
| `mc yt remove <num>` | Remove a history entry |
| `mc yt clear` | Clear all history entries |

### How It Works
- **Streaming playback** — Audio is extracted with yt-dlp and piped straight into ffplay; nothing is downloaded to disk (`music_cli/sources/youtube.py:112-120`, `music_cli/player/ffplay.py:156`)
- **Replay history** — Played videos are recorded with title/artist/duration, newest first (`music_cli/youtube_history.py:92-107`)
- **History cap** — At most 1000 entries are kept (`music_cli/youtube_history.py:96`)
- **Replay** — `mc yt play <num>` re-extracts the stream from the stored URL; if a `<video_id>.m4a` file was placed manually in `youtube_cache/`, it is played directly instead (`music_cli/daemon_handlers.py:686-708`)
- Requires the `[youtube]` extra, pinned to yt-dlp ≥ 2026.7.4 (`pyproject.toml:58-62`)

### Storage Location

- **Linux/macOS**: `~/.config/music-cli/youtube_cache.json` (history metadata) and `youtube_cache/` (`music_cli/config.py:304`, `music_cli/platform/paths.py:88-90`)
- **Windows**: `%LOCALAPPDATA%\music-cli\youtube_cache\` (`music_cli/platform/paths.py:130-140`)

</details>

<details>
<summary><strong>Moods</strong></summary>

`focus` `happy` `sad` `excited` `relaxed` `energetic` `melancholic` `peaceful`

</details>

<details>
<summary><strong>Configuration</strong></summary>

Configuration files location:
- **Linux/macOS**: `~/.config/music-cli/`
- **Windows**: `%LOCALAPPDATA%\music-cli\`

| File | Purpose |
|------|---------|
| `config.toml` | Settings (volume, mood mappings, version) |
| `daemon.log` | Daemon startup errors (stderr) |
| `radios.txt` | Station URLs (name\|url format) |
| `history.jsonl` | Play history |
| `ai_tracks.json` | AI track metadata (prompts, durations) |
| `ai_music/` | AI-generated audio files |
| `youtube_cache.json` | YouTube replay history (`music_cli/config.py:304`) |
| `youtube_cache/` | YouTube cache dir — no automatic writes; see replay notes above |

### Version Updates

When you update music-cli, you'll be notified if new radio stations are available:

```bash
# Check and update stations
mc radio update

# Options:
# [M] Merge   - Add new stations to your list (recommended)
# [O] Overwrite - Replace with new defaults (backs up old file)
# [K] Keep    - Keep your current stations unchanged
```

> **Upgrading to v0.12.0:** choose **Overwrite** to pick up the new stations and the repaired BBC Radio 3 / Italian stream URLs (your old `radios.txt` is backed up). **Merge** only appends new stations and keeps the old dead URLs in place.

### Add Custom Stations

```bash
# Interactive
mc radio add

# Or edit directly: ~/.config/music-cli/radios.txt
ChillHop|https://streams.example.com/chillhop.mp3
Jazz FM|https://streams.example.com/jazz.mp3
```

</details>

<details>
<summary><strong>Playback Dashboard</strong></summary>

`mc` and `mc status` (alias `mc st`) show the same player dashboard: the playback state first, then the track (and artist when known), the source, a volume meter, the mood, the time context and auto-play. Only what the daemon reports is shown, so there is no progress bar: the player does not report a playback position.

```text
$ mc status
╭─┤ Now playing ├──────────────────────────────────────────╮
│ ▶ Playing                                                │
│ Groove Salad                                             │
│ by SomaFM                                                │
│                                                          │
│ Volume     ████████████████████████████████░░░░░░░░  80% │
│ Source                                             radio │
│ From         https://ice1.somafm.com/groovesalad-128-mp3 │
│ Mood                                               focus │
│ Context                                morning / weekday │
│ Auto-play                                            off │
╰──────────────────────────────────────────────────────────╯
```

The state can be playing, paused, stopped, loading or error. When paused, the dashboard suggests what to run next under the panel:

```text
╰──────────────────────────────────────────────────────────╯
→ mc resume (carry on)   → mc stop
```

When nothing is playing, it says so and offers ways to start:

```text
$ mc status
╭─┤ Now playing ├──────────────────────────────────────────────────────────────╮
│ ⏹ Stopped                                                                    │
│ Nothing is playing.                                                          │
│                                                                              │
│ Volume                         ██████████████░░░░░░░░░░░░░░░░░░░░░░░░░░  35% │
│ Context                                                      night / weekend │
│ Auto-play                                                                off │
╰──────────────────────────────────────────────────────────────────────────────╯
→ mc play (radio for the time of day)   → mc play -M focus (music for a mood)
→ mc radio list (browse stations)
```

The playback controls confirm on one line with the track when the daemon reports one, and `mc vol` shows a meter:

```text
$ mc pause
⏸ Paused: Groove Salad [radio]
$ mc vol
Volume ████████████████████████████████░░░░░░░░  80%
```

Add a random music quote with `mc status --quote`. The version is `mc --version` (the dashboard no longer prints the version or GitHub lines). To read the dashboard from a script, use `mc --format json status` or a pipe; see **Output Formats & Scripting**.

</details>

<details>
<summary><strong>Output Formats &amp; Scripting</strong></summary>

Every command picks its output from where stdout goes and from the global `--format text|json` option (default `text`, or the `format` saved in `config.toml`; see **Saved display preferences** under **Colour, Symbols & Layout**):

| Where stdout goes | What you get |
|---|---|
| A terminal | Panels, tables and meters that fit the terminal width (see **Colour, Symbols & Layout**) |
| A pipe or a file | Plain text with no colour and no frames. Structured results become tab-separated records, one per line, whatever the width |
| `mc --format json <command>` | One JSON document on stdout |

**Streams.** stdout carries only results. Prompts and confirmations, errors and hints, and the elapsed-time line of long operations go to stderr. Empty-list messages go to stderr when stdout is not a terminal. The elapsed-time line appears only on an interactive stderr, after two seconds, and is erased when the operation ends. So `mc ... > out.txt` holds only data.

**Exit codes.**

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | The daemon, a remote service or the machine could not do it (daemon not reachable, `mc next` without auto-play, a provider `mc cloud ping` cannot reach or has no key for, a failed `mc studio doctor` check) |
| `2` | Invalid input: an out-of-range number, an unknown model, a bad option, or `--format json` on a command that does not support it |

A failure reported as an error writes nothing to stdout. The exceptions are `mc cloud ping`, `mc cloud smoke` and `mc studio doctor`: they still write their records (or JSON) to stdout, then exit `1` if any provider or check failed, with no `Error:` line. For an error, a pipe or file on stderr gets `Error: <message>` followed by any recovery hint, each line whole for `grep`; a terminal gets the same message with an error symbol and an indented hint.

**JSON.** `--format json` writes strict, ASCII-only JSON (non-ASCII characters and control characters are `\u` escapes). A list is an array (`[]` when empty), and an action or a status is one object. Unknown values are `null`. Colour settings never change the JSON.

These commands support `--format json`:

| Commands | Result |
|---|---|
| `mc`, `mc status` | Object: `state`, `track` (`title`, `artist`, `source`, `source_type`, `duration`) or `null`, `volume`, `mood`, `auto_play`, `context` |
| `mc stop`, `pause`, `resume`, `next` | Object: `action`, `status`, `track` |
| `mc vol [N]` | Object: `{"volume": N}` |
| `mc config` | Object of three groups: `configuration`, `library`, `runtime` |
| `mc daemon start\|stop\|restart\|status` | Object: `action`, `result`, `pid` (plus `log` for start and restart, and `previous_pid` for restart) |
| `mc history`, `mc history list` | Array of entries |
| `mc yt`, `mc yt list` | Array of entries |
| `mc ai`, `mc ai list` | Array of tracks: `index`, `prompt`, `model`, `duration`, `timestamp`, `file_exists`, `status` |
| `mc cloud key list` | Array: `provider`, `stored` (key values are never shown) |
| `mc cloud ping` | Array: `provider`, `status` (`reachable`, `unreachable` or `no_key`), `model`, `latency_s`, `error` |
| `mc cloud smoke` | Object: `results`, `summary_path` |
| `mc studio doctor`, `mc studio trace` | Array of checks or trace events |
| `mc studio plan` | The parsed plan |
| `mc studio build`, `mc studio revise` | Object: the build summary and result fields |

Every other command (`play`, `mood`, every `radio` and `ai model` subcommand, `ai play/replay/remove`, `history play`, `yt play/remove/clear`, `cloud key set/get/delete`) rejects `--format json` with exit code `2` before it does anything or writes to stdout:

```text
$ mc --format json mood
Usage: mc mood [OPTIONS] [MOOD_NAME]
Try 'mc mood --help' for help.

Error: 'mc mood' does not support --format json; use --format text.
```

**Tab-separated records.** On a pipe, commands that produce structured results write one record per line, with fields separated by a tab and no header row. Field order is fixed, but JSON is the better contract when you need field names. Inside a field:

- a backslash is written `\\`, a tab `\t`, a newline `\n`, a carriage return `\r`, and other control characters `\xNN`, so a record never spans two lines;
- a character the stdout encoding cannot write (such as CJK on a Windows pipe, which uses the ANSI code page, for example cp1252) is written as a `\xNN`, `\uXXXX` or `\UXXXXXXXX` escape instead of failing; set `PYTHONUTF8=1` to get the characters themselves;
- `true`/`false` are booleans, and an empty field is a missing value (`null` in JSON);
- lists and objects are written as JSON text.

| Command on a pipe | Records |
|---|---|
| `mc`, `mc status` | `key<TAB>value`: `state`, `title`, `artist`, `source_type`, `source`, `volume`, `mood`, `time_period`, `day_type`, `auto_play` |
| `mc config` | `group.key<TAB>value`, e.g. `configuration.config_file<TAB>/home/me/.config/music-cli/config.toml` |
| `mc history`, `mc yt`, `mc ai list`, `mc ai model`, `mc cloud ping`, `mc cloud key list`, `mc cloud smoke`, `mc studio doctor`, `mc studio trace` | One record per entry |
| `mc ai play`, `mc studio build`, `mc studio revise` | `key<TAB>value` summary |
| `mc vol` | The bare number, e.g. `80` |
| `mc stop`, `pause`, `resume`, `next` | One confirmation line, e.g. `⏸ Paused: Groove Salad [radio]` (use JSON to parse it) |
| `mc radio list`, `mc mood`, `mc daemon` | Text for people: one full station name per line under its category, the mood list, a daemon status line (use JSON for `daemon`, or read `radios.txt` for stations) |

Note that the JSON and piped status differ in shape: JSON nests `track` and `context`, and the pipe flattens them into `title`, `artist`, `source_type`, `source`, `time_period` and `day_type`.

```bash
# What is playing?
mc --format json status | jq -r '.track.title // "nothing playing"'

# The volume, without parsing a meter
mc vol | cat                                    # 80
mc status | awk -F'\t' '$1 == "volume" {print $2}'

# Where is the config file?
mc config | awk -F'\t' '$1 == "configuration.config_file" {print $2}'

# Exit code 1 when any provider is unreachable or has no stored key
mc --format json cloud ping > ping.json || echo "a provider is not ready"
```

**Migrating scripts that parsed the old display strings.** The redesign changed the text that people see, and a script that matched it with `grep` or `sed` will break. Switch to `--format json` (or the piped records above) instead of matching the new text, which is not a stable interface.

| Command | Old display string | Now |
|---|---|---|
| `mc status` | `Status: ▶ playing`, `Track: <title> [<type>]`, `Volume: 80%`, `Mood: …`, `Context: …`, then a quote, `Version: …` and `GitHub: …` | Dashboard panel. Use `.state`, `.track.title`, `.track.source_type`, `.volume` from JSON, or the `state`/`title`/`volume` records. The quote needs `--quote`; the version is `mc --version` |
| `mc vol` | `Volume: 80%` (and 80% when the daemon reported no volume) | A meter on a terminal, the bare number on a pipe, `{"volume": N}` in JSON. No invented 80% |
| `mc stop/pause/resume/next` | `⏹ Stopped`, `⏸ Paused`, `▶ Resumed`, `⏭ Skipped to next track` | `⏸ Paused: <title> [<type>]` when the track is known; `{action, status, track}` in JSON. A failure the daemon reports (e.g. `mc next` without auto-play) now exits `1` instead of `0`; an unreachable daemon already exited `1` and still does |
| `mc config` | `Configuration files:` then `  Config:        <path>` lines | Grouped panels; `group.key<TAB>path` on a pipe; nested object in JSON |
| `mc daemon status` | `Daemon is running (PID: N)` | Same line; `{action, result, pid}` in JSON |
| `mc history` | `Recent playback history:` then `  1. [<time>] <title> (<type>)` | Table on a terminal, one record per entry on a pipe, array in JSON |
| `mc yt` | `YouTube replay history:` then `  1. <title> (<m:ss>)` and `Total: …` | Same as `mc history`, plus the cache total on a terminal |
| `mc ai list` | `AI-generated tracks:` then `  1. [<time>] <prompt> (<N>s) [<model>]` | Table with the full prompt; records or JSON with `index`, `prompt`, `model`, `duration`, `timestamp`, `file_exists`, `status` |
| `mc ai play` | `composing...` on stdout, then `Playing: …`, `Model: …`, `Prompt: <first 60 chars>` | Elapsed time on stderr only; a result panel with the full prompt, `key<TAB>value` on a pipe |
| `mc radio list` | Columns of names cut at 19 characters, `Total: N station(s)` | Every full name with its number; on a pipe one name per line by category. Read `radios.txt` (`name\|url`) for data |
| `mc cloud key list` | `Stored cloud API keys:` then `  - gmi` | Every supported provider with a stored flag (`gmi<TAB>true`); JSON `provider`, `stored` |
| `mc cloud ping` | `gmi: reachable (<model>, 0.42s)` on stdout, `gmi: unreachable (<error>)` on stderr | One record per provider on stdout: `provider`, `status`, `model`, `latency_s`, `error` (`latency_s` is empty/`null` without a key). Exit `1` on any failure, as before |
| `mc studio doctor` | `OK: <check>: <message>` (also `WARN: …`, `FAIL: …`) on stdout, with `  fix: <hint>` on stderr for non-OK checks | One record per check on stdout: `check`, `status` (`ok`/`warn`/`fail`), `message`, `fix`. The status is now lowercase. Exit `1` on any failed check, as before |
| `mc studio trace` | Payload hashes cut to 12 characters | Full hashes; one record per event: `ts`, `step`, `model`, `node_id`, `latency_ms`, `payload_hash`, then any extra fields |
| Errors | `Error: <message>` on stderr, exit `1` | Same text on a pipe. Invalid input (an out-of-range number, an unknown model) now exits `2` |

Command names, hidden aliases, playback behaviour and confirmation prompts did not change.

</details>

<details>
<summary><strong>Colour, Symbols &amp; Layout</strong></summary>

**Colour.** `mc` decides the colour level for stdout and stderr separately. The first rule that applies wins:

1. `--no-color` → no colour
2. `NO_COLOR` set to any non-empty value ([no-color.org](https://no-color.org)) → no colour
3. `FORCE_COLOR`: `0`, `false`, `no` or `off` → no colour; `1`, `2` or `3` → 16 colours, 256 colours or truecolor
4. `no_color = true` saved in `config.toml` (see **Saved display preferences**) → no colour
5. `TERM=dumb` → no colour
6. The stream is not a terminal (a pipe or a file) → no colour
7. Otherwise detected: `COLORTERM=truecolor` or `24bit` (or Windows Terminal) → truecolor; a `TERM` containing `256color` → 256 colours; anything else → 16 colours

**Symbols.** Panels, meters and status badges use Unicode when the stream's encoding can show it. `--no-color` and `NO_COLOR` also switch to ASCII, and so does a saved `no_color = true` unless `FORCE_COLOR` is set. `FORCE_COLOR=0`, `TERM=dumb` and pipes keep Unicode.

| Unicode | ASCII |
|---|---|
| `▶` `⏸` `⏹` `⏭` | `[playing]` `[paused]` `[stopped]` `[skip]` (`[resumed]` for `mc resume`) |
| `✓` `✗` `⚠` | `ok` `x` `[warning]` |
| `→` `•` | `->` `*` |
| Meter `████░░░░` | `####----` |
| Rounded frame `╭─┤ Title ├─╮` | ASCII frame |

**Theme.** The theme sets the colours of titles, frames, meters, warnings and errors. `default` is the standard palette. `mono` keeps bold and dim text but drops every colour, including the meter gradient, for terminals whose colours clash with it. The theme only applies when colour is on: it never adds colour, never changes the symbols, and never changes JSON or piped output. `--no-color` and `NO_COLOR` still turn colour off whatever the theme.

**Saved display preferences.** To keep a display setting between runs, set it in the `[display]` table of `~/.config/music-cli/config.toml`:

```toml
[display]
format = "text"    # "text" or "json": the output format when --format is not given
no_color = false   # true: no colour and ASCII symbols, as with --no-color
theme = "default"  # "default" or "mono" (see Theme)
```

A missing table or key means the default shown, so an existing `config.toml` keeps working unchanged, and an invalid value is ignored with a warning. The command line always wins: `--format text` overrides a saved `json`, and `--no-color` applies even when `no_color = false`. `NO_COLOR` and `FORCE_COLOR` also override a saved `no_color`. A saved `format = "json"` applies only to commands that support JSON; other commands print text instead of failing, while an explicit `--format json` on them still exits `2`.

**Environment overrides.** `MC_FORMAT` (`text` or `json`) and `MC_THEME` (`default` or `mono`) override the saved `format` and `theme` for one run or one shell session without changing `config.toml`. Values are case-insensitive; an empty value counts as unset, and an invalid one prints a warning on stderr and is ignored. The order is the command line, then the environment, then `config.toml`, then the default: `--format` beats `MC_FORMAT`, which beats a saved `format`. There is no `--theme` option, so `MC_THEME` beats a saved `theme`. A `json` format from `MC_FORMAT` behaves like a saved one: commands without JSON support print text, so `MC_FORMAT=json mc play` still plays.

```bash
MC_FORMAT=json mc status | jq -r '.track.title // "nothing playing"'   # this run only
export MC_THEME=mono   # no colours for this shell session
```

**Width.** The layout width is a positive `COLUMNS`, else the terminal size, else 80, and never below 20. Help is wrapped to the width, up to 80 columns. When a help description would be narrower than 20 characters, it moves under its command or option.

**Responsive layouts.** Panels and tables lay themselves out for the width:

- **60 columns and wider:** a table keeps the most important columns that fit and names the others in a `Hidden at this width: …` line under it.
- **Below 60 columns:** a table that does not fit becomes stacked records, one block per row, with every field kept.
- **Below 30 columns:** panels drop their frames.

Widths are counted in display cells, so a CJK character counts as two. Long values (titles, URLs, prompts, paths) wrap onto the next line and are never cut. Station names, titles and other user text are printed literally, with control characters shown as escapes such as `\x1b`.

```text
$ COLUMNS=40 mc status
╭─┤ Now playing ├──────────────────────╮
│ ▶ Playing                            │
│ Groove Salad                         │
│ by SomaFM                            │
│                                      │
│ Volume ███████████████████░░░░░  80% │
│ Source                         radio │
│ From                                 │
│   https://ice1.somafm.com/groovesala │
│   d-128-mp3                          │
│ Mood                           focus │
│ Context            morning / weekday │
│ Auto-play                        off │
╰──────────────────────────────────────╯

$ COLUMNS=28 NO_COLOR=1 mc status
Now playing
[playing]
Groove Salad
by SomaFM

Volume #############---  80%
Source                 radio
From
  https://ice1.somafm.com/gr
  oovesalad-128-mp3
Mood                   focus
Context    morning / weekday
Auto-play                off
```

Width and colour change only the terminal view. Piped records and JSON are the same at every width and with every colour setting.

</details>

---

## Requirements

- Python 3.12+ (`pyproject.toml:10`)
- FFmpeg
- **Supported Platforms**: Linux, macOS, Windows 10+

## Contributors

Thanks to all contributors who have helped improve music-cli!

| Contributor | PR | Contribution |
|-------------|-----|--------------|
| [kylephillipsau](https://github.com/kylephillipsau) | [#5](https://github.com/luongnv89/music-cli/pull/5) | Improved YouTube livestream playback for radio stations by piping yt-dlp to ffplay for reliable HLS buffering and reconnections |

## Acknowledgements

music-cli is built with these excellent open-source libraries:

| Library | Maintainer | Purpose |
|---------|------------|---------|
| [Click](https://github.com/pallets/click) | [Pallets](https://github.com/pallets) | CLI framework for building commands and argument parsing |
| [tomli-w](https://github.com/hukkin/tomli-w) | [hukkin](https://github.com/hukkin) | TOML writer for saving configuration files |
| [PyTorch](https://github.com/pytorch/pytorch) | [PyTorch Team](https://github.com/pytorch) | Deep learning framework powering AI music generation |
| [Transformers](https://github.com/huggingface/transformers) | [Hugging Face](https://github.com/huggingface) | Pre-trained models for MusicGen and Bark |
| [Diffusers](https://github.com/huggingface/diffusers) | [Hugging Face](https://github.com/huggingface) | Diffusion models for AudioLDM audio generation |
| [SciPy](https://github.com/scipy/scipy) | [SciPy Community](https://github.com/scipy) | Scientific computing for audio signal processing |
| [tqdm](https://github.com/tqdm/tqdm) | [tqdm developers](https://github.com/tqdm) | Progress bars for model downloads and generation |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | [yt-dlp Team](https://github.com/yt-dlp) | YouTube audio extraction and streaming |

## License

MIT
