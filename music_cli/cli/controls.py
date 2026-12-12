"""Feedback for the playback controls and the volume meter (#192).

``stop``, ``pause``, ``resume`` and ``next`` confirm what they did on one line:
the action and, when the daemon reports a track, its title and source type,
e.g. ``Paused: Groove Salad [radio]`` after the pause glyph. The daemon's
control replies carry no track, so it comes from a status lookup: before the
action for ``stop``, which clears the track, and after it for the others.
The lookup is best-effort; when it fails the line names the action alone.

``mc vol`` shows a volume meter with the percentage on a terminal and the bare
number on a pipe.

Output shapes, per the --format contract in output.py:

* ``--format json``: one object, :func:`action_record` or ``{"volume": N}``.
* text: the one-line confirmation on a terminal and on a pipe alike, with
  ASCII labels (``[paused]``) when the stream cannot show the glyphs or
  colour is off.

A failure the daemon reports, an unusable reply, or a daemon that cannot be
reached writes ``Error: <message>`` to stderr and exits 1, with nothing on
stdout.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, NoReturn

import click
from rich.constrain import Constrain

from music_cli.cli.dashboard import status_record
from music_cli.cli.output import echo_err, emit_json, is_json
from music_cli.cli.render import METER_MAX_BAR, Meter, escape_control
from music_cli.cli.style import get_caps, make_console

if TYPE_CHECKING:
    from music_cli.client import DaemonClient

# action -> (Unicode glyph, ASCII label, label before a title, label alone).
# The ASCII labels are the ones --no-color has always printed.
ACTIONS: dict[str, tuple[str, str, str, str]] = {
    "stop": ("\u23f9", "[stopped]", "Stopped", "Stopped"),
    "pause": ("\u23f8", "[paused]", "Paused", "Paused"),
    "resume": ("\u25b6", "[resumed]", "Resumed", "Resumed"),
    "next": ("\u23ed", "[skip]", "Next", "Skipped to next track"),
}
VOLUME_LABEL = "Volume"
# Label, a space, the longest bar, a space and "100%".
VOLUME_WIDTH = len(VOLUME_LABEL) + 1 + METER_MAX_BAR + 1 + 4


def fail(message: Any) -> NoReturn:
    """Write ``Error: <message>`` to stderr and exit 1."""
    echo_err(f"Error: {escape_control(str(message))}")
    sys.exit(1)


def checked(response: Any) -> Mapping[str, Any]:
    """*response* when it is a success reply; otherwise exit 1."""
    if not isinstance(response, Mapping):
        fail("unexpected reply from the daemon")
    if "error" in response:
        fail(response["error"])
    return response


def _call(send: Callable[[], Any]) -> Mapping[str, Any]:
    """The checked reply of *send*, exiting 1 when the daemon is unreachable."""
    try:
        return checked(send())
    except ConnectionError as e:
        fail(e)


def _status(client: DaemonClient) -> Mapping[str, Any] | None:
    """The daemon's status, or None when it cannot be read."""
    try:
        status = client.status()
    except ConnectionError:
        return None
    if isinstance(status, Mapping) and "error" not in status:
        return status
    return None


def _track(payload: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The sanitized track in *payload*, or None."""
    if payload is None or not isinstance(payload.get("track"), Mapping):
        return None
    return status_record(payload)["track"]


def action_record(
    action: str, response: Mapping[str, Any], status: Mapping[str, Any] | None
) -> dict[str, Any]:
    """The JSON object for a control: ``action``, ``status`` and ``track``.

    ``status`` is what the daemon replied (``stopped``, ``paused``,
    ``playing``, ``playing_next``). ``track`` comes from the reply when it
    carries one, else from *status*; it is null when neither has one.
    """
    reported = response.get("status")
    return {
        "action": action,
        "status": str(reported) if reported is not None else None,
        "track": _track(response) or _track(status),
    }


def action_line(record: Mapping[str, Any], unicode: bool) -> str:
    """The one-line confirmation for an :func:`action_record`."""
    symbol, ascii_label, label, bare = ACTIONS[record["action"]]
    prefix = symbol if unicode else ascii_label
    track = record["track"] or {}
    title = track.get("title") or track.get("source")
    if not title:
        return f"{prefix} {bare}"
    line = f"{prefix} {label}: {title}"
    if track.get("source_type"):
        line += f" [{track['source_type']}]"
    return escape_control(line)


def run_action(action: str, client: DaemonClient) -> None:
    """Send *action* to the daemon and confirm it, or fail on stderr."""
    send = {
        "stop": client.stop,
        "pause": client.pause,
        "resume": client.resume,
        "next": client.next_track,
    }[action]
    before = _status(client) if action == "stop" else None
    response = _call(send)
    if action != "stop" and _track(response) is None:
        before = _status(client)
    record = action_record(action, response, before)
    if is_json():
        emit_json(record)
        return
    click.echo(action_line(record, get_caps().unicode))


def volume_meter(level: int) -> Constrain:
    """The volume meter, at most as wide as a full bar needs."""
    return Constrain(Meter(level, VOLUME_LABEL), width=VOLUME_WIDTH)


def _level(value: Any) -> int:
    """A reported volume as a whole percentage; exit 1 when it is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        fail("the daemon did not report a volume")
    return round(value)


def run_volume(client: DaemonClient, level: int | None) -> None:
    """Set the volume when *level* is given, then show it; fail on stderr."""
    if level is None:
        value = _level(_call(lambda: client.send_command("volume")).get("volume"))
    else:
        value = _level(_call(lambda: client.set_volume(level)).get("volume", level))
    if is_json():
        emit_json({"volume": value})
        return
    if not get_caps().is_tty:
        click.echo(str(value))
        return
    make_console().print(volume_meter(value))
