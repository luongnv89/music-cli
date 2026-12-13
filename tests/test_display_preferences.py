"""Persistent display preferences in config.toml's [display] table (#203).

Every test gets its own HOME, so a saved preference never leaks into the
session-wide config the rest of the suite shares (see conftest.py).
"""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator
from pathlib import Path

import click
import pytest
from click.testing import CliRunner, Result

import music_cli.config as config_module
from music_cli.cli import main
from music_cli.cli.common import icon
from music_cli.cli.style import ColorTier, resolve_caps
from music_cli.config import DEFAULT_DISPLAY_PREFERENCES, Config

DEFAULTS = {"format": "text", "no_color": False, "theme": "default"}
PLAY = chr(0x25B6)
COLOUR = f"truecolor unicode=True icon={PLAY}"
MONO = "mono unicode=False icon=[playing]"


class TTY(io.StringIO):
    """A UTF-8 terminal stream, so only the preferences decide colour and glyphs."""

    encoding = "utf-8"

    def isatty(self) -> bool:
        return True


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fresh HOME whose config directory no other test touches."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    for name in ("NO_COLOR", "FORCE_COLOR", "MC_FORMAT", "MC_THEME"):
        monkeypatch.delenv(name, raising=False)
    config_module._config = None
    return tmp_path


def save(**prefs: object) -> None:
    """Save preferences as one invocation would, then forget the instance."""
    config = config_module.get_config()
    for name, value in prefs.items():
        config.set_display_preference(name, value)
    config_module._config = None  # the next invocation reads config.toml again


def run(*args: str) -> Result:
    config_module._config = None
    return CliRunner().invoke(main, list(args))


@pytest.fixture
def probe() -> Iterator[None]:
    """A temporary `mc probe` that reports the display settings it ran with."""

    @click.command("probe")
    def probe_cmd() -> None:
        caps = resolve_caps(TTY(), env={"COLORTERM": "truecolor"})
        click.echo(f"{caps.color_tier.value} unicode={caps.unicode} icon={icon(PLAY)}")

    main.add_command(probe_cmd)
    try:
        yield
    finally:
        main.commands.pop("probe", None)


class TestStorage:
    def test_existing_config_without_display_needs_no_migration(self, tmp_path: Path) -> None:
        old = '[player]\nbackend = "ffplay"\nvolume = 50\n'
        (tmp_path / "config.toml").write_text(old)
        config = Config(tmp_path)
        assert config.get_display_preferences() == DEFAULTS
        assert (tmp_path / "config.toml").read_text() == old  # never rewritten on load

    def test_new_config_file_lists_the_defaults(self, tmp_path: Path) -> None:
        config = Config(tmp_path)
        assert config.get("display") == DEFAULT_DISPLAY_PREFERENCES
        assert config.get_display_preferences() == DEFAULTS

    def test_saved_preferences_survive_a_new_instance(self, tmp_path: Path) -> None:
        (tmp_path / "config.toml").write_text("[player]\nvolume = 50\n")
        config = Config(tmp_path)
        config.set_display_preference("format", "json")
        config.set_display_preference("no_color", True)
        later = Config(tmp_path)
        assert later.get_display_preferences() == {**DEFAULTS, "format": "json", "no_color": True}
        assert later.get("player.volume") == 50  # the rest of the file is kept

    def test_one_saved_key_keeps_the_other_default(self, tmp_path: Path) -> None:
        (tmp_path / "config.toml").write_text("[display]\nno_color = true\n")
        assert Config(tmp_path).get_display_preferences() == {**DEFAULTS, "no_color": True}

    def test_format_is_case_insensitive(self, tmp_path: Path) -> None:
        (tmp_path / "config.toml").write_text('[display]\nformat = "JSON"\n')
        assert Config(tmp_path).get_display_preferences()["format"] == "json"

    @pytest.mark.parametrize(
        "toml",
        [
            '[display]\nformat = "xml"\nno_color = "yes"\n',
            "[display]\nformat = 1\nno_color = 1\n",
            'display = "dark"\n',
        ],
    )
    def test_invalid_saved_values_fall_back_to_defaults(
        self, tmp_path: Path, toml: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        (tmp_path / "config.toml").write_text(toml)
        with caplog.at_level(logging.WARNING, logger="music_cli.config"):
            assert Config(tmp_path).get_display_preferences() == DEFAULTS
        assert "Ignoring" in caplog.text

    @pytest.mark.parametrize(
        ("name", "value"),
        [("format", "xml"), ("format", 1), ("no_color", "yes"), ("no_color", 1), ("theme", "x")],
    )
    def test_invalid_values_are_not_saved(self, tmp_path: Path, name: str, value: object) -> None:
        config = Config(tmp_path)
        with pytest.raises(ValueError):
            config.set_display_preference(name, value)
        assert Config(tmp_path).get_display_preferences() == DEFAULTS

    def test_saving_replaces_a_display_value_that_is_not_a_table(self, tmp_path: Path) -> None:
        (tmp_path / "config.toml").write_text('display = "dark"\n')
        Config(tmp_path).set_display_preference("format", "json")
        assert Config(tmp_path).get_display_preferences()["format"] == "json"


class TestFormatPreference:
    def test_defaults_when_nothing_is_saved(self, home: Path) -> None:
        result = run("config")
        assert result.exit_code == 0, result.output
        assert "configuration.config_file\t" in result.stdout

    def test_saved_json_applies_on_a_later_invocation(self, home: Path) -> None:
        save(format="json")
        result = run("config")
        assert result.exit_code == 0, result.output
        assert set(json.loads(result.stdout)) == {"configuration", "library", "runtime"}

    def test_explicit_text_beats_saved_json(self, home: Path) -> None:
        save(format="json")
        result = run("--format", "text", "config")
        assert result.exit_code == 0, result.output
        assert "configuration.config_file\t" in result.stdout

    def test_explicit_json_beats_saved_text(self, home: Path) -> None:
        save(format="text")
        result = run("--format", "json", "config")
        assert result.exit_code == 0, result.output
        assert "configuration" in json.loads(result.stdout)

    def test_saved_json_falls_back_to_text_without_json_support(self, home: Path) -> None:
        save(format="json")
        result = run("mood")
        assert result.exit_code == 0, result.output
        assert "focus" in result.stdout

    def test_explicit_json_is_still_rejected_without_json_support(self, home: Path) -> None:
        save(format="json")
        result = run("--format", "json", "mood")
        assert result.exit_code == 2
        assert result.stdout == ""

    def test_unreadable_config_keeps_the_defaults(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken() -> Config:
            raise OSError("config directory not writable")

        monkeypatch.setattr("music_cli.cli.app.get_config", broken)
        result = CliRunner().invoke(main, ["mood"])
        assert result.exit_code == 0, result.output
        assert "focus" in result.stdout


class TestNoColorPreference:
    def test_colour_and_unicode_by_default(self, home: Path, probe: None) -> None:
        assert run("probe").stdout.strip() == COLOUR

    def test_saved_no_color_applies_on_a_later_invocation(self, home: Path, probe: None) -> None:
        save(no_color=True)
        assert run("probe").stdout.strip() == MONO

    def test_saved_false_does_not_undo_the_flag(self, home: Path, probe: None) -> None:
        save(no_color=False)
        assert run("--no-color", "probe").stdout.strip() == MONO

    def test_force_color_beats_saved_no_color(
        self, home: Path, probe: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        save(no_color=True)
        monkeypatch.setenv("FORCE_COLOR", "1")
        assert run("probe").stdout.strip() == COLOUR

    def test_resolve_caps_reads_the_saved_preference_from_the_context(self) -> None:
        ctx = click.Context(click.Command("mc"))
        ctx.params = {"no_color": False}
        ctx.obj = {"saved_no_color": True}
        with ctx:
            caps = resolve_caps(TTY(), env={"COLORTERM": "truecolor"})
        assert caps.color_tier is ColorTier.MONO
        assert caps.unicode is False

    def test_force_color_beats_an_injected_saved_preference(self) -> None:
        caps = resolve_caps(TTY(), env={"FORCE_COLOR": "2"}, no_color=False, saved_no_color=True)
        assert caps.color_tier is ColorTier.EIGHT_BIT
        assert caps.unicode is True

    def test_no_color_env_still_wins_over_saved_false(self) -> None:
        caps = resolve_caps(TTY(), env={"NO_COLOR": "1"}, no_color=False, saved_no_color=False)
        assert caps.color_tier is ColorTier.MONO
