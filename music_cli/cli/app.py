"""The root `mc` command group and the once-per-session update check."""

import logging
import os

import click

from .. import __version__
from ..config import DISPLAY_THEMES, get_config
from .common import DEFAULT_OUTPUT_FORMAT, OUTPUT_FORMATS, AliasedGroup

logger = logging.getLogger(__name__)

# Track if we've already checked for updates this session
_update_checked = False


def _saved_display_preferences() -> dict:
    """The [display] preferences from config.toml, or the defaults if unreadable."""
    from ..config import DEFAULT_DISPLAY_PREFERENCES

    try:
        return get_config().get_display_preferences()
    except Exception as e:
        # A broken config must never break the command itself
        logger.debug(f"Display preferences unavailable: {e}")
        return dict(DEFAULT_DISPLAY_PREFERENCES)


def _env_choice(name: str, choices: tuple[str, ...]) -> str | None:
    """A valid value of environment variable *name*, or None.

    Empty or unset means "not set". Anything outside *choices* is ignored
    with a warning on stderr rather than failing, so a bad export never stops
    a command (playback included); the next source then applies.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    value = raw.lower()
    if value in choices:
        return value
    click.echo(
        f"Warning: ignoring {name}={raw!r}: expected one of {', '.join(choices)}",
        err=True,
    )
    return None


def _implicit_format(prefs: dict) -> str:
    """The format used when --format is not given: MC_FORMAT, then the saved one."""
    return _env_choice("MC_FORMAT", OUTPUT_FORMATS) or prefs["format"]


class _FormatOption(click.Option):
    """The root --format option, whose help shows the default that applies.

    The option's own default stays text, so main() still sees an omitted
    --format as DEFAULT and applies MC_FORMAT and the saved format itself.
    """

    def get_help_record(self, ctx: click.Context) -> tuple[str, str]:
        # #229: help is rendered before main() runs, so resolve the effective
        # default here; swapping it back keeps parsing unaffected.
        option_default = self.default
        self.default = _implicit_format(_saved_display_preferences())
        try:
            return super().get_help_record(ctx)
        finally:
            self.default = option_default


def _check_for_updates_once() -> None:
    """Check for updates only once per CLI session."""
    global _update_checked
    if _update_checked:
        return
    _update_checked = True

    try:
        config = get_config()
        if not config.needs_update():
            return

        new_stations = config.get_new_default_stations()
        if new_stations:
            click.echo(
                f"\nNew version detected! {len(new_stations)} new radio station(s) available.",
                err=True,
            )
            click.echo("Run 'mc radio update' to update your stations.\n", err=True)
    except Exception as e:
        # Don't let update check break normal operation
        logger.debug(f"Update check failed: {e}")


# Task 1.5 (#191): root help lists commands by purpose. A new top-level
# command belongs in one of these, or it is listed under "Other".
ROOT_HELP_SECTIONS = (
    ("Playback", ("play", "pause", "resume", "next", "stop", "status", "vol")),
    ("Discover", ("radio", "mood", "history", "yt")),
    ("Create", ("ai", "studio")),
    ("System", ("cloud", "config", "daemon")),
)

ROOT_HELP_EXAMPLES = (
    ("mc play", "Radio for your mood and the time of day"),
    ("mc play ~/song.mp3", "Play a local file"),
    ("mc play -M focus", "Radio for a mood"),
    ("mc radio list", "Browse the radio stations"),
    ("mc ai play", "Generate a track with AI"),
    ("mc status", "Show what is playing"),
    ("mc COMMAND -h", "Help for any command"),
)


@click.group(
    cls=AliasedGroup,
    sections=ROOT_HELP_SECTIONS,
    examples=ROOT_HELP_EXAMPLES,
    invoke_without_command=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)
@click.version_option(__version__)
@click.option(
    "--no-color", is_flag=True, default=False, help="Disable emoji/unicode symbols in output"
)
@click.option(
    "--format",
    "output_format",
    cls=_FormatOption,
    type=click.Choice(OUTPUT_FORMATS, case_sensitive=False),
    default=DEFAULT_OUTPUT_FORMAT,
    show_default=True,
    help="Output format: text for people, json for scripts.",
)
@click.pass_context
def main(ctx, no_color, output_format):
    """mc: A command-line music player for coders.

    Play local MP3s, stream radio, or generate AI music based on your mood
    and the time of day.
    """
    ctx.ensure_object(dict)
    # #203: saved [display] preferences apply where the command line is silent.
    # A saved no_color sits below NO_COLOR and FORCE_COLOR (environment beats
    # configuration); style.py reads it from "saved_no_color".
    prefs = _saved_display_preferences()
    saved_no_color = prefs["no_color"] and not os.environ.get("FORCE_COLOR", "").strip()
    ctx.obj["saved_no_color"] = saved_no_color
    # Task 3.2: NO_COLOR support (https://no-color.org/)
    ctx.obj["no_color"] = no_color or os.environ.get("NO_COLOR", "") != "" or saved_no_color
    # Task 1.3 (#189): commands read it through common.get_output_format()
    # Compared by name: the types-click stubs CI type-checks against predate
    # click 8's ParameterSource, so importing it fails mypy there.
    # #204: --format, then MC_FORMAT, then the saved format, then text.
    # Environment values only reach ctx.obj; config.toml is never written.
    format_source = ctx.get_parameter_source("output_format")
    format_implicit = getattr(format_source, "name", None) == "DEFAULT"
    if format_implicit:
        output_format = _implicit_format(prefs)
    ctx.obj["output_format"] = output_format
    # A json from MC_FORMAT or config.toml is a preference, not a request:
    # commands without JSON support fall back to text instead of rejecting it
    # (common.py). Only an explicit --format json is rejected there.
    ctx.obj["output_format_implicit"] = format_implicit
    # #204: MC_THEME, then the saved theme, then "default" (style.THEMES).
    # There is no --theme option; --no-color and NO_COLOR outrank any theme.
    ctx.obj["theme"] = _env_choice("MC_THEME", DISPLAY_THEMES) or prefs["theme"]

    # Check for updates on any command
    if ctx.invoked_subcommand is not None:
        _check_for_updates_once()
    elif ctx.invoked_subcommand is None:
        # Bare invocation: show status
        from .playback import status

        ctx.invoke(status)
