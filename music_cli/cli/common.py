"""Shared presentation helpers and the aliased Click group class."""

import functools
import os

import click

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

OUTPUT_FORMATS = ("text", "json")
DEFAULT_OUTPUT_FORMAT = "text"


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

    guarded._format_guarded = True  # type: ignore[attr-defined]
    cmd.callback = guarded


class AliasedGroup(click.Group):
    """Click group that supports hidden command aliases.

    Aliases are registered as a mapping from alias name to real command name.
    They are hidden from --help output but fully functional. Every command
    added to it is guarded against unsupported ``--format json`` requests,
    and its subgroups are AliasedGroups too.
    """

    group_class = type

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._aliases: dict[str, str] = {}

    def add_command(self, cmd: click.Command, name: str | None = None) -> None:
        """Register *cmd*, guarding its callback against unsupported JSON."""
        _guard_format(cmd)
        super().add_command(cmd, name)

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
