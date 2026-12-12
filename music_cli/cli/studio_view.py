"""Studio diagnostics, traces and build summaries for ``mc studio`` (#198).

``mc studio doctor``, ``trace``, ``plan``, ``build`` and ``revise`` describe their
results as plain records and render them here:

* ``--format json``: one JSON document on stdout (doctor checks and trace
  events as arrays, the plan and build/revise summaries as objects);
* a pipe or file: one tab-separated record per check or trace event, or
  ``key<TAB>value`` records for a summary;
* a terminal: a panel with a status glyph per check and its recovery hint, a
  responsive trace table, or a summary with the project, plan and output.

Trace timestamps and payload hashes are never shortened: the table hides
low-priority columns to make room and stacked records keep every field.
``mc studio plan`` keeps printing plan.yaml verbatim in text mode; only JSON
serializes the parsed plan. The build pipeline (music_cli.studio) is only read.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rich.console import RenderableType
    from rich.text import Text

    from ..studio.build import BuildResult
    from ..studio.doctor import CheckResult
    from .style import TerminalCaps

DOCTOR_KEYS = ("check", "status", "message", "fix")
TRACE_KEYS = ("ts", "step", "model", "node_id", "latency_ms", "payload_hash")
SUMMARY_KEYS = (
    "project",
    "project_dir",
    "plan_id",
    "plan_path",
    "output",
    "captions",
    "node_count",
    "regenerated",
)

# status -> (glyph name, style, label)
_STATUS = {
    "ok": ("ok", "meter.low", "ok"),
    "warn": ("warning", "warning", "warn"),
    "fail": ("error", "error", "fail"),
}


def _dash(value: Any) -> Any:
    return "-" if value is None or value == "" else value


def status_cell(status: str, caps: TerminalCaps) -> Text:
    """A check status with its glyph, e.g. "✓ ok" (ASCII "ok ok")."""
    from rich.text import Text

    from .style import glyph

    name, style, label = _STATUS.get(status, ("warning", "warning", status))
    return Text(f"{glyph(name, caps)} {label}", style=style, overflow="fold")


# ---------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------


def doctor_records(results: Sequence[CheckResult]) -> list[dict[str, Any]]:
    """One record per check; the fix is the recovery hint (null when none)."""
    return [
        {
            "check": r.name,
            "status": r.status.lower(),
            "message": r.message,
            "fix": r.fix or None,
        }
        for r in results
    ]


def trace_records(records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Every trace event in full: the core keys first, then any extra keys."""
    return [{**dict.fromkeys(TRACE_KEYS), **record} for record in records]


def build_summary(
    result: BuildResult, *, action: str = "build", intent: str | None = None
) -> dict[str, Any]:
    """Project, plan and the output actually written (mp4, else the wav)."""
    from ..studio.trace import PLAN_FILENAME

    output = result.premiere_mp4 or result.premiere_wav
    summary: dict[str, Any] = {"action": action}
    if intent is not None:
        summary["intent"] = intent
    summary.update(
        {
            "project": result.project_dir.name,
            "project_dir": str(result.project_dir),
            "plan_id": result.plan.get("plan_id"),
            "plan_path": str(result.project_dir / PLAN_FILENAME),
            "output": str(output) if output else None,
            "captions": str(result.captions_srt) if result.captions_srt else None,
            "node_count": len(result.nodes),
            "regenerated": result.regenerated,
        }
    )
    return summary


# ---------------------------------------------------------------------------
# terminal views
# ---------------------------------------------------------------------------


def build_doctor(records: Sequence[Mapping[str, Any]], caps: TerminalCaps) -> RenderableType:
    """Each check with its status and detail, then how to fix what is not OK."""
    from rich.console import Group

    from .render import Column, DataTable, KeyValues, Panel, literal

    rows = [[r["check"], status_cell(r["status"], caps), r["message"]] for r in records]
    parts: list[RenderableType] = [
        DataTable([Column("Check"), Column("Status"), Column("Detail")], rows)
    ]
    hints = [(r["check"], r["fix"]) for r in records if r["status"] != "ok" and r["fix"]]
    if hints:
        parts.extend([literal("How to fix", "title"), KeyValues(hints)])
    counts = {s: sum(1 for r in records if r["status"] == s) for s in ("ok", "warn", "fail")}
    verdict = f"{counts['ok']} ok, {counts['warn']} warn, {counts['fail']} fail"
    parts.append(literal(verdict, "error" if counts["fail"] else "hint"))
    return Panel(Group(*parts), "Studio doctor", category="create")


def _latency(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{value:,.1f} ms"
    return str(_dash(value))


def build_trace(
    records: Sequence[Mapping[str, Any]], project: str, caps: TerminalCaps
) -> RenderableType:
    """A responsive table of trace events; time and payload hash stay whole."""
    from rich.console import Group

    from .render import ActionLine, Column, DataTable, Panel, empty_state, literal

    json_cmd = f"mc --format json studio trace {project}"
    if not records:
        body = empty_state(
            "No trace events recorded yet.", [("mc studio build <brief.yaml>", "(run a build)")]
        )
        return Panel(body, f"Trace: {project}", category="create")
    columns = [
        Column("Step"),
        Column("Node", priority=2),
        Column("Time"),
        Column("Latency", priority=3, justify="right"),
        Column("Model", priority=4),
        Column("Payload hash"),
    ]
    rows = [
        [
            _dash(r.get("step")),
            _dash(r.get("node_id")),
            _dash(r.get("ts")),
            _latency(r.get("latency_ms")),
            _dash(r.get("model")),
            _dash(r.get("payload_hash")),
        ]
        for r in records
    ]
    count = f"{len(records)} event{'s' if len(records) != 1 else ''}"
    parts: list[RenderableType] = [
        DataTable(columns, rows, wrap=False),
        literal(count, "hint"),
        ActionLine([(json_cmd, "(full records)")]),
    ]
    return Panel(Group(*parts), f"Trace: {project}", category="create")


def build_summary_view(summary: Mapping[str, Any], caps: TerminalCaps) -> RenderableType:
    """Build or revision summary: project, plan, output and what to run next."""
    from rich.console import Group

    from .render import ActionLine, KeyValues, Panel

    revise = summary.get("action") == "revise"
    if revise:
        changes = "regenerated" if summary["regenerated"] else "no nodes changed"
    else:
        changes = "regenerated" if summary["regenerated"] else "reused locked nodes"
    pairs: list[tuple[Any, Any]] = [("Project", summary["project"])]
    if revise:
        pairs.append(("Intent", summary.get("intent")))
    pairs += [
        ("Plan", _dash(summary["plan_id"])),
        ("Plan file", summary["plan_path"]),
        ("Output", _dash(summary["output"])),
        ("Captions", _dash(summary["captions"])),
        ("Nodes", summary["node_count"]),
        ("Changes", changes),
        ("Directory", summary["project_dir"]),
    ]
    project = summary["project"]
    actions = [
        (f"mc studio trace {project}", "(decision log)"),
        (f"mc studio plan {project}", "(stored plan)"),
    ]
    title = "Revision complete" if revise else "Build complete"
    body = Group(KeyValues(pairs), ActionLine(actions))
    return Panel(body, title, category="create")


# ---------------------------------------------------------------------------
# emitters
# ---------------------------------------------------------------------------


def _terminal(build: Callable[[TerminalCaps], RenderableType]) -> bool:
    """Print a terminal view; False (nothing printed) for JSON or a pipe."""
    from .output import is_json
    from .style import get_caps, make_console

    if is_json() or not get_caps().is_tty:
        return False
    make_console().print(build(get_caps()))
    return True


def emit_doctor(records: Sequence[Mapping[str, Any]]) -> None:
    from .output import emit_list

    rows = [{key: r.get(key) for key in DOCTOR_KEYS} for r in records]
    if not _terminal(lambda caps: build_doctor(rows, caps)):
        emit_list(rows)


def emit_trace(records: Sequence[Mapping[str, Any]], project: str) -> None:
    from .output import emit_list

    rows = trace_records(records)
    if not _terminal(lambda caps: build_trace(rows, project, caps)):
        emit_list(rows)


def emit_plan(plan_file: Path) -> None:
    """plan.yaml verbatim as text; the parsed plan as a JSON object."""
    import click

    from ..studio.trace import load_plan_yaml
    from .output import emit_json, is_json

    if is_json():
        emit_json(load_plan_yaml(plan_file))
        return
    click.echo(plan_file.read_text(encoding="utf-8"), nl=False)


def emit_build_summary(
    result: BuildResult, *, action: str = "build", intent: str | None = None
) -> None:
    """JSON: the summary plus every BuildResult field; else the summary."""
    from .output import emit_json, emit_object, is_json

    summary = build_summary(result, action=action, intent=intent)
    if is_json():
        emit_json({**summary, **result.to_dict()})
        return
    if not _terminal(lambda caps: build_summary_view(summary, caps)):
        emit_object(summary)
