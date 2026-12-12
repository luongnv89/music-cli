"""Cloud diagnostics and credential views for ``mc cloud`` (#197).

``mc cloud ping``, ``mc cloud smoke`` and ``mc cloud key list`` describe their
results as plain records and render them here:

* ``--format json``: the records as one JSON document on stdout;
* a pipe or file: one tab-separated record per provider, check or key;
* a terminal: a panel with a status glyph per row, timings, sizes and what to
  run next.

Key values never reach this module: key records carry only whether a key is
stored, and error text is passed through mask_secret() before it is shown or
written. ``mc cloud key get`` stays raw text and is not rendered here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rich.console import RenderableType
    from rich.text import Text

    from .style import TerminalCaps

MASK = "********"
PING_KEYS = ("provider", "status", "model", "latency_s", "error")
SMOKE_KEYS = (
    "check",
    "status",
    "model",
    "latency_s",
    "size_bytes",
    "format",
    "output_path",
    "error",
    "timestamp",
)
KEY_KEYS = ("provider", "stored")

# status -> (glyph name, style, label); unknown statuses show as a warning.
_STATUS = {
    "reachable": ("ok", "meter.low", "reachable"),
    "ok": ("ok", "meter.low", "ok"),
    "unreachable": ("error", "error", "unreachable"),
    "error": ("error", "error", "error"),
    "no_key": ("warning", "warning", "no key"),
    "skipped": ("bullet", "hint", "skipped"),
}


def mask_secret(text: str | None, secret: str | None) -> str | None:
    """*text* with every occurrence of *secret* replaced by a mask."""
    if not text or not secret:
        return text
    return text.replace(secret, MASK)


def ping_record(
    provider: str,
    model: str,
    status: str,
    latency_s: float | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """One provider's probe result; latency_s is null when nothing was sent."""
    return {
        "provider": provider,
        "status": status,
        "model": model,
        "latency_s": latency_s,
        "error": error,
    }


def key_records(stored: Sequence[str], providers: Sequence[str]) -> list[dict[str, Any]]:
    """Whether each supported provider has a stored key; never the key itself."""
    return [{"provider": name, "stored": name in stored} for name in providers]


def format_latency(seconds: float | None) -> str:
    return "-" if seconds is None else f"{seconds:.2f}s"


def format_size(size_bytes: int | None) -> str:
    """A byte count as people read it: "15 B", "2.4 KB", "3.1 MB"."""
    if size_bytes is None:
        return "-"
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


def status_cell(status: str, caps: TerminalCaps) -> Text:
    """A status word with its glyph, e.g. "✓ reachable"."""
    from rich.text import Text

    from .style import glyph

    name, style, label = _STATUS.get(status, ("warning", "warning", status))
    return Text(f"{glyph(name, caps)} {label}", style=style, overflow="fold")


def _row(record: Mapping[str, Any], keys: Sequence[str]) -> dict[str, Any]:
    return {key: record.get(key) for key in keys}


def _count(records: Sequence[Mapping[str, Any]], status: str) -> int:
    return sum(1 for record in records if record["status"] == status)


def build_ping(records: Sequence[Mapping[str, Any]], caps: TerminalCaps) -> RenderableType:
    """Provider, status and latency per provider, then a one-line verdict."""
    from rich.console import Group

    from .render import ActionLine, Column, DataTable, Panel, literal

    columns = [
        Column("Provider"),
        Column("Status"),
        Column("Latency", justify="right"),
        Column("Model", priority=2),
        Column("Detail", priority=1),
    ]
    rows = [
        [
            r["provider"],
            status_cell(r["status"], caps),
            format_latency(r["latency_s"]),
            r["model"],
            r["error"] or "",
        ]
        for r in records
    ]
    reachable = _count(records, "reachable")
    parts: list[RenderableType] = [
        DataTable(columns, rows),
        literal(f"{reachable} of {len(records)} reachable", "hint"),
    ]
    missing = [r["provider"] for r in records if r["status"] == "no_key"]
    if missing:
        parts.append(
            ActionLine([(f"mc cloud key set {name}", "(store a key)") for name in missing])
        )
    return Panel(Group(*parts), "Cloud providers", category="system")


def build_smoke(
    results: Sequence[Mapping[str, Any]], summary_path: Path | str, caps: TerminalCaps
) -> RenderableType:
    """Check, status, timing, size, format and output per check; errors and summary below."""
    from rich.console import Group

    from .render import Column, DataTable, ErrorMessage, KeyValues, Panel

    columns = [
        Column("Check"),
        Column("Status"),
        Column("Time", justify="right"),
        Column("Size", justify="right"),
        Column("Format", priority=1),
        Column("Model", priority=2),
        Column("Output", priority=3),
    ]
    rows = [
        [
            r["check"],
            status_cell(r["status"], caps),
            format_latency(r.get("latency_s")),
            format_size(r.get("size_bytes")),
            r.get("format") or "-",
            r.get("model") or "-",
            r.get("output_path") or "-",
        ]
        for r in results
    ]
    parts: list[RenderableType] = [DataTable(columns, rows)]
    parts.extend(
        ErrorMessage(f"{r['check']}: {r.get('error') or 'failed'}")
        for r in results
        if r["status"] == "error"
    )
    verdict = ", ".join(
        f"{_count(results, status)} {status}" for status in ("ok", "error", "skipped")
    )
    parts.append(KeyValues([("Result", verdict), ("Summary", str(summary_path))]))
    return Panel(Group(*parts), "Cloud smoke", category="system")


def build_key_list(records: Sequence[Mapping[str, Any]], caps: TerminalCaps) -> RenderableType:
    """Each provider and whether a key is stored, with how to add a missing one."""
    from rich.console import Group
    from rich.text import Text

    from .render import ActionLine, Column, DataTable, Panel, empty_state, literal
    from .style import glyph

    rows = []
    for r in records:
        if r["stored"]:
            cell = Text(f"{glyph('ok', caps)} stored", style="meter.low")
        else:
            cell = literal("not set", "hint")
        rows.append([r["provider"], cell])
    parts: list[RenderableType] = [DataTable([Column("Provider"), Column("Key")], rows)]
    missing = [r["provider"] for r in records if not r["stored"]]
    actions = [(f"mc cloud key set {name}", "(store a key)") for name in missing]
    if not any(r["stored"] for r in records):
        parts.append(empty_state("No cloud API keys stored.", actions))
    elif actions:
        parts.append(ActionLine(actions))
    parts.append(literal("Key values are never shown.", "hint"))
    return Panel(Group(*parts), "Cloud API keys", category="system")


def _emit(records: list[dict[str, Any]], build) -> bool:
    """JSON or plain records for a script; False when a terminal view is due."""
    from .output import emit_list, is_json
    from .style import get_caps, make_console

    if is_json() or not get_caps().is_tty:
        emit_list(records)
        return True
    make_console().print(build(get_caps()))
    return False


def emit_ping(records: Sequence[Mapping[str, Any]]) -> None:
    rows = [_row(r, PING_KEYS) for r in records]
    _emit(rows, lambda caps: build_ping(rows, caps))


def emit_key_list(records: Sequence[Mapping[str, Any]]) -> None:
    rows = [_row(r, KEY_KEYS) for r in records]
    _emit(rows, lambda caps: build_key_list(rows, caps))


def emit_smoke(results: Sequence[Mapping[str, Any]], summary_path: Path) -> None:
    """JSON {results, summary_path}; on a pipe the summary path goes to stderr."""
    from .output import echo_err, emit_json, is_json

    rows = [_row(r, SMOKE_KEYS) for r in results]
    if is_json():
        emit_json({"results": rows, "summary_path": str(summary_path)})
        return
    if _emit(rows, lambda caps: build_smoke(rows, summary_path, caps)):
        echo_err(f"summary: {summary_path}")
