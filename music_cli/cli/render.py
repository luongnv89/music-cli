"""Responsive btop-inspired rendering components for the mc CLI (#188).

Each component is a Rich renderable that lays itself out for the width it is
given, drawing its colours, glyphs and borders from music_cli.cli.style.

Layout follows the console width in columns:

* 60 and wider: a table keeps the most important columns that fit and names
  the hidden ones in a disclosure line.
* below 60: a table that does not fit becomes stacked records, one block per
  row, with every field kept.
* below 30: panels drop their frames.

User values (station names, URLs, prompts) are never parsed as Rich markup.
literal() wraps them in Text with control characters escaped. Widths are
measured in display cells, so a wide CJK character counts as two. Long values
wrap onto further lines and are never truncated.
"""

from __future__ import annotations

import io
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from rich.cells import cell_len
from rich.console import Console, ConsoleOptions, Group, RenderableType, RenderResult
from rich.padding import Padding
from rich.segment import Segment
from rich.table import Table
from rich.text import Text

from music_cli.cli.style import (
    ColorTier,
    TerminalCaps,
    console_for_caps,
    glyph,
    make_console,
    meter_style,
    panel_box,
)

STACK_BELOW = 60
FRAMELESS_BELOW = 30
METER_MAX_BAR = 40
_METER_MIN_BAR = 5
_COLUMN_GAP = 2  # Table padding (0, 1) without edge padding
_WRAP_MIN = 10  # per-column cells a wrapping table must have room for

type Cell = str | int | float | Text | None

_NAMED_CONTROLS = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}
# Format characters that reorder or split lines: bidi marks, embeddings,
# overrides and isolates, and the Unicode line and paragraph separators.
_FORMAT_CONTROLS = frozenset(
    chr(code)
    for code in (0x200E, 0x200F, 0x2028, 0x2029, *range(0x202A, 0x202F), *range(0x2066, 0x206A))
)


def escape_control(value: str) -> str:
    """Show control characters as visible escapes (ESC becomes \\x1b)."""
    out = []
    for char in value:
        code = ord(char)
        if char in _NAMED_CONTROLS:
            out.append(_NAMED_CONTROLS[char])
        elif code < 0x20 or 0x7F <= code <= 0x9F:
            out.append(f"\\x{code:02x}")
        elif char in _FORMAT_CONTROLS:
            out.append("\\" + f"u{code:04x}")
        else:
            out.append(char)
    return "".join(out)


def literal(value: Cell, style: str = "") -> Text:
    """User text as a literal, escaped, foldable Text; a Text passes through.

    Pass a Text only for output the program itself composed and styled.
    """
    if isinstance(value, Text):
        return value
    plain = "" if value is None else str(value)
    return Text(escape_control(plain), style=style, overflow="fold")


def display_width(value: Cell) -> int:
    """Display cells of the widest line of *value* as it renders."""
    return max(cell_len(line) for line in literal(value).plain.split("\n"))


def _caps_of(console: Console, options: ConsoleOptions) -> TerminalCaps:
    caps = getattr(console, "caps", None)
    if isinstance(caps, TerminalCaps):
        return caps
    tiers = {"truecolor": ColorTier.TRUECOLOR, "256": ColorTier.EIGHT_BIT}
    tier = tiers.get(console.color_system or "", ColorTier.STANDARD)
    return TerminalCaps(
        color_tier=tier if console.color_system else ColorTier.MONO,
        unicode=not options.ascii_only,
        width=console.width,
        is_tty=console.is_terminal,
    )


def render_text(renderable: RenderableType, caps: TerminalCaps) -> str:
    """Render *renderable* for *caps* into a string."""
    buffer = io.StringIO()
    console_for_caps(caps, buffer, legacy_windows=False).print(renderable)
    return buffer.getvalue()


class Panel:
    """A rounded panel with its title set into a notch in the top border.

    Below 30 columns, or when too narrow for a border, it drops the frame and
    prints the title above the body. A title too long for the border is
    printed whole as the first body line instead.
    """

    def __init__(self, body: RenderableType, title: Cell = None, *, category: str | None = None):
        self.body = literal(body) if isinstance(body, str) else body
        self.title = None if title is None else literal(title)
        self.category = category

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        width = options.max_width
        title = None
        if self.title is not None:
            title = self.title.copy()
            title.stylize("title")
        if console.width < FRAMELESS_BELOW or width < 8:
            if title is not None:
                yield title
            yield self.body
            return

        caps = _caps_of(console, options)
        border = console.get_style(
            f"border.{self.category}" if self.category else "border", default="none"
        )
        frame = panel_box(caps)
        body = self.body
        top = Text(frame.top_left + frame.top, style=border, no_wrap=True)
        if title is not None and title.cell_len + 8 <= width:
            top.append(glyph("notch.left", caps) + " ", style=border)
            top.append_text(title)
            top.append(" " + glyph("notch.right", caps), style=border)
        elif title is not None:
            body = Group(title, body)
        top.append(frame.top * (width - 1 - top.cell_len) + frame.top_right, style=border)
        yield from top.render(console)
        yield Segment.line()

        left = Segment(frame.mid_left + " ", border)
        right = Segment(" " + frame.mid_right, border)
        for line in console.render_lines(body, options.update_width(width - 4), pad=True):
            yield left
            yield from line
            yield right
            yield Segment.line()
        yield Segment(frame.bottom_left + frame.bottom * (width - 2) + frame.bottom_right, border)
        yield Segment.line()


class KeyValues:
    """Key-value rows: the key on the left, the value right-aligned.

    A pair too wide for one line puts the value, wrapped, under its key.
    """

    def __init__(self, pairs: Iterable[tuple[Cell, Cell]]):
        self.pairs = [(literal(key, "hint"), literal(value)) for key, value in pairs]

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        width = options.max_width
        for key, value in self.pairs:
            spare = width - key.cell_len - value.cell_len
            if "\n" not in value.plain and spare >= 2:
                line = Text(no_wrap=True)
                line.append_text(key)
                line.append(" " * spare)
                line.append_text(value)
                yield line
            else:
                yield key
                yield Padding(value, (0, 0, 0, 2), expand=False)


class Meter:
    """A green-to-red bar that always shows its numeric value.

    *value_text* replaces the percentage label, e.g. "3/5" for counts. The bar
    shrinks, then disappears, as the width runs out; the number never does.
    """

    def __init__(
        self,
        percent: float,
        label: Cell = None,
        *,
        value_text: Cell = None,
        max_bar: int = METER_MAX_BAR,
    ):
        percent = 0.0 if math.isnan(percent) else float(percent)
        self.percent = min(100.0, max(0.0, percent))
        self.label = None if label is None else literal(label)
        shown = f"{round(self.percent)}%" if value_text is None else value_text
        self.value = literal(shown)
        self.max_bar = max_bar

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        caps = _caps_of(console, options)
        width = options.max_width
        value_w = max(4, self.value.cell_len)
        label = self.label
        label_w = 0 if label is None else label.cell_len + 1
        if label is not None and label_w + _METER_MIN_BAR + 1 + value_w > width:
            yield label  # its own (wrapped) line; the bar goes below
            label, label_w = None, 0
        bar_w = min(self.max_bar, width - label_w - 1 - value_w)
        line = Text(overflow="fold")  # an oversized value wraps, never cut
        if label is not None:
            line.append_text(label)
            line.append(" ")
        if bar_w >= 1:
            filled = round(bar_w * self.percent / 100)
            line.append(" " * (width - label_w - bar_w - 1 - value_w))
            line.append(
                glyph("meter.full", caps) * filled, meter_style(self.percent, caps.color_tier)
            )
            line.append(glyph("meter.empty", caps) * (bar_w - filled), "meter.empty")
            line.append(" ")
        value = self.value.copy()
        value.pad_left(value_w - value.cell_len)
        line.append_text(value)
        yield line


@dataclass(frozen=True)
class Column:
    """A table column. Priority 0 is never hidden; higher numbers hide first."""

    header: str
    priority: int = 0
    justify: Literal["left", "center", "right"] = "left"


class DataTable:
    """A table that hides, wraps or stacks to fit, never losing priority-0 data.

    At 60+ columns the lowest-priority columns are hidden until the rest fit,
    and a dim line names what was hidden. When even the priority-0 columns
    cannot fit, or below 60 columns when the full table does not fit, every
    row becomes a stacked record titled by *title_columns* with every field.
    With *wrap* False, columns that still do not fit stack instead of wrapping
    their cells, so long unbroken values such as hashes keep whole lines.
    """

    def __init__(
        self,
        columns: Sequence[Column],
        rows: Iterable[Sequence[Cell]],
        *,
        title_columns: Sequence[int] = (0,),
        wrap: bool = True,
    ):
        self.columns = list(columns)
        self.wrap = wrap
        self.rows = [[literal(cell) for cell in row] for row in rows]
        for row in self.rows:
            if len(row) != len(self.columns):
                raise ValueError(f"row has {len(row)} cells for {len(self.columns)} columns")
        self.title_columns = list(title_columns)
        self._natural = [
            max([display_width(col.header)] + [display_width(row[i]) for row in self.rows])
            for i, col in enumerate(self.columns)
        ]

    def _fits(self, visible: Sequence[int], width: int, *, wrap: bool = False) -> bool:
        cells = [min(self._natural[i], _WRAP_MIN) if wrap else self._natural[i] for i in visible]
        return sum(cells) + _COLUMN_GAP * (len(cells) - 1) <= width

    def layout(self, console_width: int, width: int) -> tuple[str, list[int]]:
        """("table", visible column indices) or ("stacked", every index)."""
        visible = list(range(len(self.columns)))
        if self._fits(visible, width):
            return "table", visible
        if console_width < STACK_BELOW:
            return "stacked", visible
        optional = [i for i in visible if self.columns[i].priority > 0]
        for i in sorted(optional, key=lambda i: (-self.columns[i].priority, -i)):
            if len(visible) == 1:
                break  # always keep one column; it wraps or stacks instead
            visible.remove(i)
            if self._fits(visible, width):
                return "table", visible
        if self.wrap and self._fits(visible, width, wrap=True):
            return "table", visible
        return "stacked", list(range(len(self.columns)))

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        mode, visible = self.layout(console.width, options.max_width)
        if mode == "stacked":
            yield from self._stacked()
            return
        table = Table(box=None, pad_edge=False, padding=(0, 1), header_style="title")
        for i in visible:
            column = self.columns[i]
            table.add_column(
                literal(column.header),
                justify=column.justify,
                overflow="fold",
            )
        for row in self.rows:
            table.add_row(*(row[i] for i in visible))
        yield table
        hidden = [col.header for i, col in enumerate(self.columns) if i not in visible]
        if hidden:
            yield literal(f"Hidden at this width: {', '.join(hidden)}", "hint")

    def _stacked(self) -> Iterable[RenderableType]:
        for n, row in enumerate(self.rows):
            if n:
                yield Text()
            title = Text(" ").join(row[i] for i in self.title_columns)
            title.stylize("title")
            title.overflow = "fold"
            yield title
            fields = [
                (col.header, row[i])
                for i, col in enumerate(self.columns)
                if i not in self.title_columns
            ]
            yield Padding(KeyValues(fields), (0, 0, 0, 2), expand=False)


class ActionLine:
    """Suggested commands, packed onto as few lines as the width allows."""

    def __init__(self, actions: Sequence[tuple[str, str]]):
        self.actions = list(actions)

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        caps = _caps_of(console, options)
        width = options.max_width
        line = Text(overflow="fold")
        for command, description in self.actions:
            item = Text(glyph("arrow", caps) + " ", style="hint", overflow="fold")
            item.append_text(literal(command, "title"))
            if description:
                item.append(" ")
                item.append_text(literal(description, "hint"))
            if line.cell_len and line.cell_len + 3 + item.cell_len > width:
                yield line
                line = Text(overflow="fold")
            if line.cell_len:
                line.append("   ")
            line.append_text(item)
        if line.cell_len:
            yield line


def empty_state(message: Cell, actions: Sequence[tuple[str, str]] = ()) -> Group:
    """A dim message for an empty collection, followed by what to try next."""
    parts: list[RenderableType] = [literal(message, "hint")]
    if actions:
        parts.append(ActionLine(actions))
    return Group(*parts)


class ErrorMessage:
    """An error line with an optional recovery hint below it."""

    def __init__(self, message: Cell, hint: Cell = None):
        self.message = literal(message)
        self.hint = None if hint is None else literal(hint, "hint")

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        caps = _caps_of(console, options)
        prefix = f"{glyph('error', caps)} " if caps.unicode else "Error: "
        line = Text(prefix, style="error", overflow="fold")
        line.append_text(self.message)
        yield line
        if self.hint is not None:
            yield Padding(self.hint, (0, 0, 0, 2), expand=False)


def print_error(message: Cell, hint: Cell = None, *, console: Console | None = None) -> None:
    """Print an error (and hint) to stderr, or to *console* when given."""
    (console if console is not None else make_console(err=True)).print(ErrorMessage(message, hint))
