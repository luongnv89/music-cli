"""Station and mood browsing for `mc radio list` and `mc mood` (#193).

On a terminal, stations sit under their category with the original index
right-aligned to the widest index, and the moods reflow to the width. Every
cell of a grid is as wide as the widest cell, so several columns are used
only when every full name fits; otherwise there is one column and a name too
long for the line wraps under itself. Names are never truncated, are measured
in display cells, and are printed literally (`[SomaFM]` is not markup).

On a pipe or file the output stays plain text: one station per line with its
full name, and the mood list exactly as before.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import click
from rich.console import Console, ConsoleOptions, Group, RenderableType, RenderResult
from rich.text import Text

from music_cli.cli.render import ActionLine, empty_state, escape_control, literal
from music_cli.cli.style import get_caps, make_console

GAP = 3  # cells between grid columns
INDENT = 2  # cells before each grid row

type Station = Mapping[str, Any]

STATION_ACTIONS = (
    ("mc radio play <number>", "(play a station)"),
    ("mc radio add", "(add your own)"),
)
EMPTY_ACTIONS = (
    ("mc radio add", "(add a station)"),
    ("mc radio update", "(restore the bundled stations)"),
)
MOOD_ACTIONS = (
    ("mc mood <mood>", "(play a mood)"),
    ("mc play --mood <mood>", "(the same, from play)"),
)


def columns_that_fit(cell_width: int, count: int, width: int, gap: int = GAP) -> int:
    """How many cells *cell_width* wide fit side by side in *width*, at least 1."""
    if count <= 1 or cell_width <= 0:
        return 1
    return max(1, min(count, (width + gap) // (cell_width + gap)))


class FlowGrid:
    """Cells row by row in as many equal columns as fit, else one wrapped column.

    A cell is a (prefix, text) pair. In one column a text too long for the
    line wraps and continues under the text, not under the prefix (an index).
    """

    def __init__(self, cells: Sequence[tuple[Text, Text]], cell_width: int | None = None):
        self.cells = list(cells)
        natural = max((p.cell_len + t.cell_len for p, t in self.cells), default=0)
        self.cell_width = max(natural, cell_width or 0)

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        width = max(1, options.max_width - INDENT)
        columns = columns_that_fit(self.cell_width, len(self.cells), width)
        if columns > 1:
            for start in range(0, len(self.cells), columns):
                row = self.cells[start : start + columns]
                line = Text(" " * INDENT, no_wrap=True)
                for n, (prefix, text) in enumerate(row):
                    if n:
                        line.append(" " * GAP)
                    line.append_text(prefix)
                    line.append_text(text)
                    if n < len(row) - 1:  # no trailing spaces after the last cell
                        line.append(" " * (self.cell_width - prefix.cell_len - text.cell_len))
                yield line
            return
        for prefix, text in self.cells:
            room = max(1, width - prefix.cell_len)
            pieces = text.wrap(console, room, overflow="fold") if text.plain else [Text()]
            for n, piece in enumerate(pieces):
                line = Text(" " * INDENT, no_wrap=True)
                line.append_text(prefix if n == 0 else Text(" " * prefix.cell_len))
                piece.rstrip()  # wrap leaves the space at each break
                line.append_text(piece)
                yield line


def group_by_category(stations: Sequence[Station]) -> dict[str, list[Station]]:
    """Stations per category, in the order each category first appears."""
    groups: dict[str, list[Station]] = {}
    for station in stations:
        groups.setdefault(str(station["category"]), []).append(station)
    return groups


def _index_width(stations: Sequence[Station]) -> int:
    return max((len(str(station["index"])) for station in stations), default=1)


def _station_cell(station: Station, index_width: int) -> tuple[Text, Text]:
    prefix = Text(f"{station['index']:>{index_width}}. ", style="hint")
    return prefix, literal(station["name"])


def build_station_list(stations: Sequence[Station], radios_file: Path | str) -> RenderableType:
    """The terminal station browser: categories, original indices, full names."""
    if not stations:
        return empty_state(f"No stations configured. Add stations to: {radios_file}", EMPTY_ACTIONS)
    index_width = _index_width(stations)
    groups = {
        category: [_station_cell(station, index_width) for station in group]
        for category, group in group_by_category(stations).items()
    }
    # One cell width for every category, so the columns line up down the list.
    cell_width = max(p.cell_len + t.cell_len for cells in groups.values() for p, t in cells)
    parts: list[RenderableType] = [literal("Radio stations", "title"), Text()]
    for category, cells in groups.items():
        header = literal(category, "title")
        header.append(f"  {len(cells)}", style="hint")
        parts.extend([header, FlowGrid(cells, cell_width), Text()])
    parts.append(literal(f"Total: {len(stations)} station(s)", "hint"))
    parts.append(ActionLine(STATION_ACTIONS))
    return Group(*parts)


def echo_station_lines(stations: Sequence[Station], radios_file: Path | str) -> None:
    """Plain station text for a pipe or file: one full name per line."""
    if not stations:
        click.echo(f"No stations configured. Add stations to: {radios_file}")
        click.echo("Or run: mc radio add")
        return
    index_width = _index_width(stations)
    click.echo("Available radio stations:\n")
    for category, group in group_by_category(stations).items():
        click.echo(f"  [{escape_control(category)}]")
        for station in group:
            name = escape_control(str(station["name"]))
            click.echo(f"    {station['index']:>{index_width}}. {name}")
        click.echo()
    click.echo(f"Total: {len(stations)} station(s)")
    click.echo("Play with: mc radio play <number>")


def emit_station_list(stations: Sequence[Station], radios_file: Path | str) -> None:
    """Write the station list for the current stdout."""
    if get_caps().is_tty:
        make_console().print(build_station_list(stations, radios_file))
    else:
        echo_station_lines(stations, radios_file)


def build_mood_list(moods: Sequence[str]) -> RenderableType:
    """The terminal mood list: every mood id, reflowed to the width."""
    parts: list[RenderableType] = [literal("Available moods:", "title")]
    if not moods:
        parts.append(
            empty_state("No moods available.", (("mc play", "(radio for the time of day)"),))
        )
        return Group(*parts)
    parts.append(FlowGrid([(Text(), literal(mood)) for mood in moods]))
    parts.extend([Text(), ActionLine(MOOD_ACTIONS)])
    return Group(*parts)


def emit_mood_list(moods: Sequence[str]) -> None:
    """Write the mood list for the current stdout; a pipe gets the plain list."""
    if get_caps().is_tty:
        make_console().print(build_mood_list(moods))
        return
    click.echo("Available moods:")
    for mood in moods:
        click.echo(f"  - {mood}")
    click.echo("\nPlay directly: mc mood <mood>")
    click.echo("Or use with: mc play --mood <mood>")
