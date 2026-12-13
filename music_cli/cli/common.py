"""Shared presentation helpers and the aliased Click group class."""

import functools
import os
import sys
from collections.abc import Iterable, Sequence

import click
from click.formatting import wrap_text

from ..config import DEFAULT_DISPLAY_PREFERENCES, DISPLAY_FORMATS

# Inspirational quotes about music and life
INSPIRATIONAL_QUOTES = [
    '"Music is the soundtrack of your life." - Dick Clark',
    '"Where words fail, music speaks." - Hans Christian Andersen',
    '"One good thing about music, when it hits you, you feel no pain." - Bob Marley',
    '"Music gives a soul to the universe, wings to the mind, flight to the imagination." - Plato',
    '"Without music, life would be a mistake." - Friedrich Nietzsche',
    '"Music is the strongest form of magic." - Marilyn Manson',
    '"Life is like a beautiful melody, only the lyrics are messed up." - Hans Christian Andersen',
    '"Music expresses that which cannot be said and on which it is impossible to be silent." - Victor Hugo',
    '"The only truth is music." - Jack Kerouac',
    '"Music is the divine way to tell beautiful, poetic things to the heart." - Pablo Casals',
]


def get_random_quote() -> str:
    """Get a random inspirational quote."""
    import random

    return random.choice(INSPIRATIONAL_QUOTES)  # noqa: S311


# ---------------------------------------------------------------------------
# Task 3.2: NO_COLOR / --no-color support
# ---------------------------------------------------------------------------

# Mapping from unicode symbol to plain-text fallback
_ICON_FALLBACKS: dict[str, str] = {
    "\u25b6": "[playing]",  # ▶
    "\u23f8": "[paused]",  # ⏸
    "\u23f9": "[stopped]",  # ⏹
    "\u23ed": "[skip]",  # ⏭
    "\u274c": "[error]",  # ❌
    "\u23f3": "[loading]",  # ⏳
    "\u26a0": "[warning]",  # ⚠
}


def _is_no_color() -> bool:
    """Return True when colour/emoji output should be suppressed."""
    try:
        ctx = click.get_current_context()
        if isinstance(ctx.obj, dict):
            return ctx.obj.get("no_color", False)
    except RuntimeError:
        pass
    # No active Click context or ctx.obj not initialised — fall back to env var
    return os.environ.get("NO_COLOR", "") != ""


def icon(symbol: str, text_fallback: str | None = None) -> str:
    """Return *symbol* normally, or a plain-text fallback when NO_COLOR is active.

    If *text_fallback* is not provided, _ICON_FALLBACKS is consulted.
    """
    if not _is_no_color():
        return symbol
    if text_fallback is not None:
        return text_fallback
    return _ICON_FALLBACKS.get(symbol, symbol)


# ---------------------------------------------------------------------------
# Task 1.3 (#189): global --format text|json
# ---------------------------------------------------------------------------

# config.py owns the choices and the default, so a saved [display] format
# and --format always accept the same values (#229).
OUTPUT_FORMATS = DISPLAY_FORMATS
DEFAULT_OUTPUT_FORMAT: str = DEFAULT_DISPLAY_PREFERENCES["format"]


def get_output_format(ctx: click.Context | None = None) -> str:
    """The root ``--format`` value, or "text" outside a ``mc`` invocation."""
    if ctx is None:
        ctx = click.get_current_context(silent=True)
    if ctx is None:
        return DEFAULT_OUTPUT_FORMAT
    root = ctx.find_root()
    value = root.obj.get("output_format") if isinstance(root.obj, dict) else None
    if value is None:
        value = root.params.get("output_format")
    return value if value in OUTPUT_FORMATS else DEFAULT_OUTPUT_FORMAT


def supports_json(cmd):
    """Mark a command as able to write ``--format json`` results.

    Apply it above the command decorator. A group needs the mark only when
    running it without a subcommand produces output of its own.
    """
    cmd.supports_json = True
    return cmd


def _accepts_json(cmd: click.Command) -> bool:
    return bool(
        getattr(cmd, "supports_json", False) or getattr(cmd.callback, "supports_json", False)
    )


def _reject_unsupported_json(ctx: click.Context) -> None:
    """Fail before a command without JSON support can write anything."""
    if get_output_format(ctx) != "json":
        return
    if isinstance(ctx.command, click.Group) and ctx.invoked_subcommand is not None:
        return  # the subcommand decides
    if _accepts_json(ctx.command):
        return
    root = ctx.find_root()
    if isinstance(root.obj, dict) and root.obj.get("output_format_implicit"):
        # #203/#204: json from config.toml or MC_FORMAT, not --format json
        root.obj["output_format"] = DEFAULT_OUTPUT_FORMAT
        return
    raise click.UsageError(
        f"'{ctx.command_path}' does not support --format json; use --format text.", ctx=ctx
    )


def _guard_format(cmd: click.Command) -> None:
    """Check the output format before *cmd*'s callback runs.

    Wrapping the callback (not the parser) covers every way a command runs:
    by name, by hidden alias and through ``ctx.invoke`` from a group's default
    action. Help and --version are eager and stay available.
    """
    callback = cmd.callback
    if callback is None or getattr(callback, "_format_guarded", False):
        return

    @functools.wraps(callback)
    def guarded(*args, **kwargs):
        ctx = click.get_current_context(silent=True)
        if ctx is not None:
            _reject_unsupported_json(ctx)
        return callback(*args, **kwargs)

    setattr(guarded, "_format_guarded", True)  # noqa: B010
    cmd.callback = guarded


# ---------------------------------------------------------------------------
# Task 1.5 (#191): help layout
# ---------------------------------------------------------------------------

HELP_MAX_WIDTH = 80
# A definition list whose description column would be narrower than this
# prints each description under its term instead of beside it.
STACK_BELOW = 20


def help_width() -> int:
    """The width Click formats help at: the terminal width, at most 80, less 2."""
    from .style import resolve_width  # keeps rich off the import path of every command

    return min(resolve_width(sys.stdout, os.environ), HELP_MAX_WIDTH) - 2


def _term_len(text: str) -> int:
    """Printed length of *text*, ignoring ANSI styling (as Click measures it)."""
    return len(click.unstyle(text))


def _formatter_width(formatter: click.HelpFormatter) -> int:
    """The formatter's line width; Click always sets one, the stubs allow None."""
    return formatter.width if formatter.width is not None else HELP_MAX_WIDTH - 2


class HelpFormatter(click.HelpFormatter):
    """Click's formatter, stacking definition lists that would not fit."""

    def write_dl(
        self,
        rows: Iterable[Iterable[str]],
        col_max: int = 30,
        col_spacing: int = 2,
    ) -> None:
        """Write *rows* side by side, or stacked when the terminal is narrow."""
        pairs: list[tuple[str, str]] = []
        for row in rows:
            term, text = row
            pairs.append((term, text))
        if not pairs:
            return
        width = _formatter_width(self)
        first_col = min(max(_term_len(term) for term, _ in pairs), col_max) + col_spacing
        if width - first_col - 2 >= STACK_BELOW:
            super().write_dl(pairs, col_max, col_spacing)
            return
        text_indent = self.current_indent + 4
        text_width = max(width - text_indent, 10)
        for term, text in pairs:
            self.write(f"{'':>{self.current_indent}}{term}\n")
            for line in wrap_text(text, text_width, preserve_paragraphs=True).splitlines():
                self.write(f"{'':>{text_indent}}{line}\n" if line else "\n")


class HelpContext(click.Context):
    """A context whose help is laid out for the real terminal width."""

    formatter_class = HelpFormatter

    def make_formatter(self) -> click.HelpFormatter:
        """Supply the resolved terminal width unless one was set explicitly."""
        width = self.terminal_width if self.terminal_width is not None else help_width()
        return self.formatter_class(width=width, max_width=self.max_content_width)


class AliasedGroup(click.Group):
    """Click group that supports hidden command aliases.

    Aliases are registered as a mapping from alias name to real command name.
    They are hidden from --help output but fully functional. Every command
    added to it is guarded against unsupported ``--format json`` requests
    and formats its help for the terminal width, and its subgroups are
    AliasedGroups too.

    *sections* lists ``(title, command names)`` pairs that group the command
    list in help; visible commands it does not name are listed under "Other".
    *examples* lists ``(command line, description)`` pairs shown under
    "Examples" after the description. Neither is inherited by subgroups.
    """

    group_class = type
    context_class = HelpContext

    def __init__(
        self,
        *args,
        sections: Sequence[tuple[str, Sequence[str]]] | None = None,
        examples: Sequence[tuple[str, str]] | None = None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self._aliases: dict[str, str] = {}
        self.sections = list(sections or [])
        self.examples = list(examples or [])

    def add_command(self, cmd: click.Command, name: str | None = None) -> None:
        """Register *cmd*, guarding its callback against unsupported JSON."""
        _guard_format(cmd)
        if getattr(cmd, "context_class", None) is click.Context:
            setattr(cmd, "context_class", HelpContext)  # noqa: B010
        super().add_command(cmd, name)

    def format_help_text(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        """Write the description, then the examples."""
        super().format_help_text(ctx, formatter)
        if self.examples:
            with formatter.section("Examples"):
                formatter.write_dl(self.examples)

    def format_commands(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        """List visible commands, in purpose sections when *sections* is set."""
        commands: dict[str, click.Command] = {}
        for name in self.list_commands(ctx):
            cmd = self.get_command(ctx, name)
            if cmd is not None and not cmd.hidden:
                commands[name] = cmd
        if not commands:
            return

        groups = [(title, [n for n in names if n in commands]) for title, names in self.sections]
        placed = {n for _, names in groups for n in names}
        rest = [n for n in commands if n not in placed]
        if rest:
            groups.append(("Other" if self.sections else "Commands", rest))

        # Click's limit at full width: a narrow terminal wraps, never cuts more
        limit = (
            max(_formatter_width(formatter), HELP_MAX_WIDTH - 2) - 6 - max(len(n) for n in commands)
        )
        for title, names in groups:
            if names:
                with formatter.section(title):
                    formatter.write_dl([(n, commands[n].get_short_help_str(limit)) for n in names])

    def add_alias(self, alias: str, target: str) -> None:
        """Register *alias* as a hidden forwarding name for *target*."""
        self._aliases[alias] = target

    def get_command(self, ctx, cmd_name):
        """Resolve aliases before normal lookup."""
        # Check if the cmd_name is an alias
        real_name = self._aliases.get(cmd_name, cmd_name)
        return super().get_command(ctx, real_name)

    def format_usage(self, ctx, formatter):
        """Standard usage — aliases stay hidden."""
        super().format_usage(ctx, formatter)


def _register_alias(group: click.Group, alias: str, target: str) -> None:
    """Register a hidden alias on an AliasedGroup."""
    cast_group: AliasedGroup = group  # type: ignore[assignment]
    cast_group.add_alias(alias, target)
