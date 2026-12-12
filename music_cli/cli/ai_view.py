"""AI track records, generation progress and completion panels (#195).

``mc ai list`` shows every generated track with its selection number, full
prompt, model, duration, creation time and whether its audio is ready or
missing. A terminal gets a table that wraps or stacks to fit and never cuts a
value; a pipe gets one tab-separated record per track and ``--format json``
an array of records (see output.py).

Generation can take minutes, so ``mc ai play`` and a regenerating
``mc ai replay`` wrap the daemon call in :func:`generation_progress`: after a
short delay an interactive stderr shows the elapsed time, and the line is
erased when the call returns, fails or is interrupted. The result the daemon
reports is then written by :func:`emit_completion` as a panel on a terminal or
``key<TAB>value`` records on a pipe.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import TYPE_CHECKING, Any

import click

from .history import format_played
from .youtube import format_duration

if TYPE_CHECKING:
    from rich.console import RenderableType

EMPTY_MESSAGE = "No AI-generated tracks yet."
EMPTY_ACTIONS = (("mc ai play", "(generate one)"),)
LIST_ACTIONS = (
    ("mc ai replay <number>", "(play again; offers to regenerate missing audio)"),
    ("mc ai remove <number>", "(delete a track)"),
)
LONGER_TIP = ("mc ai play -d 30", "(for longer tracks, use -d)")
RECORD_KEYS = ("index", "prompt", "model", "duration", "timestamp", "file_exists", "status")
COMPLETION_KEYS = ("status", "index", "prompt", "model", "duration", "file")
INTERRUPTED = "Interrupted. The daemon may still finish this generation; check with: mc ai list"

# Tests replace this to drive the progress line with a fake clock and console.
progress_factory: Callable[[str], AbstractContextManager[Any]] | None = None


def _seconds(value: Any) -> int | float | None:
    """A finite, non-negative number, or None; JSON has no NaN or infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        finite = math.isfinite(value)
    except OverflowError:  # an int too large for a float
        return None
    return value if finite and value >= 0 else None


def _text(value: Any) -> str | None:
    """*value* as a string, or None when it is absent or blank."""
    if value is None:
        return None
    text = str(value)
    return text if text.strip() else None


def ai_record(track: Mapping[str, Any]) -> dict[str, Any]:
    """One AI track as a record: the full prompt, its model, duration and state.

    ``status`` is "ready" unless the daemon reports ``file_exists`` false,
    then "missing"; a daemon that does not say is taken to have the file.
    """
    file_exists = track.get("file_exists", True) is not False
    return {
        "index": track.get("index"),
        "prompt": track.get("prompt"),
        "model": _text(track.get("model")),
        "duration": _seconds(track.get("duration")),
        "timestamp": track.get("timestamp"),
        "file_exists": file_exists,
        "status": "ready" if file_exists else "missing",
    }


def build_ai_list(records: Sequence[Mapping[str, Any]]) -> RenderableType:
    """The terminal AI track list; every field of every record stays visible."""
    from rich.console import Group
    from rich.text import Text

    from .render import ActionLine, Column, DataTable, empty_state, literal

    if not records:
        return empty_state(EMPTY_MESSAGE, EMPTY_ACTIONS)
    columns = [
        Column("#", justify="right"),
        Column("Prompt"),
        Column("Model"),
        Column("Duration", justify="right"),
        Column("Created"),
        Column("Status"),
    ]
    rows = [
        [
            record.get("index"),
            record.get("prompt") or "Unknown",
            record.get("model") or "unknown",
            format_duration(record.get("duration")),
            format_played(record.get("timestamp")),
            record.get("status"),
        ]
        for record in records
    ]
    return Group(
        literal("AI-generated tracks", "title"),
        DataTable(columns, rows, title_columns=(0, 1)),
        Text(),
        literal(f"Total: {len(rows)} track(s)", "hint"),
        ActionLine(LIST_ACTIONS),
    )


def emit_ai_list(tracks: Sequence[Mapping[str, Any]]) -> None:
    """Write the AI tracks as JSON, plain records or the terminal table."""
    from .output import echo_err, emit_list, is_json
    from .style import get_caps, make_console

    records = [ai_record(track) for track in tracks]
    if is_json() or not get_caps().is_tty:
        emit_list(records)
        if not records and not is_json():
            echo_err(f"{EMPTY_MESSAGE} Generate one with: mc ai play")
        return
    make_console().print(build_ai_list(records))


@contextmanager
def generation_progress(label: str) -> Iterator[None]:
    """Show *label* and the elapsed time on interactive stderr while the block runs.

    Nothing appears for a quick call or off a terminal. The line is erased
    before an error or interruption propagates; an interruption also says
    that the daemon may still finish the track.
    """
    from .progress import DelayedProgress

    factory = progress_factory or DelayedProgress
    try:
        with factory(label):
            yield
    except KeyboardInterrupt:
        click.echo(INTERRUPTED, err=True)
        raise


def completion_record(
    response: Mapping[str, Any], *, index: int | None = None, prompt: str | None = None
) -> dict[str, Any]:
    """What the daemon reports it generated or played, prompt in full.

    The prompt comes from the response or the track metadata, never from the
    track title, which the daemon shortens; *prompt* is the last resort.
    """
    track = response.get("track")
    track = track if isinstance(track, Mapping) else {}
    metadata = track.get("metadata")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    duration = _seconds(metadata.get("duration"))
    return {
        "status": _text(response.get("status")) or "playing",
        "index": index,
        "prompt": _text(response.get("prompt")) or _text(metadata.get("prompt")) or prompt,
        "model": _text(metadata.get("model")),
        "duration": duration if duration is not None else _seconds(track.get("duration")),
        "file": _text(track.get("source")),
    }


def build_completion(
    record: Mapping[str, Any], title: str, tip: tuple[str, str] | None = None
) -> RenderableType:
    """The terminal completion panel for a :func:`completion_record`."""
    from rich.console import Group

    from .render import ActionLine, KeyValues, Panel

    pairs: list[tuple[str, Any]] = []
    if record.get("index") is not None:
        pairs.append(("Track", f"#{record['index']}"))
    pairs.append(("Prompt", record.get("prompt") or "Unknown"))
    # A plain replay's metadata carries no model; leave the row out then.
    if record.get("model"):
        pairs.append(("Model", record["model"]))
    pairs.append(("Duration", format_duration(record.get("duration"))))
    if record.get("file"):
        pairs.append(("File", record["file"]))
    parts: list[RenderableType] = [Panel(KeyValues(pairs), title, category="playback")]
    if tip is not None:
        parts.append(ActionLine([tip]))
    return Group(*parts)


def emit_completion(
    response: Mapping[str, Any],
    title: str,
    *,
    index: int | None = None,
    prompt: str | None = None,
    tip: tuple[str, str] | None = None,
) -> None:
    """Write the real result: a panel on a terminal, key records on a pipe.

    On a pipe the optional *tip* goes to stderr, so stdout holds only records.
    """
    from .output import echo_err, plain_field
    from .style import get_caps, make_console

    record = completion_record(response, index=index, prompt=prompt)
    if not get_caps().is_tty:
        for key in COMPLETION_KEYS:
            if key != "index" or record[key] is not None:
                click.echo(f"{key}\t{plain_field(record[key])}", color=False)
        if tip is not None:
            echo_err(f"Tip: {tip[0]} {tip[1]}".rstrip())
        return
    make_console().print(build_completion(record, title, tip))
