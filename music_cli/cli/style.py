"""Shared terminal theme and capability detection for the `mc` CLI.

One place owns every visual decision: the semantic style roles, the colour
tier, the glyph set and the usable width. Capabilities are resolved per
stream, so stdout and stderr can differ (stdout piped to a file while stderr
is still an interactive terminal, say), and they are resolved lazily on every
call because Click's test runner swaps ``sys.stdout`` between invocations.

Colour precedence, first match wins:

1. ``--no-color`` (the ``no_color`` argument, else the root command's
   parsed ``no_color`` parameter)                                -> mono
2. ``NO_COLOR`` set to any non-empty value (https://no-color.org)  -> mono
3. ``FORCE_COLOR``: ``0``/``false``/``no``/``off`` -> mono; ``1``/``2``/``3`` -> 16/256/
   truecolor; any other non-empty value -> the detected tier, even on a pipe
4. ``no_color = true`` saved in config.toml's [display] table (the
   ``saved_no_color`` argument, else the root context's
   ``obj["saved_no_color"]``)                                     -> mono
5. ``TERM=dumb``                                                  -> mono
6. a stream that is not a terminal                                -> mono
7. ``COLORTERM=truecolor|24bit`` (or Windows Terminal) -> truecolor;
   ``TERM=*256color*`` -> 256; anything else -> 16

Glyphs are Unicode when the stream's encoding can encode every glyph, else
ASCII. They are decided apart from the colour tier, so a pipe, ``TERM=dumb``
or ``FORCE_COLOR=0`` keeps Unicode; only ``--no-color`` and ``NO_COLOR`` also
select ASCII, the contract ``--no-color`` has always had, and so does a saved
``no_color`` unless ``FORCE_COLOR`` is set. Width is a positive
integer ``COLUMNS``, else the stream's terminal size, else 80, never below 20.

The theme (#204) picks the colours of the style roles from THEMES: the root
command's resolved ``obj["theme"]`` (``MC_THEME``, then config.toml's saved
``theme``, then ``default``), else ``MC_THEME`` outside a ``mc`` invocation.
It applies below the colour tier: it never adds colour to a mono stream, never
changes the glyphs and never touches JSON or piped records, so ``--no-color``
and ``NO_COLOR`` still beat any theme.
"""

from __future__ import annotations

import codecs
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal, TextIO

import click
from rich import box
from rich.console import Console
from rich.theme import Theme

from music_cli.cli.common import _ICON_FALLBACKS


class ColorTier(Enum):
    """How many colours a stream can show; MONO emits no escape sequences."""

    TRUECOLOR = "truecolor"
    EIGHT_BIT = "256"
    STANDARD = "standard"  # the 16 ANSI colours
    MONO = "mono"


# Rich's ``color_system`` per tier. None disables every style, bold included.
_RICH_COLOR_SYSTEM: dict[ColorTier, Literal["truecolor", "256", "standard"] | None] = {
    ColorTier.TRUECOLOR: "truecolor",
    ColorTier.EIGHT_BIT: "256",
    ColorTier.STANDARD: "standard",
    ColorTier.MONO: None,
}

DEFAULT_WIDTH = 80
DEFAULT_HEIGHT = 25
MIN_WIDTH = 20

_FORCE_COLOR_OFF = frozenset({"0", "false", "no", "off"})
_FORCE_COLOR_LEVELS = {
    "1": ColorTier.STANDARD,
    "2": ColorTier.EIGHT_BIT,
    "3": ColorTier.TRUECOLOR,
}

# Border colours per command category (the root help groups).
CATEGORIES = ("playback", "discover", "create", "system")

# Meters run green -> yellow -> red; a value at or above a threshold takes
# the next colour.
METER_MID = 50
METER_HIGH = 80

THEME = Theme(
    {
        "text": "none",
        "title": "bold",
        "hint": "dim",
        "border": "bright_black",
        "border.playback": "cyan",
        "border.discover": "magenta",
        "border.create": "blue",
        "border.system": "bright_black",
        "meter.low": "green",
        "meter.mid": "yellow",
        "meter.high": "red",
        "meter.empty": "dim",
        "error": "bold red",
        "warning": "yellow",
    },
    inherit=False,
)

# THEME without hues, for clashing palettes: bold/dim stay, colours go, and
# meters use their roles instead of the truecolor gradient (meter_style).
MONO_THEME = Theme({n: s.without_color for n, s in THEME.styles.items()}, inherit=False)

# #204: the closed theme vocabulary MC_THEME and config.toml's [display] theme
# accept (config.DISPLAY_THEMES lists the same names).
THEME_ENV = "MC_THEME"
DEFAULT_THEME = "default"
THEMES: dict[str, Theme] = {DEFAULT_THEME: THEME, "mono": MONO_THEME}

# name -> (unicode, ascii). Status glyphs that common.icon() already maps take
# its word labels, so --no-color output stays readable and unchanged.
GLYPHS: dict[str, tuple[str, str]] = {
    "play": ("\u25b6", _ICON_FALLBACKS["\u25b6"]),
    "pause": ("\u23f8", _ICON_FALLBACKS["\u23f8"]),
    "stop": ("\u23f9", _ICON_FALLBACKS["\u23f9"]),
    "next": ("\u23ed", _ICON_FALLBACKS["\u23ed"]),
    "ok": ("\u2713", "ok"),
    "error": ("\u2717", "x"),
    "warning": ("\u26a0", _ICON_FALLBACKS["\u26a0"]),
    "bullet": ("\u2022", "*"),
    "arrow": ("\u2192", "->"),
    "ellipsis": ("\u2026", "..."),
    "meter.full": ("\u2588", "#"),
    "meter.empty": ("\u2591", "-"),
    # The notch that sets a panel title into its top border.
    "notch.left": ("\u2524", "|"),
    "notch.right": ("\u251c", "|"),
}
# Rounded box-drawing characters panels will use, checked with the glyphs.
_BOX_CHARS = "\u256d\u256e\u2570\u256f\u2500\u2502"
_UNICODE_SAMPLE = "".join(u for u, _ in GLYPHS.values()) + _BOX_CHARS


@dataclass(frozen=True)
class TerminalCaps:
    """What one output stream can display."""

    color_tier: ColorTier
    unicode: bool
    width: int
    is_tty: bool


def _is_tty(stream: TextIO) -> bool:
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):  # no isatty, or a closed stream
        return False


def _context_no_color() -> bool:
    """The root command's raw --no-color flag, when a Click context exists.

    Read from the parsed parameters rather than ``ctx.obj["no_color"]``, which
    also folds in the process NO_COLOR and would bypass an injected env.
    """
    ctx = click.get_current_context(silent=True)
    if ctx is None:
        return False
    return bool(ctx.find_root().params.get("no_color", False))


def _context_saved_no_color() -> bool:
    """The saved [display] no_color preference the root command loaded."""
    ctx = click.get_current_context(silent=True)
    if ctx is None:
        return False
    obj = ctx.find_root().obj
    return isinstance(obj, dict) and obj.get("saved_no_color") is True


def active_theme_name(env: Mapping[str, str] | None = None) -> str:
    """The theme in force: the root command's resolved one, else MC_THEME.

    Outside a ``mc`` invocation (or before the root command resolved it) a
    valid ``MC_THEME`` in *env* (default os.environ) applies; anything else
    gives the default theme.
    """
    ctx = click.get_current_context(silent=True)
    if ctx is not None:
        obj = ctx.find_root().obj
        if isinstance(obj, dict) and obj.get("theme") in THEMES:
            return str(obj["theme"])
    if env is None:
        env = os.environ
    value = env.get(THEME_ENV, "").strip().lower()
    return value if value in THEMES else DEFAULT_THEME


def _detected_tier(env: Mapping[str, str]) -> ColorTier:
    if env.get("COLORTERM", "").strip().lower() in ("truecolor", "24bit"):
        return ColorTier.TRUECOLOR
    if env.get("WT_SESSION"):  # Windows Terminal renders 24-bit colour
        return ColorTier.TRUECOLOR
    if "256color" in env.get("TERM", "").lower():
        return ColorTier.EIGHT_BIT
    return ColorTier.STANDARD


def resolve_color_tier(
    stream: TextIO,
    env: Mapping[str, str],
    no_color: bool,
    saved_no_color: bool = False,
) -> ColorTier:
    """Apply the colour precedence in the module docstring."""
    if no_color or env.get("NO_COLOR", ""):
        return ColorTier.MONO
    force = env.get("FORCE_COLOR", "").strip().lower()
    if force:
        if force in _FORCE_COLOR_OFF:
            return ColorTier.MONO
        return _FORCE_COLOR_LEVELS.get(force) or _detected_tier(env)
    if saved_no_color:
        return ColorTier.MONO
    if env.get("TERM", "").strip().lower() == "dumb" or not _is_tty(stream):
        return ColorTier.MONO
    return _detected_tier(env)


def supports_unicode(encoding: str | None) -> bool:
    """True when *encoding* can encode every glyph and box character."""
    if not encoding:
        return False
    try:
        _UNICODE_SAMPLE.encode(codecs.lookup(encoding).name)
    except (LookupError, UnicodeEncodeError):
        return False
    return True


def resolve_width(stream: TextIO, env: Mapping[str, str]) -> int:
    """Positive COLUMNS, then the stream's terminal size, then 80; floor 20."""
    width = 0
    try:
        width = int(env.get("COLUMNS", "").strip())
    except ValueError:
        pass
    if width <= 0:
        try:
            width = os.get_terminal_size(stream.fileno()).columns
        except (AttributeError, OSError, ValueError):
            width = 0
    if width <= 0:
        width = DEFAULT_WIDTH
    return max(MIN_WIDTH, width)


def resolve_caps(
    stream: TextIO,
    env: Mapping[str, str] | None = None,
    no_color: bool | None = None,
    saved_no_color: bool | None = None,
) -> TerminalCaps:
    """Resolve the capabilities of *stream*; env defaults to os.environ."""
    if env is None:
        env = os.environ
    if no_color is None:
        no_color = _context_no_color()
    if saved_no_color is None:
        saved_no_color = _context_saved_no_color()
    # A saved preference yields to FORCE_COLOR, as the colour tier does
    saved_ascii = saved_no_color and not env.get("FORCE_COLOR", "").strip()
    ascii_requested = no_color or bool(env.get("NO_COLOR", "")) or saved_ascii
    return TerminalCaps(
        color_tier=resolve_color_tier(stream, env, no_color, saved_no_color),
        unicode=not ascii_requested and supports_unicode(getattr(stream, "encoding", None)),
        width=resolve_width(stream, env),
        is_tty=_is_tty(stream),
    )


def _terminal_height(stream: TextIO) -> int:
    try:
        lines = os.get_terminal_size(stream.fileno()).lines
    except (AttributeError, OSError, ValueError):
        lines = 0
    return lines if lines > 0 else DEFAULT_HEIGHT


def get_caps(err: bool = False) -> TerminalCaps:
    """Capabilities of the current stdout, or stderr when *err* is true."""
    return resolve_caps(sys.stderr if err else sys.stdout)


def glyph(name: str, caps: TerminalCaps) -> str:
    """The Unicode or ASCII form of the named glyph for *caps*."""
    unicode_form, ascii_form = GLYPHS[name]
    return unicode_form if caps.unicode else ascii_form


def panel_box(caps: TerminalCaps) -> box.Box:
    """Rounded borders on Unicode streams, plain ASCII borders otherwise."""
    return box.ROUNDED if caps.unicode else box.ASCII


def meter_role(percent: float) -> str:
    """The theme role for a meter at *percent* (clamped to 0-100)."""
    percent = min(100.0, max(0.0, percent))
    if percent >= METER_HIGH:
        return "meter.high"
    if percent >= METER_MID:
        return "meter.mid"
    return "meter.low"


def meter_style(percent: float, tier: ColorTier, theme: str | None = None) -> str:
    """A smooth green-yellow-red gradient on truecolor, else the meter role.

    Only the default theme paints the gradient; another theme (*theme*, else
    the active one) styles meters through its own roles.
    """
    if theme is None:
        theme = active_theme_name()
    if tier is not ColorTier.TRUECOLOR or theme != DEFAULT_THEME:
        return meter_role(percent)
    fraction = min(100.0, max(0.0, percent)) / 100
    red = round(255 * min(1.0, fraction * 2))
    green = round(200 * min(1.0, (1 - fraction) * 2))
    return f"#{red:02x}{green:02x}00"


class StyledConsole(Console):
    """A Rich console that remembers the capabilities it was built for.

    Components in ``music_cli.cli.render`` read ``caps`` to pick glyphs and
    meter colours, since Rich alone cannot tell --no-color ASCII from Unicode.
    """

    def __init__(self, caps: TerminalCaps, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.caps = caps


def console_for_caps(
    caps: TerminalCaps,
    stream: TextIO,
    *,
    height: int = DEFAULT_HEIGHT,
    legacy_windows: bool | None = None,
    theme: str | None = None,
) -> StyledConsole:
    """A themed console that renders exactly as *caps* describe.

    *theme* names an entry of THEMES; by default the active theme applies.
    """
    mono = caps.color_tier is ColorTier.MONO
    if theme is None:
        theme = active_theme_name()
    return StyledConsole(
        caps,
        file=stream,
        theme=THEMES.get(theme, THEME),
        color_system=_RICH_COLOR_SYSTEM[caps.color_tier],
        force_terminal=caps.is_tty or not mono,
        no_color=mono,
        width=caps.width,
        height=height,
        highlight=False,
        emoji=False,
        legacy_windows=legacy_windows,
    )


def make_console(
    err: bool = False,
    *,
    stream: TextIO | None = None,
    env: Mapping[str, str] | None = None,
    no_color: bool | None = None,
) -> StyledConsole:
    """A themed Rich console whose colour, width and terminal mode are ours.

    Every setting Rich would otherwise re-derive from the environment is
    passed explicitly, so the console always matches ``resolve_caps``. The
    height matters too: without it Rich reports 80 columns on TERM=dumb
    whatever width it was given. Legacy Windows consoles stay Rich's call,
    and Rich renders them one column narrower than ``caps.width``.
    """
    if stream is None:
        stream = sys.stderr if err else sys.stdout
    caps = resolve_caps(stream, env, no_color)
    return console_for_caps(
        caps, stream, height=_terminal_height(stream), theme=active_theme_name(env)
    )
