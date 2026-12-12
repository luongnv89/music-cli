"""The now-playing dashboard shared by bare `mc` and `mc status` (#190).

The dashboard shows what the daemon reports and nothing more: the playback
state first, then the track, its artist when known, the source, a volume
meter, the mood, the time context and auto-play. There is no progress bar,
because the daemon reports no playback position. When nothing is playing it
suggests what to run next.

The three output shapes follow the --format contract in output.py:

* ``--format json``: one JSON object, see :func:`status_record`.
* text on a pipe or file: ``key<TAB>value`` records, one per line.
* text on a terminal: a playback panel sized to the terminal width.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import click
from rich.console import Group, RenderableType
from rich.text import Text

from music_cli.cli.output import emit_json, is_json, plain_field
from music_cli.cli.render import ActionLine, KeyValues, Meter, Panel, literal
from music_cli.cli.style import TerminalCaps, get_caps, make_console

PANEL_TITLE = "Now playing"

# state -> (Unicode symbol, label). An unknown state is shown by name; ASCII
# output prints "[state]", the label --no-color has always used.
STATES: dict[str, tuple[str, str]] = {
    "playing": ("\u25b6", "Playing"),
    "paused": ("\u23f8", "Paused"),
    "stopped": ("\u23f9", "Stopped"),
    "loading": ("\u23f3", "Loading"),
    "error": ("\u2717", "Error"),
}

# Descriptions are parenthesised so that, without colour, the command still
# reads apart from them ("mc play radio" would be a different command).
PLAY_ACTIONS = (
    ("mc play", "(radio for the time of day)"),
    ("mc play -M focus", "(music for a mood)"),
    ("mc radio list", "(browse stations)"),
)
NEXT_ACTIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "paused": (("mc resume", "(carry on)"), ("mc stop", "")),
    "stopped": PLAY_ACTIONS,
    "error": (*PLAY_ACTIONS, ("mc daemon restart", "(if it keeps failing)")),
}
STATE_NOTES = {
    "stopped": "Nothing is playing.",
    "error": "Playback stopped with an error.",
}

# Plain-record keys, in order, for a pipe or file.
PLAIN_KEYS = (
    "state",
    "title",
    "artist",
    "source_type",
    "source",
    "volume",
    "mood",
    "time_period",
    "day_type",
    "auto_play",
)


def _text(value: Any) -> str | None:
    """*value* as a string, or None when it is absent or blank."""
    if value is None:
        return None
    text = str(value)
    return text if text.strip() else None


def _number(value: Any) -> int | float | None:
    """A finite reported number, or None; JSON has no NaN or infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def status_record(response: Mapping[str, Any], quote: str | None = None) -> dict[str, Any]:
    """The daemon's status as the JSON object ``mc status`` prints.

    Keys: ``state``, ``track`` (``title``, ``artist``, ``source``, ``source_type``
    and ``duration``, or null when nothing is loaded), ``volume``, ``mood``,
    ``auto_play`` and ``context``. Absent values are null; ``quote`` is
    present only when one was asked for. The daemon's ``position`` is left
    out because it is never updated, so no playback progress is implied.
    """
    record: dict[str, Any] = {
        "state": _text(response.get("state")) or "unknown",
        "track": None,
        "volume": _number(response.get("volume")),
        "mood": _text(response.get("mood")),
        "auto_play": bool(response.get("auto_play")),
        "context": None,
    }
    track = response.get("track")
    if isinstance(track, Mapping):
        record["track"] = {
            "title": _text(track.get("title")),
            "artist": _text(track.get("artist")),
            "source": _text(track.get("source")),
            "source_type": _text(track.get("source_type")),
            "duration": _number(track.get("duration")),
        }
    context = response.get("context")
    if isinstance(context, Mapping) and context:
        record["context"] = dict(context)
    if quote is not None:
        record["quote"] = quote
    return record


def plain_records(record: Mapping[str, Any]) -> list[tuple[str, Any]]:
    """(key, value) pairs of a :func:`status_record` for a pipe or file."""
    track = record["track"] or {}
    context = record["context"] or {}
    values = {
        "state": record["state"],
        "title": track.get("title"),
        "artist": track.get("artist"),
        "source_type": track.get("source_type"),
        "source": track.get("source"),
        "volume": record["volume"],
        "mood": record["mood"],
        "time_period": context.get("time_period"),
        "day_type": context.get("day_type"),
        "auto_play": record["auto_play"],
    }
    pairs = [(key, values[key]) for key in PLAIN_KEYS]
    if "quote" in record:
        pairs.append(("quote", record["quote"]))
    return pairs


def _state_line(state: str, caps: TerminalCaps) -> Text:
    """The state badge: a glyph and label with Unicode, ``[playing]`` in ASCII."""
    symbol, label = STATES.get(state, ("", state[:1].upper() + state[1:]))
    if not caps.unicode:
        return literal(f"[{state}]", "title")
    shown = f"{symbol} {label}" if symbol else label
    return literal(shown, "error" if state == "error" else "title")


def _track_lines(track: Mapping[str, Any]) -> list[RenderableType]:
    title = track.get("title") or track.get("source") or "Unknown track"
    lines: list[RenderableType] = [literal(title, "title")]
    if track.get("artist"):
        line = Text("by ", style="hint", overflow="fold")
        line.append_text(literal(track["artist"]))
        lines.append(line)
    return lines


def _detail_pairs(record: Mapping[str, Any]) -> list[tuple[str, str]]:
    track = record["track"] or {}
    pairs: list[tuple[str, str]] = []
    if track.get("source_type"):
        pairs.append(("Source", track["source_type"]))
    # The path or URL, unless it already stands in for a missing title.
    if track.get("source") and track.get("title"):
        pairs.append(("From", track["source"]))
    if record["mood"]:
        pairs.append(("Mood", record["mood"]))
    context = record["context"] or {}
    period = _text(context.get("time_period"))
    if period:
        day_type = _text(context.get("day_type"))
        pairs.append(("Context", f"{period} / {day_type}" if day_type else period))
    pairs.append(("Auto-play", "on" if record["auto_play"] else "off"))
    return pairs


def build_dashboard(record: Mapping[str, Any], caps: TerminalCaps) -> RenderableType:
    """The terminal dashboard for a :func:`status_record`."""
    state = record["state"]
    body: list[RenderableType] = [_state_line(state, caps)]
    if record["track"]:
        body.extend(_track_lines(record["track"]))
    note = STATE_NOTES.get(state)
    if note:
        body.append(literal(note, "hint"))
    body.append(Text())
    if record["volume"] is not None:
        body.append(Meter(record["volume"], "Volume"))
    body.append(KeyValues(_detail_pairs(record)))

    parts: list[RenderableType] = [Panel(Group(*body), PANEL_TITLE, category="playback")]
    actions = NEXT_ACTIONS.get(state)
    if actions:
        parts.append(ActionLine(actions))
    if "quote" in record:
        parts.extend([Text(), literal(record["quote"], "hint")])
    return Group(*parts)


def emit_status(response: Mapping[str, Any], quote: str | None = None) -> None:
    """Write the status as JSON, plain records or the terminal dashboard."""
    record = status_record(response, quote)
    if is_json():
        emit_json(record)
        return
    caps = get_caps()
    if not caps.is_tty:
        for key, value in plain_records(record):
            click.echo(f"{key}\t{plain_field(value)}", color=False)
        return
    make_console().print(build_dashboard(record, caps))
