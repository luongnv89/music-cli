"""YouTube cache/history commands.

``mc yt`` lists every YouTube track played, with its selection number, full
title, duration (h:mm:ss, or "unknown") and whether the audio is cached for
offline replay or will stream again. A terminal gets a table that wraps or
stacks to fit; a pipe gets one tab-separated record per track and
``--format json`` an array of records (see output.py). Removal and clear
keep their confirmations; their context lines and prompts go to stderr.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import click

from . import runtime
from .app import main
from .common import AliasedGroup, icon, supports_json
from .history import format_played

if TYPE_CHECKING:
    from rich.console import RenderableType

EMPTY_MESSAGE = "No YouTube history yet."
EMPTY_ACTIONS = (("mc play 'https://youtube.com/watch?v=...'", "(play a YouTube URL to add it)"),)
LIST_ACTIONS = (
    ("mc yt play <number>", "(replay a track)"),
    ("mc yt remove <number>", "(remove one)"),
)
LIST_HINT = "List entries with: mc yt list"
RECORD_KEYS = (
    "index",
    "title",
    "artist",
    "duration",
    "file_exists",
    "file_size_mb",
    "timestamp",
    "url",
    "video_id",
)


def _number(value: Any) -> int | float | None:
    """A finite, non-negative number, or None; JSON has no NaN or infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        finite = math.isfinite(value)
    except OverflowError:  # an int too large for a float
        return None
    return value if finite and value >= 0 else None


def youtube_record(track: Mapping[str, Any]) -> dict[str, Any]:
    """One cached-track entry as a record; an unknown duration is null, 0 stays 0."""
    record = {key: track.get(key) for key in RECORD_KEYS}
    record["duration"] = _number(track.get("duration"))
    record["file_size_mb"] = _number(track.get("file_size_mb"))
    record["file_exists"] = bool(track.get("file_exists"))
    return record


def format_duration(seconds: Any) -> str:
    """Seconds as "m:ss", or "h:mm:ss" from an hour up; "unknown" when not known."""
    value = _number(seconds)
    if value is None:
        return "unknown"
    hours, rest = divmod(int(value), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def cache_label(record: Mapping[str, Any]) -> str:
    """Whether the audio replays offline ("cached") or streams again."""
    if not record.get("file_exists"):
        return "not cached (will stream)"
    size = _number(record.get("file_size_mb"))
    return f"cached ({size:.1f} MB)" if size else "cached"


def _stats_line(stats: Mapping[str, Any], count: int) -> str:
    line = f"Total: {count} track(s)"
    size = _number(stats.get("total_size_mb"))
    limit = _number(stats.get("max_size_gb"))
    if size is not None and limit:
        usage = _number(stats.get("usage_percent")) or 0
        line += f", cache {size:.1f} MB of {limit:g} GB ({usage:.0f}%)"
    return line


def build_youtube_list(
    records: Sequence[Mapping[str, Any]], stats: Mapping[str, Any] | None = None
) -> RenderableType:
    """The terminal YouTube list: number, full title, duration and cache state."""
    from rich.console import Group
    from rich.text import Text

    from .render import ActionLine, Column, DataTable, empty_state, literal

    if not records:
        return empty_state(EMPTY_MESSAGE, EMPTY_ACTIONS)
    columns = [
        Column("#", justify="right"),
        Column("Title"),
        Column("Duration", justify="right"),
        Column("Cache"),
        Column("Played"),
        Column("Artist", priority=1),
        Column("URL", priority=2),
    ]
    rows = [
        [
            record.get("index"),
            record.get("title") or "Unknown",
            format_duration(record.get("duration")),
            cache_label(record),
            format_played(record.get("timestamp")),
            record.get("artist") or "",
            record.get("url") or "",
        ]
        for record in records
    ]
    count = (stats or {}).get("count")
    return Group(
        literal("YouTube replay history", "title"),
        DataTable(columns, rows, title_columns=(0, 1)),
        Text(),
        literal(_stats_line(stats or {}, count if isinstance(count, int) else len(rows)), "hint"),
        ActionLine(LIST_ACTIONS),
    )


def emit_youtube_list(response: Mapping[str, Any]) -> None:
    """Write the YouTube list as JSON, plain records or the terminal table."""
    from .output import echo_err, emit_list, is_json
    from .style import get_caps, make_console

    records = [youtube_record(track) for track in response.get("tracks") or []]
    if is_json() or not get_caps().is_tty:
        emit_list(records)
        if not records and not is_json():
            echo_err(f"{EMPTY_MESSAGE} Play a YouTube URL to add it: {EMPTY_ACTIONS[0][0]}")
        return
    make_console().print(build_youtube_list(records, response.get("stats") or {}))


@supports_json
@main.group("yt", cls=AliasedGroup, invoke_without_command=True)
@click.pass_context
def youtube_group(ctx):
    """Manage cached YouTube audio for offline playback.

    \b
    Commands:
      list          - Show all cached YouTube tracks (default)
      play <number> - Play a cached track by number (offline)
      remove <num>  - Remove a cached track
      clear         - Clear all cached tracks

    \b
    Examples:
      mc yt              # List cached tracks
      mc yt list         # List cached tracks
      mc yt play 3       # Play cached track #3
      mc yt remove 1     # Remove track #1
      mc yt clear        # Clear entire cache
    """
    if ctx.invoked_subcommand is None:
        ctx.invoke(youtube_cached)


@supports_json
@youtube_group.command("list")
def youtube_cached():
    """List cached YouTube tracks (the default)."""
    from .output import fail

    client = runtime.ensure_daemon()

    try:
        response = client.youtube_cached()

        if "error" in response:
            fail(response["error"])

        emit_youtube_list(response)

    except ConnectionError as e:
        fail(e)


@youtube_group.command("play")
@click.argument("number", type=int)
def youtube_play(number):
    """Play cached YouTube track NUMBER offline."""
    from .output import fail, usage_error

    client = runtime.ensure_daemon()

    try:
        cached_response = client.youtube_cached()
        if "error" in cached_response:
            fail(cached_response["error"])
        tracks = cached_response.get("tracks", [])
        if not any(t.get("index") == number for t in tracks):
            if not tracks:
                fail(EMPTY_MESSAGE, f"Play a YouTube URL to add it: {EMPTY_ACTIONS[0][0]}")
            usage_error(f"Invalid number. Choose between 1 and {len(tracks)}.", LIST_HINT)

        response = client.youtube_play(number)

        if "error" in response:
            fail(response["error"])

        track = response.get("track") or {}
        title = track.get("title") or "Unknown"
        click.echo(f"{icon(chr(0x25B6))} Playing: {title}")

    except ConnectionError as e:
        fail(e)


@youtube_group.command("remove")
@click.argument("number", type=int)
def youtube_remove(number):
    """Remove cached YouTube track NUMBER, after confirmation."""
    from .output import confirm_err, fail, usage_error

    client = runtime.ensure_daemon()

    try:
        cached_response = client.youtube_cached()
        if "error" in cached_response:
            fail(cached_response["error"])
        tracks = cached_response.get("tracks", [])
        track = next((t for t in tracks if t.get("index") == number), None)

        if not track:
            if not tracks:
                fail("No YouTube history to remove.")
            usage_error(f"Invalid number. Choose between 1 and {len(tracks)}.", LIST_HINT)

        title = track.get("title") or "Unknown"
        click.echo(f"Track #{number}: {title}", err=True)

        if not confirm_err("Remove this entry?", default=False):
            click.echo("Cancelled.", err=True)
            return

        response = client.youtube_remove(number)

        if "error" in response:
            fail(response["error"])

        click.echo(f"Removed: {response.get('title', 'Unknown')}")

    except ConnectionError as e:
        fail(e)


@youtube_group.command("clear")
def youtube_clear():
    """Clear every cached YouTube track, after confirmation."""
    from .output import confirm_err, fail

    client = runtime.ensure_daemon()

    try:
        cached_response = client.youtube_cached()
        if "error" in cached_response:
            fail(cached_response["error"])
        stats = cached_response.get("stats", {})
        count = stats.get("count", 0)

        if count == 0:
            click.echo("History is already empty.")
            return

        click.echo(f"This will remove {count} YouTube history entry(s).", err=True)

        if not confirm_err("Clear entire YouTube history?", default=False):
            click.echo("Cancelled.", err=True)
            return

        response = client.youtube_clear()

        if "error" in response:
            fail(response["error"])

        removed = response.get("removed_count", 0)
        click.echo(f"Cleared {removed} entry(s).")

    except ConnectionError as e:
        fail(e)
