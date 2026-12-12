"""AI model inventory and storage views for ``mc ai model`` (#196).

``mc ai model list`` groups the configured models by type, keeps each model's
description and shows its availability apart from its flags:

* availability is ``downloaded`` (in the local cache), ``available`` (can be
  downloaded) or ``remote`` (served by an endpoint, nothing to store);
* ``default`` and ``disabled`` are flags, so a model can be all three at once.

Sizes say where they come from: the cache's real size on disk ("3.2 GB"), the
configured estimate for a model not yet downloaded ("~2.2 GB est.") or
"unknown" when neither is known. The downloaded-model meter and the storage
summary count the listed models themselves: local models only, real sizes
summed, and models of unknown size counted rather than treated as 0 GB.

A terminal gets panels sized to its width; a pipe gets one tab-separated
record per model (see output.py). Nothing here imports the model manager or
the HuggingFace cache, so the builders take plain model records.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import click

if TYPE_CHECKING:
    from rich.console import RenderableType
    from rich.text import Text

    from ..model_manager import ModelInfo
    from .render import Cell

TYPE_LABELS = {
    "musicgen": "MusicGen (Meta) - Music generation",
    "audioldm": "AudioLDM (CVSSP) - Sound effects & ambient audio",
    "bark": "Bark (Suno) - Speech synthesis & audio",
    "minimax_music3": "MiniMax Music 3 - Lyrics-conditioned music",
    "remote": "Remote - Endpoint-managed generation",
}
EMPTY_MESSAGE = "No AI models configured."
EMPTY_HINT = "Add models to config.toml under [ai.models]"
LIST_ACTIONS = (
    ("mc ai model download <model_id>", "(download a model)"),
    ("mc ai model delete <model_id>", "(free its disk space)"),
    ("mc ai model default <model_id>", "(set the default)"),
)
RECORD_KEYS = (
    "id",
    "type",
    "status",
    "default",
    "enabled",
    "size_gb",
    "size_kind",
    "description",
)
# Styles for the availability word; flags are styled where they are added.
STATUS_STYLES = {"downloaded": "meter.low", "available": "hint", "remote": ""}


def model_status(model: ModelInfo) -> str:
    """Where the model's files are: "downloaded", "available" or "remote"."""
    if model.is_remote:
        return "remote"
    return "downloaded" if model.is_downloaded else "available"


def size_of(model: ModelInfo) -> tuple[float | None, str]:
    """(GB, kind): kind is "actual", "estimated", "unknown" or "none" (remote).

    A downloaded model reports only its real size on disk, never the
    estimate; an estimate of 0 GB means the configuration gives none.
    """
    if model.is_remote:
        return None, "none"
    if model.is_downloaded:
        if model.cached_size_gb is None:
            return None, "unknown"
        return model.cached_size_gb, "actual"
    if model.expected_size_gb and model.expected_size_gb > 0:
        return model.expected_size_gb, "estimated"
    return None, "unknown"


def format_size(gb: float | None, kind: str) -> str:
    """A size as shown to people: "3.2 GB", "~2.2 GB est." or "unknown"."""
    if kind == "none":
        return "no local files"
    if gb is None:
        return "unknown"
    if kind == "estimated":
        return f"~{gb:.1f} GB est."
    return f"{gb:.1f} GB"


def model_record(model: ModelInfo) -> dict[str, Any]:
    """One model as a plain record; size_gb is null when it is not known."""
    gb, kind = size_of(model)
    return {
        "id": model.id,
        "type": model.model_type,
        "status": model_status(model),
        "default": bool(model.is_default),
        "enabled": bool(model.enabled),
        "size_gb": None if gb is None else round(gb, 2),
        "size_kind": kind,
        "description": model.description or None,
    }


@dataclass(frozen=True)
class InventoryStats:
    """Counts and sizes taken from one listing of the models."""

    local: int  # models stored in the local cache when downloaded
    downloaded: int
    remote: int
    disabled: int
    actual_gb: float  # real size of the downloaded models whose size is known
    actual_unknown: int  # downloaded models whose size is not known
    estimated_gb: float  # estimate for the local models not downloaded
    estimated_unknown: int  # of those, the ones with no estimate


def inventory_stats(models: Sequence[ModelInfo]) -> InventoryStats:
    local = [m for m in models if not m.is_remote]
    downloaded = [m for m in local if m.is_downloaded]
    missing = [m for m in local if not m.is_downloaded]
    actual = [size_of(m)[0] for m in downloaded]
    estimated = [size_of(m)[0] for m in missing]
    return InventoryStats(
        local=len(local),
        downloaded=len(downloaded),
        remote=len(models) - len(local),
        disabled=sum(1 for m in models if not m.enabled),
        actual_gb=sum(gb for gb in actual if gb is not None),
        actual_unknown=sum(1 for gb in actual if gb is None),
        estimated_gb=sum(gb for gb in estimated if gb is not None),
        estimated_unknown=sum(1 for gb in estimated if gb is None),
    )


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def default_label(default_id: str | None, models: Sequence[ModelInfo]) -> str:
    """The configured default, flagged when no listed model has that ID."""
    if not default_id:
        return "none"
    if any(m.id == default_id for m in models):
        return default_id
    return f"{default_id} (not configured)"


def storage_pairs(
    stats: InventoryStats, default_id: str | None, models: Sequence[ModelInfo]
) -> list[tuple[str, str]]:
    """The storage summary rows; every figure comes from *stats*."""
    pairs = [("Default", default_label(default_id, models))]
    if stats.local == 0:
        pairs.append(("Downloaded", "no local models"))
    elif stats.downloaded == 0:
        pairs.append(("On disk", "nothing downloaded"))
    else:
        on_disk = f"{stats.actual_gb:.1f} GB actual"
        if stats.actual_unknown:
            on_disk += f" + {_count(stats.actual_unknown, 'model')} of unknown size"
        pairs.append(("On disk", on_disk))
    not_downloaded = stats.local - stats.downloaded
    if not_downloaded:
        estimate = f"{_count(not_downloaded, 'model')}"
        known = not_downloaded - stats.estimated_unknown
        if known:
            estimate += f", ~{stats.estimated_gb:.1f} GB est."
        if stats.estimated_unknown:
            estimate += f" ({stats.estimated_unknown} without an estimate)"
        pairs.append(("Not downloaded", estimate))
    if stats.remote:
        pairs.append(("Remote", f"{_count(stats.remote, 'model')}, no local files"))
    if stats.disabled:
        pairs.append(("Disabled", _count(stats.disabled, "model")))
    return pairs


def status_cell(model: ModelInfo) -> Text:
    """Availability plus the default and disabled flags, e.g. "default, downloaded"."""
    from rich.text import Text

    status = model_status(model)
    parts = [("default", "title")] if model.is_default else []
    parts.append((status, STATUS_STYLES[status]))
    if not model.enabled:
        parts.append(("disabled", "warning"))
    cell = Text(overflow="fold")
    for n, (word, style) in enumerate(parts):
        if n:
            cell.append(", ")
        cell.append(word, style=style)
    return cell


def model_cell(model: ModelInfo) -> Text:
    """The model ID with its description, dimmed, on the line below."""
    from .render import literal

    cell = literal(model.id)
    if model.description:
        cell.append("\n")
        cell.append_text(literal(model.description, "hint"))
    return cell


def _by_type(models: Sequence[ModelInfo]) -> dict[str, list[ModelInfo]]:
    """Models grouped by type, groups and models kept in listing order."""
    groups: dict[str, list[ModelInfo]] = {}
    for model in models:
        groups.setdefault(model.model_type, []).append(model)
    return groups


def build_inventory(models: Sequence[ModelInfo], default_id: str | None) -> RenderableType:
    """The terminal inventory: models by type, then the storage summary."""
    from rich.console import Group
    from rich.text import Text

    from .render import ActionLine, Column, DataTable, KeyValues, Meter, Panel, empty_state, literal

    if not models:
        return Group(empty_state(EMPTY_MESSAGE), literal(EMPTY_HINT, "hint"))
    # The description sits under the ID rather than in a column of its own,
    # so the ID keeps the width it needs and is never folded mid-word.
    columns = [Column("Model"), Column("Status"), Column("Size", justify="right")]
    body: list[RenderableType] = []
    for model_type, group in _by_type(models).items():
        if body:
            body.append(Text())
        body.append(literal(TYPE_LABELS.get(model_type, model_type), "title"))
        rows: list[list[Cell]] = [
            [model_cell(m), status_cell(m), format_size(*size_of(m))] for m in group
        ]
        body.append(DataTable(columns, rows))

    stats = inventory_stats(models)
    storage: list[RenderableType] = []
    if stats.local:
        percent = 100 * stats.downloaded / stats.local
        value = f"{stats.downloaded}/{stats.local}"
        storage.append(Meter(percent, "Downloaded", value_text=value))
    storage.append(KeyValues(storage_pairs(stats, default_id, models)))
    return Group(
        Panel(Group(*body), "AI models", category="create"),
        Panel(Group(*storage), "Storage", category="create"),
        ActionLine(LIST_ACTIONS),
    )


def emit_inventory(models: Sequence[ModelInfo], default_id: str | None) -> None:
    """Write the inventory as tab-separated records on a pipe, else the panels."""
    from .output import echo_err, plain_field
    from .style import get_caps, make_console

    if not get_caps().is_tty:
        for model in models:
            record = model_record(model)
            fields = (plain_field(record[key]) for key in RECORD_KEYS)
            click.echo("\t".join(fields), color=False)
        if not models:
            echo_err(EMPTY_MESSAGE)
            echo_err(EMPTY_HINT)
        return
    make_console().print(build_inventory(models, default_id))
