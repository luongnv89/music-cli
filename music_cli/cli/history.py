"""Playback history commands.

``mc history`` lists past plays with their selection number, full title,
source and time. A terminal gets a table that wraps or stacks to fit and
never cuts a value; a pipe gets one tab-separated record per entry and
``--format json`` an array of records (see output.py). Hints and empty-state
advice go to stderr off a terminal, so stdout holds only records.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

import click

from ..client import PlayRequest
from . import runtime
from .app import main
from .common import AliasedGroup, icon, supports_json

if TYPE_CHECKING:
    from rich.console import RenderableType

EMPTY_MESSAGE = "No playback history yet."
EMPTY_ACTIONS = (
    ("mc play", "(radio for the time of day)"),
    ("mc radio list", "(browse stations)"),
)
LIST_ACTIONS = (("mc history play <number>", "(replay an entry)"),)
LIST_HINT = "List entries with: mc history list"
RECORD_KEYS = ("index", "title", "artist", "source", "source_type", "timestamp", "mood", "context")


def history_record(entry: Mapping[str, Any]) -> dict[str, Any]:
    """One history entry as a record: the daemon's values, absent ones null."""
    return {key: entry.get(key) for key in RECORD_KEYS}


def display_title(record: Mapping[str, Any]) -> str:
    """The full title, else the full source, else "Unknown"."""
    return str(record.get("title") or record.get("source") or "Unknown")


def format_played(timestamp: Any) -> str:
    """An ISO timestamp as "YYYY-MM-DD HH:MM", as recorded (no time zone shift).

    A missing timestamp is "unknown"; one that does not parse is shown as is.
    """
    if not isinstance(timestamp, str) or not timestamp.strip():
        return "unknown"
    try:
        return datetime.fromisoformat(timestamp).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return timestamp


def build_history_list(records: Sequence[Mapping[str, Any]]) -> RenderableType:
    """The terminal history: number, full title, source and time for every entry."""
    from rich.console import Group
    from rich.text import Text

    from .render import ActionLine, Column, DataTable, empty_state, literal

    if not records:
        return empty_state(EMPTY_MESSAGE, EMPTY_ACTIONS)
    columns = [
        Column("#", justify="right"),
        Column("Title"),
        Column("Source"),
        Column("Played"),
        Column("Artist", priority=2),
        Column("Type", priority=1),
    ]
    rows = [
        [
            record.get("index"),
            display_title(record),
            record.get("source") or "",
            format_played(record.get("timestamp")),
            record.get("artist") or "",
            record.get("source_type") or "",
        ]
        for record in records
    ]
    return Group(
        literal("Recent playback history", "title"),
        DataTable(columns, rows, title_columns=(0, 1)),
        Text(),
        ActionLine(LIST_ACTIONS),
    )


def emit_history(entries: Sequence[Mapping[str, Any]]) -> None:
    """Write the history as JSON, plain records or the terminal table."""
    from .output import echo_err, emit_list, is_json
    from .style import get_caps, make_console

    records = [history_record(entry) for entry in entries]
    if is_json() or not get_caps().is_tty:
        emit_list(records)
        if not records and not is_json():
            echo_err(f"{EMPTY_MESSAGE} Start playing with: mc play")
        return
    make_console().print(build_history_list(records))


@supports_json
@main.group("history", cls=AliasedGroup, invoke_without_command=True)
@click.pass_context
def history_group(ctx):
    """Show and replay playback history.

    \b
    Commands:
      list          - Show recent history (default)
      play <number> - Replay an item by its history number

    \b
    Examples:
      mc history              # List recent history
      mc history list -n 5    # Show last 5 entries
      mc history play 3       # Replay history item #3
      mc h play 1             # Short alias
    """
    if ctx.invoked_subcommand is None:
        ctx.invoke(history_list)


@supports_json
@history_group.command("list")
@click.option("--limit", "-n", default=20, help="Number of entries to show")
def history_list(limit):
    """List recent playback history."""
    from .output import fail

    client = runtime.ensure_daemon()

    try:
        entries = client.list_history(limit=limit)
    except ConnectionError as e:
        fail(e)

    if isinstance(entries, dict):
        fail(entries["error"])
    emit_history(entries)


@history_group.command("play")
@click.argument("number", type=click.IntRange(min=1))
def history_play(number):
    """Replay an item from playback history by its number."""
    from .output import fail, usage_error

    client = runtime.ensure_daemon()

    try:
        # Fetch only up to NUMBER: a shorter list is the whole history.
        entries = client.list_history(limit=number)
        if isinstance(entries, dict):
            fail(entries["error"])
        if not entries:
            fail(EMPTY_MESSAGE, "Start playing with: mc play")
        if len(entries) < number:
            usage_error(f"Invalid number. Choose between 1 and {len(entries)}.", LIST_HINT)

        response = client.play(PlayRequest(mode="history", index=number))

        if "error" in response:
            fail(response["error"])

        track = response.get("track") or {}
        click.echo(f"{icon(chr(0x25B6))} Replaying: {display_title(track)}")

    except ConnectionError as e:
        fail(e)
