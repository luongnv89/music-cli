"""Responsive rendering components (issue #188).

Every component renders through render_text() with explicit capabilities, so
the results never depend on the terminal, CI variables or encoding the suite
runs under. Widths are checked in display cells at 120, 80, 60, 40 and 24
columns.
"""

from __future__ import annotations

import io
import re
import sys
from collections import Counter

import pytest
from rich.cells import cell_len
from rich.console import Group
from rich.text import Text

from music_cli.cli import progress as progress_mod
from music_cli.cli.progress import DelayedProgress, format_elapsed
from music_cli.cli.render import (
    ActionLine,
    Column,
    DataTable,
    ErrorMessage,
    KeyValues,
    Meter,
    Panel,
    display_width,
    empty_state,
    escape_control,
    literal,
    print_error,
    render_text,
)
from music_cli.cli.style import ColorTier, TerminalCaps, make_console

WIDTHS = [120, 80, 60, 40, 24]
ESC = "\x1b"
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TL, TR, BL, BR, H, V = "\u256d", "\u256e", "\u2570", "\u256f", "\u2500", "\u2502"
NOTCH_L, NOTCH_R = "\u2524", "\u251c"
BOX = set(TL + TR + BL + BR + H + V + NOTCH_L + NOTCH_R)
FULL, EMPTY, ARROW, CROSS = "\u2588", "\u2591", "\u2192", "\u2717"

LONG_URL = (
    "https://stream.example.com/very/long/path/to/a/radio/stream/that/never/ends"
    "?token=abcdefghijklmnopqrstuvwxyz0123456789"
)
PROMPT = (
    "a slow, warm lo-fi beat with vinyl crackle, soft rain on the window and a "
    "distant piano playing in a minor key late at night"
)
CJK_NAME = "\u6771\u4eac\u30e9\u30b8\u30aa Tokyo Lo-Fi"
ACCENTED = "Caf\u00e9 del Mar \u2014 \u0395\u03bb\u03bb\u03b7\u03bd\u03b9\u03ba\u03ac"
MARKUP = "[bold]Not bold[/bold] :smile:"
HOSTILE = "Evil\x1b[31mRed\x07"


def caps(width: int, *, unicode: bool = True, tier: ColorTier = ColorTier.MONO) -> TerminalCaps:
    return TerminalCaps(color_tier=tier, unicode=unicode, width=width, is_tty=False)


def lines(renderable, width: int, **kwargs) -> list[str]:
    return render_text(renderable, caps(width, **kwargs)).splitlines()


def flat(text_lines: list[str]) -> str:
    """The rendered characters without whitespace or box-drawing borders."""
    return "".join(ch for ch in "".join(text_lines) if not ch.isspace() and ch not in BOX)


def squash(value: str) -> str:
    return "".join(value.split())


COLUMNS = [
    Column("#", justify="right"),
    Column("Name"),
    Column("State"),
    Column("Category", priority=1),
    Column("URL", priority=2),
]
ROWS = [
    (1, CJK_NAME, "playing", "lofi", LONG_URL),
    (2, MARKUP, "stopped", "chill", "http://x.example/a"),
    (3, ACCENTED, "error", "jazz", "http://y.example/b"),
]


def dashboard() -> Panel:
    body = Group(
        KeyValues([("Source", "radio"), ("URL", LONG_URL), ("Prompt", PROMPT)]),
        Meter(0, "Volume"),
        Meter(50, "Volume"),
        Meter(100, "Volume"),
        DataTable(COLUMNS, ROWS, title_columns=(0, 1)),
        empty_state("No stations yet.", [("mc radio add", "add a station"), ("mc radio list", "")]),
        ErrorMessage(HOSTILE, "Run mc daemon start"),
    )
    return Panel(body, "Now playing", category="playback")


# ---------------------------------------------------------------------------
# AC3 - display cells, wrapping, literal user text, control characters
# ---------------------------------------------------------------------------


class TestWidthMatrix:
    @pytest.mark.parametrize("width", WIDTHS)
    @pytest.mark.parametrize("unicode", [True, False], ids=["unicode", "ascii"])
    def test_no_line_exceeds_the_width_in_display_cells(self, width: int, unicode: bool) -> None:
        for line in lines(dashboard(), width, unicode=unicode):
            assert cell_len(line) <= width, line

    @pytest.mark.parametrize("width", WIDTHS)
    def test_coloured_output_fits_once_escapes_are_stripped(self, width: int) -> None:
        out = render_text(dashboard(), caps(width, tier=ColorTier.TRUECOLOR))
        assert ESC in out
        for line in ANSI.sub("", out).splitlines():
            assert cell_len(line) <= width, line

    @pytest.mark.parametrize("width", WIDTHS)
    @pytest.mark.parametrize("value", [LONG_URL, PROMPT, CJK_NAME, ACCENTED, MARKUP])
    def test_long_and_international_values_survive_whole(self, width: int, value: str) -> None:
        out = lines(dashboard(), width)
        assert squash(value) in flat(out)
        assert "\u2026" not in "".join(out)

    @pytest.mark.parametrize("width", WIDTHS)
    def test_markup_in_user_text_renders_literally(self, width: int) -> None:
        out = render_text(dashboard(), caps(width, tier=ColorTier.TRUECOLOR))
        assert squash(MARKUP) in flat(ANSI.sub("", out).splitlines())

    @pytest.mark.parametrize("width", WIDTHS)
    def test_control_characters_are_escaped_not_emitted(self, width: int) -> None:
        out = render_text(dashboard(), caps(width))
        assert ESC not in out
        assert "\x07" not in out
        assert squash("Evil\\x1b[31mRed\\x07") in flat(out.splitlines())


class TestLiteralText:
    @pytest.mark.parametrize(
        ("raw", "shown"),
        [
            ("plain", "plain"),
            ("a\nb", "a\\nb"),
            ("a\tb\rc", "a\\tb\\rc"),
            ("\x1b[2J", "\\x1b[2J"),
            ("del\x7f", "del\\x7f"),
            ("csi\x9b", "csi\\x9b"),
            ("rtl\u202eevil", "rtl\\" + "u202eevil"),
            ("line\u2028sep", "line\\" + "u2028sep"),
            (CJK_NAME, CJK_NAME),
            (ACCENTED, ACCENTED),
        ],
    )
    def test_escape_control(self, raw: str, shown: str) -> None:
        assert escape_control(raw) == shown

    def test_literal_never_parses_markup(self) -> None:
        text = literal("[red]x[/red]")
        assert text.plain == "[red]x[/red]"
        assert text.spans == []

    def test_literal_handles_none_numbers_and_trusted_text(self) -> None:
        trusted = Text("ok", style="bold")
        assert literal(None).plain == ""
        assert literal(42).plain == "42"
        assert literal(trusted) is trusted

    def test_display_width_counts_wide_characters_twice(self) -> None:
        assert display_width("\u6771\u4eac") == 4
        assert display_width("abc") == 3
        assert display_width(Text("ab\nabcd")) == 4


# ---------------------------------------------------------------------------
# AC1 - rounded notched panels, right-aligned values, meters with numbers
# ---------------------------------------------------------------------------


class TestPanel:
    @pytest.mark.parametrize("width", [120, 80, 60, 40, 30])
    def test_rounded_notched_frame(self, width: int) -> None:
        out = lines(Panel("body", "Now playing"), width)
        assert out[0].startswith(TL + H + NOTCH_L + " Now playing " + NOTCH_R + H)
        assert out[0].endswith(TR)
        assert out[1] == V + " body" + " " * (width - 7) + V
        assert out[-1] == BL + H * (width - 2) + BR
        assert all(cell_len(line) == width for line in out)

    def test_ascii_frame(self) -> None:
        out = lines(Panel("body", "Status"), 40, unicode=False)
        assert out[0].startswith("+-| Status |-")
        assert out[0].endswith("+")
        assert out[1].startswith("| body")
        assert out[-1] == "+" + "-" * 38 + "+"

    @pytest.mark.parametrize("width", [29, 24, 20])
    def test_frameless_below_30_columns(self, width: int) -> None:
        out = lines(Panel("body", "Now playing"), width)
        assert out == ["Now playing", "body"]
        assert not BOX & set("".join(out))

    def test_untitled_panel(self) -> None:
        out = lines(Panel("body"), 30)
        assert out[0] == TL + H * 28 + TR

    def test_title_too_long_for_the_border_moves_into_the_body_whole(self) -> None:
        title = "A really very extremely long station name that will not fit"
        out = lines(Panel("body", title), 40)
        assert set(out[0]) <= {TL, H, TR}
        assert squash(title) in flat(out)

    def test_user_title_is_literal(self) -> None:
        out = lines(Panel("x", "[bold]t[/bold]\x1b"), 40)
        assert "[bold]t[/bold]\\x1b" in out[0]

    def test_category_sets_the_border_colour(self) -> None:
        out = render_text(Panel("x", "t", category="playback"), caps(40, tier=ColorTier.STANDARD))
        assert "\x1b[36m" in out  # cyan, the playback border role

    def test_nested_panel_uses_the_inner_width(self) -> None:
        out = lines(Panel(Panel("inner", "In"), "Out"), 40)
        assert all(cell_len(line) == 40 for line in out)
        assert out[1].startswith(V + " " + TL + H + NOTCH_L + " In " + NOTCH_R)


class TestKeyValues:
    @pytest.mark.parametrize("width", WIDTHS)
    def test_values_are_right_aligned(self, width: int) -> None:
        out = lines(KeyValues([("Source", "radio"), ("Volume", "50%")]), width)
        assert out == [
            "Source" + " " * (width - 11) + "radio",
            "Volume" + " " * (width - 9) + "50%",
        ]

    def test_long_value_wraps_under_its_key(self) -> None:
        out = lines(KeyValues([("URL", LONG_URL)]), 40)
        assert out[0] == "URL"
        assert all(line.startswith("  ") for line in out[1:])
        assert squash(LONG_URL) == flat(out[1:])

    def test_keys_and_values_are_literal(self) -> None:
        out = lines(KeyValues([("[b]k[/b]", "[i]v[/i]")]), 40)
        assert out[0].startswith("[b]k[/b]")
        assert out[0].endswith("[i]v[/i]")


class TestMeter:
    @pytest.mark.parametrize("width", WIDTHS)
    @pytest.mark.parametrize("percent", [0, 50, 100])
    def test_numeric_value_always_shows(self, width: int, percent: int) -> None:
        out = lines(Meter(percent, "Volume"), width)
        assert out[-1].endswith(f"{percent}%")
        assert all(cell_len(line) <= width for line in out)

    @pytest.mark.parametrize(("percent", "full"), [(0, 0), (50, 20), (100, 40)])
    def test_bar_fill(self, percent: int, full: int) -> None:
        (line,) = lines(Meter(percent, "Volume"), 80)
        assert line.count(FULL) == full
        assert line.count(EMPTY) == 40 - full
        assert len(line) == 80

    def test_ascii_bar(self) -> None:
        (line,) = lines(Meter(50), 30, unicode=False)
        assert line.endswith("#" * 12 + "-" * 13 + "  50%")

    @pytest.mark.parametrize(
        ("percent", "shown"), [(-5, "0%"), (150, "100%"), (float("nan"), "0%")]
    )
    def test_out_of_range_values_clamp(self, percent: float, shown: str) -> None:
        assert lines(Meter(percent), 40)[0].endswith(f" {shown}")

    def test_value_text_replaces_the_percentage(self) -> None:
        assert lines(Meter(60, "Models", value_text="3/5"), 40)[0].endswith(" 3/5")

    def test_long_label_moves_above_the_bar(self) -> None:
        out = lines(Meter(50, "A very long track title for a narrow meter"), 24)
        assert out[-1].endswith("50%")
        assert squash("A very long track title for a narrow meter") in flat(out[:-1])

    def test_oversized_value_text_wraps_instead_of_being_cut(self) -> None:
        value = "1234567890" * 3
        out = lines(Meter(50, value_text=value), 24)
        assert flat(out) == value
        assert all(cell_len(line) <= 24 for line in out)

    def test_no_room_for_a_bar_still_shows_the_number(self) -> None:
        assert lines(Meter(50, max_bar=0), 24) == [" 50%"]

    def test_colour_follows_the_meter_roles(self) -> None:
        out = render_text(Meter(90), caps(40, tier=ColorTier.STANDARD))
        assert "\x1b[31m" in out  # red: meter.high


# ---------------------------------------------------------------------------
# AC2 - hidden-field disclosure at 60+, stacking below 60, frameless below 30
# ---------------------------------------------------------------------------

# Priority-0 tables that only fit by wrapping, with 0 or 1 cells of slack over
# the wrap budget (each column min(natural, 10) wide, plus the gaps). Rich once
# cropped characters from such tables; every character must survive.
WRAP_SLACK_CASES = {
    "ascii-slack0": (
        70,
        [
            [
                "iiaehdjnbkbdbpkjndlfdpnegackdefeijgmmpko",
                "hnf",
                "bnofipecmeci",
                "nkeenepgpkcpnmpnnighbenmopbkjgipkdjbkbdl",
                "odgfnkdc",
                "fng",
            ],
            [
                "lhoailln",
                "jdpgndbjhdhohcddnijihomoflcmkggeihfhhblk",
                "applcdcomonakichocmb",
                "icj",
                "omehbbpopfnl",
                "gildegfjofpe",
            ],
            [
                "cmnmpeljpoeo",
                "kmfkopnj",
                "eaipcmeoniod",
                "chekcpaclagdecbamlhggjjdlladnljoeilickbh",
                "edbokieocdmn",
                "lcgfigcf",
            ],
        ],
    ),
    "ascii-slack1": (
        67,
        [
            [
                "ogklpanhmbmb",
                "cbigcklikbikijacahdp",
                "minpepfajehkkolcgmfh",
                "cbpkfndcicgdnpofheno",
                "djjiil",
                "igohfhhejgkc",
            ]
        ],
    ),
    "cjk-slack0": (
        70,
        [
            [
                "オオ京音楽東",
                "東東東ジ楽京楽ジラ東ラ京東東京オ楽オ京東",
                "オ楽京ジオラ楽楽音東東音",
                "京東ララ京東京ラ東オ音音",
                "楽東楽ラジ音",
                "京オラ東京東楽ジオジ東ジ",
            ],
            [
                "楽ジ音",
                "音オ東音京ジ",
                "ジラ音ラジ東ラ音オラジジ",
                "楽楽楽",
                "音京ジ音ジ京東ジ京ジ東楽",
                "ジオラ",
            ],
        ],
    ),
    "cjk-slack1": (
        81,
        [
            [
                "京楽b楽東音a東ジオ東b京オb音bbオb",
                "bb楽オaオラbaラ",
                "オ東楽東",
                "楽楽オ東京京東楽",
                "aオ音a音楽",
                "京a音ラ楽ラ東ラオ音ラオ楽オbオ楽オ楽音",
                "ジa楽楽京京ラジラジ東京オラa京楽ラ東京",
            ],
            [
                "東bジb楽音東京b楽",
                "オオ",
                "a東ジ京",
                "京aオba楽京a京ラ",
                "ジラbオ楽bオabジ",
                "a京東音オ東ba",
                "京ジbオオジ",
            ],
        ],
    ),
}


def visible_chars(value: str) -> Counter[str]:
    """Every rendered character except whitespace and frame glyphs, with counts."""
    return Counter(ch for ch in value if not ch.isspace() and ch not in BOX)


class TestDataTable:
    def test_wide_table_shows_every_column(self) -> None:
        table = DataTable(COLUMNS, [(1, "Lo-Fi", "playing", "lofi", "http://a")])
        out = lines(table, 80)
        assert out[0].split() == ["#", "Name", "State", "Category", "URL"]
        assert "Hidden" not in "\n".join(out)

    @pytest.mark.parametrize("width", [120, 80, 60])
    def test_lowest_priority_columns_hide_and_are_disclosed(self, width: int) -> None:
        out = lines(DataTable(COLUMNS, ROWS), width)
        assert out[0].split()[:3] == ["#", "Name", "State"]
        assert out[-1] == "Hidden at this width: URL"
        for name in (CJK_NAME, MARKUP, ACCENTED):
            assert squash(name) in flat(out)

    def test_hides_in_priority_order(self) -> None:
        table = DataTable(COLUMNS, ROWS)
        assert table.layout(80, 60) == ("table", [0, 1, 2, 3])
        assert table.layout(80, 40) == ("table", [0, 1, 2])

    def test_priority_zero_columns_wrap_rather_than_hide(self) -> None:
        cols = [Column("Name"), Column("State")]
        rows = [("x" * 80, "playing")]
        assert DataTable(cols, rows).layout(80, 60) == ("table", [0, 1])
        out = lines(DataTable(cols, rows), 60)
        assert flat(out).count("x") == 80
        assert "playing" in flat(out)

    @pytest.mark.parametrize("width, rows", WRAP_SLACK_CASES.values(), ids=WRAP_SLACK_CASES)
    def test_wrapped_table_keeps_every_character(self, width: int, rows) -> None:
        cols = [Column(f"H{i}") for i in range(len(rows[0]))]
        table = DataTable(cols, rows)
        natural = [
            max(display_width(col.header), *(display_width(row[i]) for row in rows))
            for i, col in enumerate(cols)
        ]
        budget = sum(min(n, 10) for n in natural) + 2 * (len(cols) - 1)
        assert table.layout(width, width) == ("table", list(range(len(cols))))
        assert width - budget in (0, 1)
        out = lines(table, width)
        expected = "".join(col.header for col in cols) + "".join("".join(row) for row in rows)
        assert visible_chars("".join(out)) == visible_chars(expected)
        assert all(cell_len(line) <= width for line in out)

    def test_wrapped_table_in_a_panel_keeps_every_character(self) -> None:
        cols = [Column(f"Head{i}") for i in range(5)]
        rows = [["abcdefghijklmnopqrstuvwxyz0123456789ABCD"[i:] + str(i) * 5 for i in range(5)]] * 2
        assert DataTable(cols, rows).layout(62, 58) == ("table", list(range(5)))
        out = lines(Panel(DataTable(cols, rows), "Stations"), 62)
        expected = "Stations" + "".join(c.header for c in cols) + "".join("".join(r) for r in rows)
        assert visible_chars("".join(out)) == visible_chars(expected)
        assert all(cell_len(line) <= 62 for line in out)

    def test_all_optional_columns_never_hide_the_last_one(self) -> None:
        cols = [Column("Name", priority=1), Column("URL", priority=2)]
        table = DataTable(cols, [("x" * 70, LONG_URL)])
        assert table.layout(80, 60) == ("table", [0])
        out = lines(table, 60)
        assert flat(out).count("x") == 70
        assert out[-1] == "Hidden at this width: URL"

    def test_wide_terminal_stacks_when_essentials_cannot_fit(self) -> None:
        cols = [Column(f"Field{i}") for i in range(8)]
        assert DataTable(cols, [["value"] * 8]).layout(80, 60)[0] == "stacked"

    @pytest.mark.parametrize("width", [40, 24])
    def test_narrow_tables_stack_with_every_field(self, width: int) -> None:
        out = lines(DataTable(COLUMNS, ROWS, title_columns=(0, 1)), width)
        text = flat(out)
        for row in ROWS:
            for value in row:
                assert squash(str(value)) in text
        for column in COLUMNS[2:]:
            assert sum(line.strip().startswith(column.header) for line in out) == len(ROWS)
        assert "Hidden" not in "\n".join(out)
        assert all(cell_len(line) <= width for line in out)

    def test_narrow_table_that_fits_stays_a_table(self) -> None:
        out = lines(DataTable([Column("#"), Column("Name")], [(1, "Jazz")]), 24)
        assert out[0].split() == ["#", "Name"]

    def test_stacked_record_titles_hold_the_full_name(self) -> None:
        out = lines(DataTable(COLUMNS, ROWS, title_columns=(0, 1)), 40)
        assert out[0] == "1 " + CJK_NAME

    def test_frameless_below_30(self) -> None:
        out = lines(Panel(DataTable(COLUMNS, ROWS), "Stations"), 24)
        assert not BOX & set("".join(out))
        assert out[0] == "Stations"

    def test_rows_must_match_columns(self) -> None:
        with pytest.raises(ValueError, match="2 cells for 5 columns"):
            DataTable(COLUMNS, [(1, "x")])

    def test_right_justified_column(self) -> None:
        cols = [Column("#", justify="right"), Column("Name")]
        out = lines(DataTable(cols, [(1, "a"), (100, "b")]), 40)
        assert out[1].startswith("  1")


class TestActionsEmptyAndErrors:
    def test_actions_pack_onto_one_line_when_they_fit(self) -> None:
        out = lines(ActionLine([("mc play", "start"), ("mc radio", "browse")]), 80)
        assert out == [ARROW + " mc play start   " + ARROW + " mc radio browse"]

    def test_actions_wrap_between_items(self) -> None:
        out = lines(ActionLine([("mc play", "start"), ("mc radio", "browse")]), 24)
        assert out == [ARROW + " mc play start", ARROW + " mc radio browse"]

    def test_ascii_arrow(self) -> None:
        assert lines(ActionLine([("mc play", "")]), 40, unicode=False) == ["-> mc play"]

    def test_empty_state_offers_next_actions(self) -> None:
        out = lines(empty_state("No history yet.", [("mc play", "start radio")]), 40)
        assert out == ["No history yet.", ARROW + " mc play start radio"]

    def test_empty_state_without_actions(self) -> None:
        assert lines(empty_state("Nothing here."), 40) == ["Nothing here."]

    def test_error_with_hint(self) -> None:
        out = lines(ErrorMessage("Daemon not running", "Run: mc daemon start"), 40)
        assert out == [CROSS + " Daemon not running", "  Run: mc daemon start"]

    def test_ascii_error(self) -> None:
        assert lines(ErrorMessage("boom"), 40, unicode=False) == ["Error: boom"]

    def test_print_error_writes_to_stderr_only(self, monkeypatch, capsys) -> None:
        monkeypatch.setenv("COLUMNS", "60")
        print_error("Station [x] not found", "Try mc radio list")
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "Station [x] not found" in captured.err
        assert "Try mc radio list" in captured.err


# ---------------------------------------------------------------------------
# Delayed progress
# ---------------------------------------------------------------------------


class FakeStream(io.StringIO):
    def __init__(self, *, tty: bool):
        super().__init__()
        self._tty = tty

    @property
    def encoding(self):  # type: ignore[override]
        return "utf-8"

    def isatty(self) -> bool:
        return self._tty


class FakeTimer:
    def __init__(self, delay: float, callback) -> None:
        self.delay = delay
        self.callback = callback
        self.started = False
        self.cancelled = False

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True

    def fire(self) -> None:
        if not self.cancelled:
            self.callback()


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def interactive(monkeypatch):
    # Rich reads TERM from the process to spot dumb terminals.
    monkeypatch.setenv("TERM", "xterm-256color")


def progress_for(stream: FakeStream, env: dict[str, str] | None = None, **kwargs):
    timers: list[FakeTimer] = []

    def factory(delay, callback):
        timers.append(FakeTimer(delay, callback))
        return timers[-1]

    console = make_console(stream=stream, env=env or {"TERM": "xterm"}, no_color=False)
    clock = FakeClock()
    bar = DelayedProgress("Generating", console=console, clock=clock, timer=factory, **kwargs)
    return bar, timers, clock


ERASE_LINE = "\x1b[2K"


class TestDelayedProgress:
    @pytest.mark.parametrize(
        ("seconds", "shown"),
        [(0, "0s"), (1.9, "1s"), (65, "1m 05s"), (3723, "1h 02m 03s"), (-3, "0s")],
    )
    def test_format_elapsed(self, seconds: float, shown: str) -> None:
        assert format_elapsed(seconds) == shown

    def test_hidden_before_the_delay(self, interactive) -> None:
        stream = FakeStream(tty=True)
        bar, timers, _ = progress_for(stream)
        with bar:
            assert timers[0].delay == 2.0
            assert timers[0].started and not bar.visible
        assert timers[0].cancelled
        assert stream.getvalue() == ""

    def test_shows_elapsed_after_the_delay_then_clears(self, interactive) -> None:
        stream = FakeStream(tty=True)
        bar, timers, clock = progress_for(stream)
        with bar:
            clock.now += 5
            timers[0].fire()
            assert bar.visible
        assert not bar.visible
        out = stream.getvalue()
        assert "Generating  5s" in ANSI.sub("", out)
        assert ERASE_LINE in out.rsplit("Generating", 1)[1]

    def test_update_changes_the_label(self, interactive) -> None:
        stream = FakeStream(tty=True)
        bar, timers, _ = progress_for(stream)
        with bar:
            bar.update("Saving")
            timers[0].fire()
        assert "Saving" in stream.getvalue()

    @pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
    def test_cleared_on_exception_or_interrupt(self, interactive, error) -> None:
        stream = FakeStream(tty=True)
        bar, timers, _ = progress_for(stream)
        with pytest.raises(error), bar:
            timers[0].fire()
            raise error()
        assert not bar.visible
        assert timers[0].cancelled
        assert ERASE_LINE in stream.getvalue().rsplit("Generating", 1)[1]

    def test_timer_after_exit_shows_nothing(self, interactive) -> None:
        stream = FakeStream(tty=True)
        bar, timers, _ = progress_for(stream)
        with bar:
            pass
        timers[0].callback()
        assert not bar.visible
        assert stream.getvalue() == ""

    @pytest.mark.parametrize(
        ("tty", "env"),
        [(False, {}), (False, {"FORCE_COLOR": "3"}), (True, {"TERM": "dumb"})],
        ids=["pipe", "forced-colour-pipe", "term-dumb"],
    )
    def test_never_shown_off_an_interactive_terminal(self, monkeypatch, tty, env) -> None:
        monkeypatch.setenv("TERM", env.get("TERM", "xterm"))
        stream = FakeStream(tty=tty)
        bar, timers, _ = progress_for(stream, env=env, delay=0)
        with bar:
            bar.show()
            assert not bar.visible
        assert timers == []
        assert stream.getvalue() == ""

    def test_zero_delay_shows_immediately(self, interactive) -> None:
        stream = FakeStream(tty=True)
        bar, timers, _ = progress_for(stream, delay=0)
        with bar:
            assert bar.visible
        assert timers == []

    def test_defaults_to_stderr_and_leaves_stdout_clean(self, capsys) -> None:
        bar = DelayedProgress("Working")
        assert bar.console.file is sys.stderr
        with bar:
            pass
        assert capsys.readouterr().out == ""

    def test_thread_timer_is_a_daemon(self) -> None:
        timer = progress_mod._thread_timer(60, lambda: None)
        assert timer.daemon is True
        timer.cancel()


class TestComposingAnimation:
    """The old ComposingAnimation name now drives DelayedProgress (#200)."""

    @pytest.fixture
    def composing(self, monkeypatch, interactive):
        from music_cli.cli.runtime import ComposingAnimation

        stream = FakeStream(tty=True)
        made = []

        def delayed(label, **kwargs):
            bar, timers, clock = progress_for(stream, **kwargs)
            bar.label = label
            made.append((bar, timers, clock))
            return bar

        monkeypatch.setattr(progress_mod, "DelayedProgress", delayed)
        return ComposingAnimation, stream, made

    def test_hidden_for_two_seconds_then_elapsed_then_cleared(self, composing) -> None:
        animation_cls, stream, made = composing
        with animation_cls():
            bar, timers, clock = made[0]
            assert [timer.delay for timer in timers] == [2.0]
            assert not bar.visible
            clock.now += 7
            timers[0].fire()
            assert bar.visible
        assert not bar.visible
        out = stream.getvalue()
        assert "Composing AI music  7s" in ANSI.sub("", out)
        assert ERASE_LINE in out.rsplit("Composing AI music", 1)[1]

    def test_start_and_stop_still_work(self, composing) -> None:
        animation_cls, stream, made = composing
        animation = animation_cls()
        animation.start()
        made[0][1][0].fire()
        assert made[0][0].visible
        animation.stop()
        assert not made[0][0].visible and made[0][1][0].cancelled

    @pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt])
    def test_cleared_when_the_block_raises(self, composing, error) -> None:
        animation_cls, stream, made = composing
        with pytest.raises(error), animation_cls():
            made[0][1][0].fire()
            raise error()
        assert not made[0][0].visible
        assert ERASE_LINE in stream.getvalue().rsplit("Composing AI music", 1)[1]

    def test_nothing_written_off_a_terminal(self, capsys) -> None:
        from music_cli.cli.runtime import ComposingAnimation

        with ComposingAnimation():
            pass
        assert capsys.readouterr() == ("", "")


class TestProgressAndFail:
    def test_fail_inside_progress_clears_the_line_first(self, interactive, capsys) -> None:
        from music_cli.cli.output import fail

        stream = FakeStream(tty=True)
        bar, timers, _ = progress_for(stream)
        with pytest.raises(SystemExit) as exit_info, bar:
            timers[0].fire()
            fail("daemon not running")
        assert exit_info.value.code == 1
        assert not bar.visible
        assert ERASE_LINE in stream.getvalue().rsplit("Generating", 1)[1]
        assert capsys.readouterr().err == "Error: daemon not running\n"


class TestPlainRichConsole:
    def test_components_fall_back_to_the_consoles_own_capabilities(self) -> None:
        from rich.console import Console

        stream = io.StringIO()
        Console(file=stream, width=40, color_system=None, legacy_windows=False).print(
            Panel(Meter(50), "Plain")
        )
        out = stream.getvalue().splitlines()
        assert out[0].startswith(TL + H + NOTCH_L + " Plain ")
        assert out[1].endswith("50% " + V)
