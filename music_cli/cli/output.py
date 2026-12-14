"""Structured command results for --format text|json (#189).

A command that can describe its result as data calls one of the emitters and
marks itself with ``common.supports_json``; any other command rejects
``--format json`` before it writes anything. The emitters pick the shape:

* ``--format json``: one JSON document on stdout, an array for a list and an
  object for an action or status. It never contains raw escape sequences:
  control characters in values are JSON-escaped.
* text on a terminal: the responsive Rich components from render.py.
* text on a pipe or file: full, tab-separated plain records, one per line,
  whatever the width. Backslashes, tabs, newlines and other control
  characters inside a value are escaped so every record stays on one line,
  and characters the stdout encoding cannot write (CJK on a Windows cp1252
  pipe) become ``\\uXXXX`` escapes instead of raising UnicodeEncodeError.

Colour settings (--no-color, NO_COLOR, FORCE_COLOR) never change the JSON or
piped records. Diagnostics and prompts belong on stderr (``echo_err``,
``print_error``, ``confirm_err``, ``prompt_err``), so stdout stays parseable.

Failures (#200) go through ``fail`` (exit 1: the daemon, a remote service or
the machine could not do it) or ``usage_error`` (exit 2: the user's input is
invalid). Both write ``Error: <message>`` and an optional recovery hint to
stderr and nothing to stdout.
"""

from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NoReturn

import click
from rich.console import RenderableType
from rich.text import Text

from music_cli.cli.common import get_output_format
from music_cli.cli.render import (
    Cell,
    Column,
    DataTable,
    KeyValues,
    Panel,
    escape_control,
    literal,
    print_error,
)
from music_cli.cli.style import get_caps, make_console

type Record = Mapping[str, Any]


def is_json() -> bool:
    """True when the current invocation asked for --format json."""
    return get_output_format() == "json"


def to_json(data: Any) -> str:
    """Serialize *data* as strict, ASCII-only JSON; NaN and infinity raise ValueError.

    Every non-ASCII character is \\u-escaped, so C1 controls such as the
    single-byte CSI can never reach the terminal and any stdout encoding
    works. Values JSON has no type for (paths, datetimes) become strings.
    """
    return json.dumps(data, ensure_ascii=True, allow_nan=False, default=str)


def emit_json(data: Any) -> None:
    """Write *data* to stdout as one JSON document and a newline."""
    text = to_json(data)  # serialize first: a failure writes nothing
    click.echo(text, color=False)


def plain_field(value: Any) -> str:
    """*value* as one tab- and newline-free field of a plain record."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple, dict)):
        text = json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = str(value)
    return escape_control(text.replace("\\", "\\\\"))


def _cell(value: Any) -> Cell:
    """*value* for a terminal cell; render.literal() escapes it later."""
    if value is None or isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _header(key: str) -> str:
    return key.replace("_", " ").capitalize()


def _keys(records: Sequence[Record], columns: Mapping[str, Column] | None) -> list[str]:
    """Column keys first, then every other key in the order records name it."""
    keys = list(columns or {})
    for record in records:
        keys.extend(key for key in record if key not in keys)
    return keys


def _encodable(text: str, encoding: str | None) -> str:
    """*text* with each character *encoding* cannot write as a backslash escape.

    A Windows pipe uses the ANSI code page (cp1252), which has no CJK, so
    writing such a title would raise UnicodeEncodeError. plain_field doubles
    literal backslashes, so an escape such as ``\\u6771`` stays unambiguous.
    """
    if not encoding:
        return text
    try:
        return text.encode(encoding, "backslashreplace").decode(encoding)
    except LookupError:
        return text


def write_plain(lines: Iterable[Sequence[Any]]) -> None:
    """Write each field list as one tab-separated plain record on stdout.

    Every piped record writer goes through here, so each field is escaped by
    plain_field and each line is made writable in the stdout encoding.
    """
    encoding = getattr(sys.stdout, "encoding", None)
    for fields in lines:
        line = "\t".join(plain_field(value) for value in fields)
        click.echo(_encodable(line, encoding), color=False)


def emit_list(
    records: Sequence[Record],
    columns: Mapping[str, Column] | None = None,
    *,
    empty: RenderableType | None = None,
) -> None:
    """Write a list result: a JSON array, plain records or a responsive table.

    *columns* maps record keys to their table column (header, priority,
    alignment) and orders them; keys it omits follow with default columns.
    *empty* is what a terminal shows for an empty list. JSON writes ``[]``
    and a pipe writes nothing.
    """
    rows = [dict(record) for record in records]
    if is_json():
        emit_json(rows)
        return
    keys = _keys(rows, columns)
    if not get_caps().is_tty:
        write_plain([[row.get(key) for key in keys] for row in rows])
        return
    if not rows:
        if empty is not None:
            make_console().print(empty)
        return
    table_columns = [(columns or {}).get(key) or Column(_header(key)) for key in keys]
    cells = [[_cell(row.get(key)) for key in keys] for row in rows]
    make_console().print(DataTable(table_columns, cells))


def emit_object(record: Record, *, title: str | None = None) -> None:
    """Write an action or status result: a JSON object, key-value records or a panel."""
    data = dict(record)
    if is_json():
        emit_json(data)
        return
    if not get_caps().is_tty:
        write_plain([[key, value] for key, value in data.items()])
        return
    body = KeyValues((_header(key), _cell(value)) for key, value in data.items())
    make_console().print(Panel(body, title) if title is not None else body)


def echo_err(message: str = "") -> None:
    """Write a diagnostic line to stderr, keeping stdout for results."""
    click.echo(message, err=True)


def confirm_err(text: str, **kwargs: Any) -> Any:
    """``click.confirm`` with the prompt and the typed answer on stderr.

    On Windows click passes the prompt's last character to the input function
    without redirecting stdout, so that character (and any echoed answer) would
    land on stdout. Redirecting here keeps stdout clean on every platform.
    """
    with contextlib.redirect_stdout(sys.stderr):
        return click.confirm(text, err=True, **kwargs)


def prompt_err(text: str, **kwargs: Any) -> Any:
    """``click.prompt`` on stderr on every platform; see ``confirm_err``."""
    with contextlib.redirect_stdout(sys.stderr):
        return click.prompt(text, err=True, **kwargs)


def fail(message: Any, hint: str | None = None) -> NoReturn:
    """Report a failure on stderr and exit 1.

    A terminal gets render.ErrorMessage: the error glyph and an indented
    hint. A pipe or file gets ``Error: <message>`` and then the hint lines as
    written, with no glyph and no wrapping, so each line stays whole for grep
    and scripts. Control characters are escaped, so the message stays on one
    line and a multi-line hint keeps only its own line breaks.
    """
    hints = [] if hint is None else [escape_control(line) for line in hint.split("\n")]
    if get_caps(err=True).is_tty:
        print_error(str(message), Text("\n".join(hints), style="hint") if hints else None)
    else:
        for line in [f"Error: {literal(str(message)).plain}", *hints]:
            click.echo(line, err=True, color=False)
    sys.exit(1)


def usage_error(message: str, hint: str | None = None) -> NoReturn:
    """Reject invalid user input with Click's usage error (exit 2).

    Click prints the usage line and its ``-h`` pointer, then
    ``Error: <message>`` and the hint on the line after it.
    """
    text = escape_control(message)
    if hint is not None:
        text += "\n" + hint
    raise click.UsageError(text, ctx=click.get_current_context(silent=True))
