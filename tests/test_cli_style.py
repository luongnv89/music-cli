"""Terminal theme and capability detection (issue #187).

Every test passes an explicit environment and a fake stream, so the results
never depend on the terminal, CI variables or encoding the suite runs under.
"""

from __future__ import annotations

import io
import os

import click
import pytest
from rich import box
from rich.style import Style

from music_cli.cli import style
from music_cli.cli.common import _ICON_FALLBACKS
from music_cli.cli.style import (
    CATEGORIES,
    GLYPHS,
    THEME,
    ColorTier,
    StyledConsole,
    TerminalCaps,
    console_for_caps,
    get_caps,
    glyph,
    make_console,
    meter_role,
    meter_style,
    panel_box,
    resolve_caps,
    resolve_width,
    supports_unicode,
)

ESC = "\x1b"
TTY_ENV = {"TERM": "xterm"}


class FakeStream(io.StringIO):
    """A text stream with a chosen TTY state, encoding and file descriptor."""

    def __init__(self, *, tty: bool = False, encoding: str | None = "utf-8", fd: int | None = None):
        super().__init__()
        self._tty = tty
        self._encoding = encoding
        self._fd = fd

    @property
    def encoding(self):  # type: ignore[override]
        return self._encoding

    def isatty(self) -> bool:
        return self._tty

    def fileno(self) -> int:
        if self._fd is None:
            raise io.UnsupportedOperation("fileno")
        return self._fd


def tier(env: dict[str, str], *, tty: bool = True, no_color: bool = False) -> ColorTier:
    return resolve_caps(FakeStream(tty=tty), env=env, no_color=no_color).color_tier


# ---------------------------------------------------------------------------
# AC1 — Rich dependency and semantic roles
# ---------------------------------------------------------------------------


class TestTheme:
    def test_rich_is_a_declared_runtime_dependency(self) -> None:
        import tomllib
        from pathlib import Path

        pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
        deps = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["dependencies"]
        assert any(dep.split(">")[0].split("=")[0].strip() == "rich" for dep in deps)

    def test_default_text_is_unstyled(self) -> None:
        assert THEME.styles["text"] == Style.null()

    def test_title_is_bold_and_hint_is_dim(self) -> None:
        assert THEME.styles["title"].bold is True
        assert THEME.styles["hint"].dim is True

    @pytest.mark.parametrize("category", CATEGORIES)
    def test_every_category_has_a_coloured_border(self, category: str) -> None:
        assert THEME.styles[f"border.{category}"].color is not None

    @pytest.mark.parametrize(
        ("role", "colour"),
        [("meter.low", "green"), ("meter.mid", "yellow"), ("meter.high", "red")],
    )
    def test_meter_roles_run_green_yellow_red(self, role: str, colour: str) -> None:
        assert THEME.styles[role].color.name == colour

    def test_theme_does_not_inherit_rich_defaults(self) -> None:
        assert "repr.number" not in THEME.styles

    @pytest.mark.parametrize(
        ("percent", "role"),
        [
            (-5, "meter.low"),
            (0, "meter.low"),
            (49.9, "meter.low"),
            (50, "meter.mid"),
            (79.9, "meter.mid"),
            (80, "meter.high"),
            (100, "meter.high"),
            (150, "meter.high"),
        ],
    )
    def test_meter_role_thresholds(self, percent: float, role: str) -> None:
        assert meter_role(percent) == role

    def test_truecolor_meter_is_a_green_yellow_red_gradient(self) -> None:
        assert meter_style(0, ColorTier.TRUECOLOR) == "#00c800"
        assert meter_style(50, ColorTier.TRUECOLOR) == "#ffc800"
        assert meter_style(100, ColorTier.TRUECOLOR) == "#ff0000"
        assert meter_style(200, ColorTier.TRUECOLOR) == "#ff0000"

    @pytest.mark.parametrize("lower", [ColorTier.EIGHT_BIT, ColorTier.STANDARD, ColorTier.MONO])
    def test_lower_tiers_use_the_three_meter_roles(self, lower: ColorTier) -> None:
        assert meter_style(10, lower) == "meter.low"
        assert meter_style(60, lower) == "meter.mid"
        assert meter_style(90, lower) == "meter.high"


# ---------------------------------------------------------------------------
# AC2 — colour tiers and glyphs, per stream
# ---------------------------------------------------------------------------


class TestColorTier:
    @pytest.mark.parametrize("colorterm", ["truecolor", "24bit", "TrueColor"])
    def test_colorterm_gives_truecolor(self, colorterm: str) -> None:
        assert tier({"TERM": "xterm-256color", "COLORTERM": colorterm}) is ColorTier.TRUECOLOR

    def test_windows_terminal_gives_truecolor(self) -> None:
        assert tier({"WT_SESSION": "abc"}) is ColorTier.TRUECOLOR

    def test_256color_term(self) -> None:
        assert tier({"TERM": "screen-256color"}) is ColorTier.EIGHT_BIT

    @pytest.mark.parametrize("env", [{"TERM": "xterm"}, {"TERM": "linux"}, {}])
    def test_other_terminals_get_16_colours(self, env: dict[str, str]) -> None:
        assert tier(env) is ColorTier.STANDARD

    def test_pipe_is_monochrome(self) -> None:
        env = {"TERM": "xterm-256color", "COLORTERM": "truecolor"}
        assert tier(env, tty=False) is ColorTier.MONO

    def test_term_dumb_is_monochrome(self) -> None:
        assert tier({"TERM": "dumb", "COLORTERM": "truecolor"}) is ColorTier.MONO

    @pytest.mark.parametrize("value", ["1", "true", "anything"])
    def test_no_color_disables_colour(self, value: str) -> None:
        assert tier({**TTY_ENV, "NO_COLOR": value}) is ColorTier.MONO

    def test_empty_no_color_is_ignored(self) -> None:
        assert tier({**TTY_ENV, "NO_COLOR": ""}) is ColorTier.STANDARD

    def test_no_color_flag_disables_colour(self) -> None:
        assert tier({"COLORTERM": "truecolor"}, no_color=True) is ColorTier.MONO

    @pytest.mark.parametrize(
        ("level", "expected"),
        [("1", ColorTier.STANDARD), ("2", ColorTier.EIGHT_BIT), ("3", ColorTier.TRUECOLOR)],
    )
    def test_force_color_levels_apply_to_pipes(self, level: str, expected: ColorTier) -> None:
        assert tier({"FORCE_COLOR": level}, tty=False) is expected

    @pytest.mark.parametrize("value", ["0", "false", "no", "OFF"])
    def test_force_color_off_values_disable_colour(self, value: str) -> None:
        assert tier({"TERM": "xterm-256color", "FORCE_COLOR": value}) is ColorTier.MONO

    def test_force_color_without_level_uses_detected_tier(self) -> None:
        assert tier({"FORCE_COLOR": "yes"}, tty=False) is ColorTier.STANDARD
        env = {"FORCE_COLOR": "true", "COLORTERM": "truecolor"}
        assert tier(env, tty=False) is ColorTier.TRUECOLOR

    def test_empty_force_color_is_ignored(self) -> None:
        assert tier({"FORCE_COLOR": ""}, tty=False) is ColorTier.MONO

    def test_force_color_beats_term_dumb(self) -> None:
        assert tier({"TERM": "dumb", "FORCE_COLOR": "2"}) is ColorTier.EIGHT_BIT

    def test_no_color_beats_force_color(self) -> None:
        assert tier({"NO_COLOR": "1", "FORCE_COLOR": "3"}, tty=False) is ColorTier.MONO

    def test_no_color_flag_beats_force_color(self) -> None:
        assert tier({"FORCE_COLOR": "3"}, tty=False, no_color=True) is ColorTier.MONO

    def test_no_color_flag_read_from_click_context(self) -> None:
        with root_context(no_color=True):
            caps = resolve_caps(FakeStream(tty=True), env={"COLORTERM": "truecolor"})
        assert caps.color_tier is ColorTier.MONO
        assert caps.unicode is False

    def test_flag_is_read_from_the_root_command(self) -> None:
        with root_context(no_color=True) as root:
            with click.Context(click.Command("status"), parent=root):
                assert tier_from_context() is ColorTier.MONO

    def test_click_context_without_flag_keeps_colour(self) -> None:
        with root_context(no_color=False):
            assert tier_from_context() is ColorTier.TRUECOLOR
        with click.Context(click.Command("mc")):  # no --no-color parameter at all
            assert tier_from_context() is ColorTier.TRUECOLOR

    def test_context_does_not_leak_process_no_color_into_injected_env(self, monkeypatch) -> None:
        # app.py folds the process NO_COLOR into ctx.obj["no_color"]; only the
        # raw flag may count, so an injected env stays authoritative.
        monkeypatch.setenv("NO_COLOR", "1")
        ctx = root_context(no_color=False)
        ctx.obj = {"no_color": True}
        with ctx:
            assert tier_from_context() is ColorTier.TRUECOLOR

    def test_stream_without_isatty_is_not_a_terminal(self) -> None:
        class Bare:
            encoding = "utf-8"

        caps = resolve_caps(Bare(), env={"COLORTERM": "truecolor"}, no_color=False)  # type: ignore[arg-type]
        assert caps.is_tty is False
        assert caps.color_tier is ColorTier.MONO

    def test_closed_stream_is_not_a_terminal(self) -> None:
        stream = io.StringIO()
        stream.close()
        assert resolve_caps(stream, env={}, no_color=False).is_tty is False


def root_context(*, no_color: bool) -> click.Context:
    ctx = click.Context(click.Command("mc"))
    ctx.params = {"no_color": no_color}
    return ctx


# One environment per colour tier a terminal can report.
TIER_ENVS = [{"COLORTERM": "truecolor"}, {"TERM": "xterm-256color"}, {"TERM": "xterm"}]


def tier_from_context() -> ColorTier:
    return resolve_caps(FakeStream(tty=True), env={"COLORTERM": "truecolor"}).color_tier


class TestGlyphs:
    @pytest.mark.parametrize("encoding", ["utf-8", "UTF8", "utf_8", "utf-16"])
    def test_unicode_encodings(self, encoding: str) -> None:
        assert supports_unicode(encoding) is True

    @pytest.mark.parametrize("encoding", ["ascii", "latin-1", "cp1252", "cp437", None, "", "bogus"])
    def test_non_unicode_or_unknown_encodings_fall_back_to_ascii(self, encoding) -> None:
        assert supports_unicode(encoding) is False

    def test_glyph_forms(self) -> None:
        uni = TerminalCaps(ColorTier.MONO, unicode=True, width=80, is_tty=False)
        asc = TerminalCaps(ColorTier.TRUECOLOR, unicode=False, width=80, is_tty=True)
        assert glyph("play", uni) == "\u25b6"
        assert glyph("play", asc) == "[playing]"
        for name, (_, ascii_form) in GLYPHS.items():
            assert glyph(name, asc) == ascii_form
            assert ascii_form.isascii()

    def test_status_glyph_ascii_matches_existing_no_color_labels(self) -> None:
        # The --no-color contract prints word labels; the theme must not regress to punctuation.
        shared = {
            name: ascii_form
            for name, (unicode_form, ascii_form) in GLYPHS.items()
            if unicode_form in _ICON_FALLBACKS
        }
        assert set(shared) == {"play", "pause", "stop", "next", "warning"}
        for name, ascii_form in shared.items():
            assert ascii_form == _ICON_FALLBACKS[GLYPHS[name][0]]
        assert shared["play"] == "[playing]"
        assert shared["warning"] == "[warning]"

    def test_panel_box_follows_glyph_set(self) -> None:
        uni = TerminalCaps(ColorTier.MONO, unicode=True, width=80, is_tty=False)
        asc = TerminalCaps(ColorTier.MONO, unicode=False, width=80, is_tty=False)
        assert panel_box(uni) is box.ROUNDED
        assert panel_box(asc) is box.ASCII

    @pytest.mark.parametrize("tier_env", TIER_ENVS, ids=lambda e: ",".join(e.values()))
    @pytest.mark.parametrize(
        ("env", "tty"),
        [({}, False), ({"TERM": "dumb"}, True), ({"FORCE_COLOR": "0"}, True)],
        ids=["pipe", "term-dumb", "force-color-0"],
    )
    def test_monochrome_keeps_unicode_glyphs(self, env, tty: bool, tier_env) -> None:
        caps = resolve_caps(
            FakeStream(tty=tty, encoding="utf-8"), env={**tier_env, **env}, no_color=False
        )
        assert (caps.color_tier, caps.unicode) == (ColorTier.MONO, True)

    @pytest.mark.parametrize("tier_env", TIER_ENVS, ids=lambda e: ",".join(e.values()))
    @pytest.mark.parametrize("tty", [True, False], ids=["tty", "pipe"])
    def test_no_color_selects_ascii_under_every_tier(self, tier_env, tty: bool) -> None:
        utf8 = FakeStream(tty=tty, encoding="utf-8")
        flag = resolve_caps(utf8, env=tier_env, no_color=True)
        env_var = resolve_caps(utf8, env={**tier_env, "NO_COLOR": "1"}, no_color=False)
        assert (flag.color_tier, flag.unicode) == (ColorTier.MONO, False)
        assert (env_var.color_tier, env_var.unicode) == (ColorTier.MONO, False)

    @pytest.mark.parametrize(
        ("tier_env", "expected"),
        [
            ({"COLORTERM": "truecolor"}, ColorTier.TRUECOLOR),
            ({"TERM": "xterm-256color"}, ColorTier.EIGHT_BIT),
            ({"TERM": "xterm"}, ColorTier.STANDARD),
        ],
        ids=["truecolor", "256", "16"],
    )
    def test_colour_tiers_keep_unicode_glyphs(self, tier_env, expected) -> None:
        caps = resolve_caps(FakeStream(tty=True, encoding="utf-8"), env=tier_env, no_color=False)
        assert (caps.color_tier, caps.unicode) == (expected, True)

    def test_colour_with_ascii_encoding_uses_ascii_glyphs(self) -> None:
        caps = resolve_caps(
            FakeStream(tty=True, encoding="ascii"), env={"COLORTERM": "truecolor"}, no_color=False
        )
        assert (caps.color_tier, caps.unicode) == (ColorTier.TRUECOLOR, False)

    def test_no_color_also_selects_ascii_glyphs(self) -> None:
        # The existing --no-color contract: "Disable emoji/unicode symbols".
        utf8 = FakeStream(tty=True, encoding="utf-8")
        assert resolve_caps(utf8, env={"NO_COLOR": "1"}, no_color=False).unicode is False
        assert resolve_caps(utf8, env={}, no_color=True).unicode is False
        assert resolve_caps(utf8, env={"NO_COLOR": ""}, no_color=False).unicode is True

    def test_stdout_and_stderr_resolve_independently(self) -> None:
        env = {"TERM": "xterm-256color", "COLUMNS": "100"}
        stdout = FakeStream(tty=False, encoding="ascii")  # piped to a file
        stderr = FakeStream(tty=True, encoding="utf-8")  # still the terminal
        out_caps = resolve_caps(stdout, env=env, no_color=False)
        err_caps = resolve_caps(stderr, env=env, no_color=False)
        assert out_caps == TerminalCaps(ColorTier.MONO, unicode=False, width=100, is_tty=False)
        assert err_caps == TerminalCaps(ColorTier.EIGHT_BIT, unicode=True, width=100, is_tty=True)

    def test_get_caps_reads_the_current_streams(self, monkeypatch) -> None:
        monkeypatch.setattr("sys.stdout", FakeStream(tty=False, encoding="ascii"))
        monkeypatch.setattr("sys.stderr", FakeStream(tty=True, encoding="utf-8"))
        monkeypatch.setenv("TERM", "xterm")
        for name in ("NO_COLOR", "FORCE_COLOR", "COLORTERM", "WT_SESSION"):
            monkeypatch.delenv(name, raising=False)
        assert get_caps().color_tier is ColorTier.MONO
        assert get_caps().unicode is False
        assert get_caps(err=True).color_tier is ColorTier.STANDARD
        assert get_caps(err=True).unicode is True

    def test_environment_is_read_at_call_time(self, monkeypatch) -> None:
        monkeypatch.delenv("FORCE_COLOR", raising=False)
        monkeypatch.setenv("NO_COLOR", "1")
        assert resolve_caps(FakeStream(tty=True), no_color=False).color_tier is ColorTier.MONO
        monkeypatch.setenv("NO_COLOR", "")
        monkeypatch.setenv("TERM", "xterm-256color")
        monkeypatch.delenv("COLORTERM", raising=False)
        monkeypatch.delenv("WT_SESSION", raising=False)
        assert resolve_caps(FakeStream(tty=True), no_color=False).color_tier is ColorTier.EIGHT_BIT


# ---------------------------------------------------------------------------
# AC3 — width fallbacks
# ---------------------------------------------------------------------------


@pytest.fixture
def terminal_size(monkeypatch):
    """Make os.get_terminal_size report *columns* for fd 7 only."""

    def install(columns: int | None) -> None:
        def fake(fd: int) -> os.terminal_size:
            if columns is None or fd != 7:
                raise OSError("not a terminal")
            return os.terminal_size((columns, 24))

        monkeypatch.setattr(style.os, "get_terminal_size", fake)

    return install


class TestWidth:
    @pytest.mark.parametrize(("columns", "width"), [("120", 120), (" 100 ", 100), ("20", 20)])
    def test_positive_columns_wins(self, terminal_size, columns: str, width: int) -> None:
        terminal_size(132)
        assert resolve_width(FakeStream(fd=7), {"COLUMNS": columns}) == width

    @pytest.mark.parametrize("columns", ["0", "-5", "abc", "", "  ", "80.5"])
    def test_invalid_columns_falls_back_to_terminal_size(self, terminal_size, columns) -> None:
        terminal_size(132)
        assert resolve_width(FakeStream(fd=7), {"COLUMNS": columns}) == 132

    def test_terminal_size_when_columns_unset(self, terminal_size) -> None:
        terminal_size(97)
        assert resolve_width(FakeStream(fd=7), {}) == 97

    def test_pipe_falls_back_to_80(self, terminal_size) -> None:
        terminal_size(None)
        assert resolve_width(FakeStream(fd=3), {}) == 80

    def test_stream_without_fileno_falls_back_to_80(self) -> None:
        assert resolve_width(FakeStream(fd=None), {}) == 80

    def test_zero_terminal_size_falls_back_to_80(self, terminal_size) -> None:
        terminal_size(0)
        assert resolve_width(FakeStream(fd=7), {}) == 80

    def test_columns_floor(self, terminal_size) -> None:
        terminal_size(132)
        assert resolve_width(FakeStream(fd=7), {"COLUMNS": "5"}) == 20

    def test_terminal_size_floor(self, terminal_size) -> None:
        terminal_size(12)
        assert resolve_width(FakeStream(fd=7), {}) == 20


# ---------------------------------------------------------------------------
# Rich console factory
# ---------------------------------------------------------------------------


@pytest.fixture
def modern_windows(monkeypatch):
    """Stop Rich treating the runner as a legacy Windows console.

    On a Windows runner Rich enables legacy mode and narrows the console by
    one column, so exact-width checks pin that decision off everywhere.
    """
    monkeypatch.setattr("rich.console.detect_legacy_windows", lambda: False)


class TestConsole:
    @pytest.mark.parametrize(
        ("env", "system"),
        [
            ({"FORCE_COLOR": "3"}, "truecolor"),
            ({"FORCE_COLOR": "2"}, "256"),
            ({"FORCE_COLOR": "1"}, "standard"),
            ({}, None),
        ],
    )
    def test_console_matches_resolved_tier(self, env, system) -> None:
        console = make_console(stream=FakeStream(), env=env, no_color=False)
        assert console.color_system == system

    def test_monochrome_output_has_no_escapes(self) -> None:
        stream = FakeStream(tty=True)
        console = make_console(stream=stream, env={**TTY_ENV, "NO_COLOR": "1"}, no_color=False)
        console.print("[title]Now playing[/title] [hint]press q[/hint] [meter.high]90%[/]")
        assert ESC not in stream.getvalue()
        assert "Now playing press q 90%" in stream.getvalue()

    def test_forced_colour_on_a_pipe_emits_theme_styles(self) -> None:
        stream = FakeStream(tty=False)
        console = make_console(stream=stream, env={"FORCE_COLOR": "1"}, no_color=False)
        console.print("[title]Now playing[/title]")
        assert f"{ESC}[1mNow playing" in stream.getvalue()

    def test_console_ignores_conflicting_process_environment(
        self, monkeypatch, modern_windows
    ) -> None:
        monkeypatch.setenv("COLUMNS", "33")
        monkeypatch.setenv("NO_COLOR", "1")
        monkeypatch.setenv("FORCE_COLOR", "0")
        monkeypatch.setenv("TERM", "dumb")
        env = {"COLUMNS": "100", "FORCE_COLOR": "2"}
        console = make_console(stream=FakeStream(), env=env, no_color=False)
        assert console.width == 100
        assert console.color_system == "256"
        assert console.is_terminal is True

    def test_monochrome_tty_stays_a_terminal(self) -> None:
        console = make_console(stream=FakeStream(tty=True), env={"NO_COLOR": "1"}, no_color=False)
        assert console.is_terminal is True
        assert console.color_system is None

    def test_monochrome_pipe_is_not_a_terminal(self) -> None:
        console = make_console(stream=FakeStream(tty=False), env={}, no_color=False)
        assert console.is_terminal is False

    def test_err_console_writes_to_stderr(self, monkeypatch) -> None:
        stderr = FakeStream(tty=False)
        monkeypatch.setattr("sys.stderr", stderr)
        console = make_console(err=True, env={}, no_color=False)
        console.print("diagnostic")
        assert stderr.getvalue() == "diagnostic\n"

    def test_no_color_flag_propagates_from_click_context(self) -> None:
        with root_context(no_color=True):
            console = make_console(stream=FakeStream(tty=True), env={"FORCE_COLOR": "3"})
        assert console.color_system is None

    @pytest.mark.parametrize("env", [{"TERM": "dumb"}, {"TERM": "dumb", "FORCE_COLOR": "1"}])
    def test_width_survives_a_dumb_terminal(self, monkeypatch, modern_windows, env) -> None:
        # Rich reports 80 columns on TERM=dumb unless a height is passed too.
        monkeypatch.setenv("TERM", "dumb")
        console = make_console(stream=FakeStream(tty=True), env={**env, "COLUMNS": "40"})
        assert console.width == 40

    def test_legacy_windows_console_is_one_column_narrower(self, monkeypatch) -> None:
        # Legacy mode stays Rich's call; it renders one column short of caps.
        monkeypatch.setattr("rich.console.detect_legacy_windows", lambda: True)
        console = make_console(stream=FakeStream(), env={"COLUMNS": "100"}, no_color=False)
        assert console.legacy_windows is True
        assert console.width == 99

    def test_console_height_from_terminal_else_25(self, terminal_size) -> None:
        terminal_size(132)
        assert make_console(stream=FakeStream(fd=7), env={}, no_color=False).height == 24
        assert make_console(stream=FakeStream(fd=3), env={}, no_color=False).height == 25


class TestStyledConsole:
    def test_make_console_carries_its_resolved_caps(self) -> None:
        stream = FakeStream(tty=True)
        env = {"COLUMNS": "50", "FORCE_COLOR": "2"}
        console = make_console(stream=stream, env=env, no_color=False)
        assert isinstance(console, StyledConsole)
        assert console.caps == resolve_caps(stream, env=env, no_color=False)

    @pytest.mark.parametrize("tier", list(ColorTier))
    def test_console_for_caps_renders_as_the_caps_describe(self, tier: ColorTier) -> None:
        caps = TerminalCaps(tier, unicode=False, width=33, is_tty=False)
        stream = FakeStream()
        console = console_for_caps(caps, stream, legacy_windows=False)
        assert console.caps is caps
        assert console.width == 33
        console.print("[error]boom[/error]")
        assert (ESC in stream.getvalue()) is (tier is not ColorTier.MONO)

    def test_error_and_warning_roles(self) -> None:
        assert THEME.styles["error"].color.name == "red"
        assert THEME.styles["error"].bold is True
        assert THEME.styles["warning"].color.name == "yellow"

    def test_panel_notch_glyphs(self) -> None:
        asc = TerminalCaps(ColorTier.MONO, unicode=False, width=80, is_tty=False)
        assert (glyph("notch.left", asc), glyph("notch.right", asc)) == ("|", "|")
        assert supports_unicode("cp437") is False
