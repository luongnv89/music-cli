"""Configuration and mood commands."""

import sys
from pathlib import Path
from typing import Any

import click

from ..client import PlayRequest
from ..config import get_config
from ..platform import get_path_provider, is_windows
from . import runtime
from .app import main
from .common import icon, supports_json

# (JSON key, label) per group, in display order.
CONFIG_GROUPS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "configuration": (
        "Configuration",
        [("config_dir", "Directory"), ("config_file", "Config"), ("radios_file", "Radios")],
    ),
    "library": (
        "Library",
        [
            ("music_dir", "Local music"),
            ("history_file", "History"),
            ("ai_tracks_file", "AI tracks"),
            ("ai_music_dir", "AI music"),
            ("youtube_cache_dir", "YouTube cache"),
            ("youtube_cache_file", "YouTube index"),
        ],
    ),
    "runtime": (
        "Runtime",
        [
            ("ipc_address", "IPC address"),
            ("pid_file", "PID file"),
            ("daemon_log", "Daemon log"),
            ("auth_token_file", "Auth token"),
        ],
    ),
}


def config_paths(config: Any) -> dict[str, dict[str, str]]:
    """The paths music-cli actually uses, grouped as in CONFIG_GROUPS."""
    from ..platform.ipc import DEFAULT_TCP_HOST, DEFAULT_TCP_PORT
    from ..sources.local import LocalSource

    if is_windows():  # the daemon listens on TCP; socket_path is display-only there
        ipc_address = f"tcp://{DEFAULT_TCP_HOST}:{DEFAULT_TCP_PORT}"
    else:
        ipc_address = str(config.socket_path)
    paths: dict[str, Path | str] = {
        "config_dir": config.config_dir,
        "config_file": config.config_file,
        "radios_file": config.radios_file,
        "music_dir": LocalSource().music_dir,  # the daemon's library root
        "history_file": config.history_file,
        "ai_tracks_file": config.ai_tracks_file,
        "ai_music_dir": config.ai_music_dir,
        "youtube_cache_dir": config.youtube_cache_dir,
        "youtube_cache_file": config.youtube_cache_file,
        "ipc_address": ipc_address,
        "pid_file": config.pid_file,
        "daemon_log": get_path_provider().get_daemon_log_file(config.config_dir),
        "auth_token_file": config.auth_token_file,
    }
    return {
        group: {key: str(paths[key]) for key, _ in fields}
        for group, (_, fields) in CONFIG_GROUPS.items()
    }


def _fold(text: str, width: int) -> list[str]:
    """Cut *text* into chunks of at most *width* cells, keeping every character.

    A character wider than *width* gets a chunk of its own. Built on cell_len
    alone so the result does not depend on rich's chop_cells signature.
    """
    from rich.cells import cell_len

    chunks: list[str] = []
    current = ""
    for char in text:
        if current and cell_len(current + char) > width:
            chunks.append(current)
            current = ""
        current += char
    if current or not chunks:
        chunks.append(current)
    return chunks


class _PathRows:
    """Label and path rows like render.KeyValues, folding paths by character.

    A path too wide for its row goes under its label, cut every width cells
    rather than at spaces, so a wrapped path keeps every character in place.
    """

    def __init__(self, pairs: list[tuple[str, str]]):
        self.pairs = pairs

    def __rich_console__(self, console: Any, options: Any) -> Any:
        from rich.cells import cell_len
        from rich.text import Text

        from .render import escape_control, literal

        width = options.max_width
        for label, value in self.pairs:
            key = literal(label, "hint")
            path = escape_control(value)
            spare = width - key.cell_len - cell_len(path)
            if spare >= 2:
                yield Text.assemble(key, " " * spare, path, no_wrap=True)
                continue
            yield key
            for chunk in _fold(path, max(1, width - 2)):
                yield Text("  " + chunk, no_wrap=True)


@supports_json
@main.command("config")
def show_config():
    """Show configuration, library and runtime paths."""
    from .output import emit_json, is_json, plain_field
    from .render import Panel
    from .style import get_caps, make_console

    groups = config_paths(get_config())
    if is_json():
        emit_json(groups)
        return
    if not get_caps().is_tty:
        for group, values in groups.items():
            for key, value in values.items():
                click.echo(f"{group}.{key}\t{plain_field(value)}", color=False)
        return
    console = make_console()
    for group, (title, fields) in CONFIG_GROUPS.items():
        pairs = [(label, groups[group][key]) for key, label in fields]
        console.print(Panel(_PathRows(pairs), title, category="system"))


@main.command("mood")
@click.argument("mood_name", required=False, default=None)
def list_moods(mood_name):
    """List available moods, or play a mood directly.

    \b
    Examples:
      mc mood              # List all moods
      mc mood focus        # Start focus-mood radio
    """
    if mood_name is not None:
        # Play mood-based radio directly
        client = runtime.ensure_daemon()
        try:
            response = client.play(PlayRequest(mode="radio", mood=mood_name))
            if "error" in response:
                click.echo(f"Error: {response['error']}", err=True)
                sys.exit(1)
            track = response.get("track", {})
            title = track.get("title", track.get("source", "Unknown"))
            click.echo(f"{icon(chr(0x25B6))} Playing mood '{mood_name}': {title}")
        except ConnectionError as e:
            click.echo(f"Error: {e}", err=True)
            sys.exit(1)
        return

    from ..context.mood import MoodContext

    click.echo("Available moods:")
    for mood in MoodContext.get_all_moods():
        click.echo(f"  - {mood}")
    click.echo("\nPlay directly: mc mood <mood>")
    click.echo("Or use with: mc play --mood <mood>")
