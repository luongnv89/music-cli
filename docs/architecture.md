# Architecture

music-cli uses a daemon-based architecture for persistent background playback with CLI control.

## System Overview

```mermaid
graph TB
    subgraph "User Interface"
        CLI[music-cli CLI]
    end

    subgraph "Daemon Process"
        D[MusicDaemon]
        P[FFplayPlayer]
        H[History]
    end

    subgraph "Music Sources"
        L[LocalSource]
        R[RadioSource]
        AI[AIGenerator]
    end

    subgraph "Context Engine"
        T[TemporalContext]
        M[MoodContext]
    end

    subgraph "External"
        FF[ffplay]
        RS[Radio Streams]
        MG[MusicGen Model]
    end

    CLI -->|IPC| D
    D --> P
    D --> H
    D --> L
    D --> R
    D --> AI
    D --> T
    D --> M
    P --> FF
    R --> RS
    AI -.->|Optional| MG
```

## Component Architecture

### Core Components

| Component | Module | Responsibility |
|-----------|--------|----------------|
| CLI | `cli/` | User commands (one module per command group), daemon lifecycle in `cli/runtime.py`; shared terminal theme and rendering in `cli/style.py`, `cli/render.py`, `cli/output.py` (`--format` text/JSON/piped records) and `cli/progress.py` |
| Client | `client.py` | IPC communication with daemon |
| Daemon | `daemon.py` | Background process, command routing |
| Player | `player/` | Audio playback via ffplay |
| Sources | `sources/` | Music content providers |
| Context | `context/` | Smart music selection |
| History | `history.py` | Playback logging |
| Config | `config.py` | Settings management |
| Platform | `platform/` | Cross-platform abstractions |
| Cloud | `cloud/` | Async GMI Cloud / OpenRouter adapters, OS-keyring key storage (`cloud/secrets.py`), on-disk result cache |
| Studio | `studio/` | `mc studio` pipeline: M3 director, project dependency graph, build/revise service, trace, doctor |

### Daemon Architecture

```mermaid
sequenceDiagram
    participant User
    participant CLI
    participant Socket
    participant Daemon
    participant Player
    participant Source

    User->>CLI: mc play -M focus
    CLI->>CLI: ensure_daemon()
    CLI->>Socket: connect()
    CLI->>Socket: {"command": "play", "args": {...}}
    Socket->>Daemon: handle_client()
    Daemon->>Source: get_mood_station("focus")
    Source-->>Daemon: TrackInfo
    Daemon->>Player: play(track)
    Player->>Player: spawn ffplay
    Daemon->>Daemon: log_history()
    Daemon-->>Socket: {"status": "playing", "track": {...}}
    Socket-->>CLI: response
    CLI-->>User: Playing: Focus Radio
```

## Data Flow

### Playback Modes

```mermaid
flowchart LR
    subgraph Input
        CMD[Command]
    end

    subgraph Mode Selection
        LOCAL[Local Files]
        RADIO[Radio Streams]
        AI[AI Generation]
        CTX[Context-Aware]
        HIST[History Replay]
    end

    subgraph Processing
        SRC[Source Resolver]
        TRACK[TrackInfo]
    end

    subgraph Output
        PLAYER[FFplay]
        LOG[History Log]
    end

    CMD --> LOCAL & RADIO & AI & CTX & HIST
    LOCAL & RADIO & AI & CTX & HIST --> SRC
    SRC --> TRACK
    TRACK --> PLAYER
    TRACK --> LOG
```

### Context-Aware Selection

```mermaid
flowchart TD
    START[Play Request] --> MOOD{Mood Set?}
    MOOD -->|Yes| MOOD_MAP[Mood Radio Map]
    MOOD -->|No| TIME[Get Time Period]
    TIME --> TIME_MAP[Time Radio Map]
    MOOD_MAP --> TRACK[Select Track]
    TIME_MAP --> TRACK
    TRACK --> PLAY[Start Playback]
```

## IPC Protocol

Communication uses JSON over IPC (Unix sockets on Linux/macOS, TCP localhost
port 44556 on Windows — `music_cli/platform/ipc.py:25-27`):

### Request Format
```json
{
  "command": "play|stop|pause|resume|status|...",
  "args": {
    "mode": "local|radio|ai|context|history",
    "source": "path/url/name",
    "mood": "focus|happy|sad|...",
    "auto": true
  }
}
```

### Response Format
```json
{
  "status": "playing|paused|stopped",
  "track": {
    "source": "/path/or/url",
    "source_type": "local|radio|ai",
    "title": "Track Name"
  },
  "error": "Error message if failed"
}
```

## File Structure

**Linux/macOS:** `~/.config/music-cli/`
**Windows:** `%LOCALAPPDATA%\music-cli\`

```
<config-dir>/
├── config.toml      # User settings
├── daemon.log       # Daemon startup errors (stderr)
├── radios.txt       # Radio station URLs
├── history.jsonl    # Playback history
├── ai_tracks.json   # AI track metadata
├── ai_music/        # AI-generated audio files
├── music-cli.sock   # Unix socket (Linux/macOS only)
└── music-cli.pid    # Daemon PID (runtime)
```

File names come from the path providers: `music-cli.pid`
(`music_cli/platform/paths.py:57`), `daemon.log` (`paths.py:71`),
`ai_music/` (`paths.py:82`), `history.jsonl` (`paths.py:86`),
`youtube_cache/` (`paths.py:90`), `music-cli.sock` (`paths.py:120`),
plus `radios.txt`, `ai_tracks.json`, and `youtube_cache.json`
created by `music_cli/config.py`.

## Dependencies

### Required
- Python 3.12+ (`pyproject.toml:10`)
- FFmpeg (ffplay)
- click, tomli-w, rich >= 13 (`pyproject.toml:35-42`)

### Optional (AI Mode)
- PyTorch, transformers, diffusers >= 0.39.0, scipy, tqdm (`pyproject.toml:45-53`)
- MiniMax Music 3 uses the pinned `[minimax]` extra (`pyproject.toml:55-61`)
- YouTube streaming uses yt-dlp >= 2026.7.4 (`pyproject.toml:62-66`)
- Cloud studio (`mc cloud`, `mc studio`) uses the `[gmi]` extra: keyring >= 24, httpx >= 0.27 (`pyproject.toml:69-72`)

## Design Decisions

| Decision | Rationale |
|----------|-----------|
| Daemon + IPC | Persistent playback, fast command response |
| ffplay backend | Lightweight, supports streaming, widely available |
| JSON-lines history | Human-readable, easy to parse/grep |
| TOML config | Clean syntax, Python 3.11+ native support |
| Optional AI | Graceful degradation, large dependency (~5GB) |
| Platform abstraction | Clean cross-platform support without code duplication |

## Platform Support

music-cli supports Linux, macOS, and Windows 10+ through a platform abstraction layer:

| Feature | Linux/macOS | Windows |
|---------|-------------|---------|
| **IPC** | Unix sockets (`music_cli/platform/paths.py:111-120`) | TCP localhost, port 44556 (`music_cli/platform/ipc.py:25-27`) |
| **Pause/Resume** | SIGSTOP/SIGCONT signals | stdin 'p' command to ffplay |
| **Config Dir** | `~/.config/music-cli/`, honors `$XDG_CONFIG_HOME` (`music_cli/platform/paths.py:100-109`) | `%LOCALAPPDATA%\music-cli\` (`music_cli/platform/paths.py:130-140`) |
| **Daemon Spawn** | `start_new_session=True` | `CREATE_NEW_PROCESS_GROUP` |
| **PID Liveness** | `os.kill(pid, 0)` | `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` |
| **Shutdown** | SIGTERM signal | IPC shutdown command |

Pause/resume and PID-liveness behavior lives in
`music_cli/platform/player_control.py`; daemon spawn/shutdown in
`music_cli/cli/daemon_cmds.py`.

### Platform Module Structure

```
music_cli/platform/
├── __init__.py         # Platform detection, factory functions
├── ipc.py              # IPC server/client abstractions
├── paths.py            # Config directory providers
└── player_control.py   # Pause/resume controllers
```
