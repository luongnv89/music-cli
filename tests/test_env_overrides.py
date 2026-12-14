"""MC_FORMAT and MC_THEME environment overrides (#204).

Precedence for both: an explicit command-line option, then the environment,
then config.toml's saved [display] value, then the default. MC_THEME has no
command-line option of its own; --no-color and NO_COLOR outrank every theme.
Environment values never change the saved settings.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
from collections.abc import Iterator
from pathlib import Path

import click
import pytest
from click.testing import CliRunner, Result

import music_cli.config as config_module
from music_cli.cli import main
from music_cli.cli.style import (
    MONO_THEME,
    THEME,
    THEMES,
    ColorTier,
    active_theme_name,
    make_console,
    meter_style,
)
from music_cli.config import DISPLAY_THEMES, Config

ENV_NAMES = ("NO_COLOR", "FORCE_COLOR", "MC_FORMAT", "MC_THEME")


class TTY(io.StringIO):
    """A UTF-8 terminal stream, so only the settings decide colour and glyphs."""

    encoding = "utf-8"

    def isatty(self) -> bool:
        return True


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fresh HOME, with no display variable inherited from the host."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    config_module._config = None
    return tmp_path


def save(**prefs: object) -> None:
    """Save preferences as one invocation would, then forget the instance."""
    config = config_module.get_config()
    for name, value in prefs.items():
        config.set(f"display.{name}", value)
    config_module._config = None


def run(*args: str, **env: str) -> Result:
    config_module._config = None
    return CliRunner().invoke(main, list(args), env=env)


def is_text(result: Result) -> bool:
    return result.exit_code == 0 and "configuration.config_file\t" in result.stdout


def is_json(result: Result) -> bool:
    return result.exit_code == 0 and "configuration" in json.loads(result.stdout)


@pytest.fixture
def probe() -> Iterator[None]:
    """A temporary `mc probe` that reports the theme and colour it ran with."""

    @click.command("probe")
    def probe_cmd() -> None:
        console = make_console(stream=TTY(), env={**os.environ, "COLORTERM": "truecolor"})
        border = console.get_style("border.playback").color
        click.echo(
            f"{active_theme_name()} {console.caps.color_tier.value} "
            f"unicode={console.caps.unicode} border={border.name if border else None} "
            f"meter={meter_style(50, ColorTier.TRUECOLOR)}"
        )

    main.add_command(probe_cmd)
    try:
        yield
    finally:
        main.commands.pop("probe", None)


DEFAULT_LOOK = "default truecolor unicode=True border=cyan meter=#ffc800"
MONO_LOOK = "mono truecolor unicode=True border=None meter=meter.mid"


class TestFormatPrecedence:
    def test_default_is_text(self, home: Path) -> None:
        assert is_text(run("config"))

    def test_env_beats_default(self, home: Path) -> None:
        assert is_json(run("config", MC_FORMAT="json"))

    def test_env_is_case_insensitive_and_trimmed(self, home: Path) -> None:
        assert is_json(run("config", MC_FORMAT=" JSON "))

    @pytest.mark.parametrize(
        ("flag", "env"), [("text", "json"), ("json", "text"), ("json", "json")]
    )
    def test_explicit_option_beats_env(self, home: Path, flag: str, env: str) -> None:
        save(format=env)
        result = run("--format", flag, "config", MC_FORMAT=env)
        assert is_json(result) if flag == "json" else is_text(result)

    @pytest.mark.parametrize(
        ("env", "saved"), [("text", "json"), ("json", "text"), ("json", "json")]
    )
    def test_env_beats_saved(self, home: Path, env: str, saved: str) -> None:
        save(format=saved)
        result = run("config", MC_FORMAT=env)
        assert is_json(result) if env == "json" else is_text(result)

    def test_empty_env_means_unset(self, home: Path) -> None:
        save(format="json")
        result = run("config", MC_FORMAT="")
        assert is_json(result)
        assert "MC_FORMAT" not in result.stderr

    @pytest.mark.parametrize(("saved", "expect_json"), [(None, False), ("json", True)])
    def test_invalid_env_warns_and_falls_through(
        self, home: Path, saved: str | None, expect_json: bool
    ) -> None:
        if saved:
            save(format=saved)
        result = run("config", MC_FORMAT="xml")
        assert is_json(result) if expect_json else is_text(result)
        assert "ignoring MC_FORMAT='xml'" in result.stderr
        assert "xml" not in result.stdout

    def test_env_json_falls_back_to_text_without_json_support(self, home: Path) -> None:
        result = run("mood", MC_FORMAT="json")
        assert result.exit_code == 0, result.output
        assert "focus" in result.stdout

    def test_explicit_json_is_still_rejected_without_json_support(self, home: Path) -> None:
        result = run("--format", "json", "mood", MC_FORMAT="text")
        assert result.exit_code == 2
        assert result.stdout == ""


def help_default(result: Result) -> str:
    """The default `mc --help` shows for --format."""
    assert result.exit_code == 0, result.output
    match = re.search(r"--format \[text\|json\].*?\[default: (\w+)\]", result.stdout, re.S)
    assert match, result.stdout
    return match.group(1)


class TestHelpShowsEffectiveFormat:
    """#229: `mc --help` names the format a command without --format uses."""

    def test_text_when_nothing_is_set(self, home: Path) -> None:
        assert help_default(run("--help")) == "text"

    def test_saved_format(self, home: Path) -> None:
        save(format="json")
        assert help_default(run("--help")) == "json"

    def test_env_format(self, home: Path) -> None:
        assert help_default(run("--help", MC_FORMAT="json")) == "json"

    def test_env_beats_saved(self, home: Path) -> None:
        save(format="json")
        assert help_default(run("--help", MC_FORMAT="text")) == "text"

    def test_invalid_env_falls_through_to_saved(self, home: Path) -> None:
        save(format="json")
        result = run("--help", MC_FORMAT="xml")
        assert help_default(result) == "json"
        assert "ignoring MC_FORMAT='xml'" in result.stderr

    def test_broken_config_keeps_help_working(self, home: Path) -> None:
        config_module.get_config().config_file.write_text("[display\nformat =")
        assert help_default(run("--help")) == "text"

    def test_help_leaves_the_option_default_alone(self, home: Path) -> None:
        save(format="json")
        assert help_default(run("--help")) == "json"
        (option,) = (p for p in main.params if p.name == "output_format")
        assert option.default == "text"
        assert is_text(run("--format", "text", "config"))
        assert is_json(run("config"))


class TestThemePrecedence:
    def test_default_theme(self, home: Path, probe: None) -> None:
        assert run("probe").stdout.strip() == DEFAULT_LOOK

    def test_env_beats_default(self, home: Path, probe: None) -> None:
        assert run("probe", MC_THEME="mono").stdout.strip() == MONO_LOOK

    def test_env_is_case_insensitive(self, home: Path, probe: None) -> None:
        assert run("probe", MC_THEME="MONO").stdout.strip() == MONO_LOOK

    def test_saved_theme_applies(self, home: Path, probe: None) -> None:
        save(theme="mono")
        assert run("probe").stdout.strip() == MONO_LOOK

    @pytest.mark.parametrize(
        ("env", "saved", "look"),
        [
            ("default", "mono", DEFAULT_LOOK),
            ("mono", "default", MONO_LOOK),
            ("mono", "mono", MONO_LOOK),
        ],
    )
    def test_env_beats_saved(
        self, home: Path, probe: None, env: str, saved: str, look: str
    ) -> None:
        save(theme=saved)
        assert run("probe", MC_THEME=env).stdout.strip() == look

    def test_invalid_env_warns_and_falls_through(self, home: Path, probe: None) -> None:
        save(theme="mono")
        result = run("probe", MC_THEME="neon")
        assert result.stdout.strip() == MONO_LOOK
        assert "ignoring MC_THEME='neon'" in result.stderr

    def test_no_color_option_beats_theme(self, home: Path, probe: None) -> None:
        out = run("--no-color", "probe", MC_THEME="default").stdout.strip()
        assert out.startswith("default mono unicode=False")

    def test_no_color_env_beats_theme(self, home: Path, probe: None) -> None:
        out = run("probe", MC_THEME="default", NO_COLOR="1").stdout.strip()
        assert out.startswith("default mono unicode=False")

    def test_theme_never_changes_the_tier_or_glyphs(self, home: Path, probe: None) -> None:
        out = run("probe", MC_THEME="mono", FORCE_COLOR="3").stdout.strip()
        assert out == MONO_LOOK


class TestMachineReadableOutput:
    def test_theme_and_colour_never_change_json(self, home: Path) -> None:
        plain = run("--format", "json", "config")
        themed = run("config", MC_FORMAT="json", MC_THEME="mono", NO_COLOR="1")
        assert plain.exit_code == themed.exit_code == 0
        assert themed.stdout == plain.stdout
        assert "\x1b" not in themed.stdout

    def test_theme_never_changes_piped_records(self, home: Path) -> None:
        assert run("config", MC_THEME="mono").stdout == run("config").stdout


class TestSavedSettingsUntouched:
    def test_env_values_are_never_saved(self, home: Path) -> None:
        save(format="text", theme="default")
        config_file = config_module.get_config().config_file
        before = config_file.read_bytes()
        assert is_json(run("config", MC_FORMAT="json", MC_THEME="mono"))
        assert config_file.read_bytes() == before
        assert Config(config_file.parent).get_display_preferences()["theme"] == "default"

    def test_env_values_leave_a_file_without_display_alone(self, home: Path) -> None:
        config_file = config_module.get_config().config_file
        old = "[player]\nvolume = 50\n"
        config_file.write_text(old)
        assert is_json(run("config", MC_FORMAT="json", MC_THEME="mono"))
        assert config_file.read_text() == old


class TestThemeRegistry:
    def test_config_and_style_agree_on_the_names(self) -> None:
        assert tuple(THEMES) == DISPLAY_THEMES
        assert THEMES["default"] is THEME

    def test_mono_theme_keeps_every_role_without_colour(self) -> None:
        assert set(MONO_THEME.styles) == set(THEME.styles)
        assert all(style.color is None for style in MONO_THEME.styles.values())
        assert MONO_THEME.styles["title"].bold is True

    def test_outside_a_command_the_env_decides(self) -> None:
        assert active_theme_name({"MC_THEME": "mono"}) == "mono"
        assert active_theme_name({"MC_THEME": "neon"}) == "default"
        assert active_theme_name({}) == "default"

    def test_meter_gradient_only_with_the_default_theme(self) -> None:
        assert meter_style(50, ColorTier.TRUECOLOR, theme="default") == "#ffc800"
        assert meter_style(50, ColorTier.TRUECOLOR, theme="mono") == "meter.mid"

    def test_saved_theme_is_case_insensitive(self, tmp_path: Path) -> None:
        (tmp_path / "config.toml").write_text('[display]\ntheme = "MONO"\n')
        assert Config(tmp_path).get_display_preferences()["theme"] == "mono"

    def test_invalid_saved_theme_falls_back(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        (tmp_path / "config.toml").write_text('[display]\ntheme = "neon"\n')
        with caplog.at_level(logging.WARNING, logger="music_cli.config"):
            assert Config(tmp_path).get_display_preferences()["theme"] == "default"
        assert "display.theme" in caplog.text
