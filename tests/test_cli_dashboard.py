"""The playback status dashboard shared by bare `mc` and `mc status` (#190).

Rendering is checked through render_text() with explicit capabilities, so it
never depends on the terminal the suite runs in. CLI tests mock the daemon
client; a pipe gets plain records, a terminal gets the dashboard.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner
from rich.cells import cell_len

from music_cli.cli import app as app_mod
from music_cli.cli import main
from music_cli.cli.common import INSPIRATIONAL_QUOTES
from music_cli.cli.dashboard import (
    PLAIN_KEYS,
    STATES,
    build_dashboard,
    plain_records,
    status_record,
)
from music_cli.cli.render import render_text
from music_cli.cli.style import ColorTier, TerminalCaps

WIDTHS = [120, 80, 60, 40, 24]
ESC = "\x1b"
FULL, EMPTY, ARROW, TOP_LEFT, SIDE = "\u2588", "\u2591", "\u2192", "\u256d", "\u2502"
CONTEXT = {"time_period": "morning", "day_type": "weekday", "season": "winter", "hour": 9}
LONG_TITLE = (
    "An extremely long track title that keeps going well past the width of any "
    "narrow terminal window \u6771\u4eac Lo-Fi Session Number Forty-Two"
)
LONG_URL = "https://stream.example.com/a/very/long/path/to/the/stream?token=abcdefghijklmnop"

PLAYING = {
    "state": "playing",
    "track": {
        "title": "Groove Salad",
        "artist": "SomaFM",
        "source": "https://ice1.somafm.com/groovesalad-128-mp3",
        "source_type": "radio",
        "duration": None,
        "position": 0.0,
        "metadata": {},
    },
    "volume": 80,
    "auto_play": False,
    "mood": "focus",
    "context": CONTEXT,
}
STOPPED = {"state": "stopped", "track": None, "volume": 80, "auto_play": False, "mood": None}


def state(name: str, **overrides) -> dict:
    """PLAYING with its state (and any other field) replaced."""
    return {**PLAYING, "state": name, **overrides}


def caps(width: int, *, unicode: bool = True) -> TerminalCaps:
    return TerminalCaps(color_tier=ColorTier.MONO, unicode=unicode, width=width, is_tty=True)


def render(response: dict, width: int = 80, *, unicode: bool = True, quote=None) -> str:
    terminal = caps(width, unicode=unicode)
    return render_text(build_dashboard(status_record(response, quote), terminal), terminal)


def row(out: str, label: str) -> str:
    """The rendered line holding *label*, without the panel's side borders."""
    line = next(line for line in out.splitlines() if label in line)
    return line.strip(SIDE + " ")


def squash(value: str) -> str:
    """Rendered text without whitespace or the panel's side borders."""
    return "".join(ch for ch in value if not ch.isspace() and ch not in (SIDE, "|"))


# ---------------------------------------------------------------------------
# AC1 - every playback state, and next actions when nothing is playing
# ---------------------------------------------------------------------------


class TestStates:
    @pytest.mark.parametrize("name", list(STATES))
    def test_state_comes_first(self, name: str) -> None:
        lines = render(state(name)).splitlines()
        assert "Now playing" in lines[0]
        assert STATES[name][1] in lines[1]

    @pytest.mark.parametrize("name", list(STATES))
    def test_ascii_state_badge(self, name: str) -> None:
        out = render(state(name), unicode=False)
        assert f"[{name}]" in out
        assert out.isascii()

    def test_unknown_state_is_shown_by_name(self) -> None:
        assert "Buffering" in render(state("buffering"))
        assert "ReConnecting" in render(state("reConnecting"))

    def test_missing_state_reads_unknown(self) -> None:
        assert status_record({})["state"] == "unknown"
        assert "Unknown" in render({})

    def test_stopped_offers_ways_to_start(self) -> None:
        out = render(STOPPED)
        assert "Nothing is playing." in out
        for command in ("mc play", "mc play -M focus", "mc radio list"):
            assert command in out

    def test_ascii_actions_keep_commands_apart_from_descriptions(self) -> None:
        out = render(STOPPED, 120, unicode=False)
        assert "-> mc play (radio for the time of day)" in out
        assert "mc play radio" not in out

    def test_paused_offers_resume(self) -> None:
        out = render(state("paused"))
        assert "mc resume" in out and "mc stop" in out
        assert "mc radio list" not in out

    def test_error_explains_and_offers_recovery(self) -> None:
        out = render(state("error", track=None))
        assert "Playback stopped with an error." in out
        assert "mc play" in out and "mc daemon restart" in out

    @pytest.mark.parametrize("name", ["playing", "loading"])
    def test_no_actions_while_something_plays(self, name: str) -> None:
        out = render(state(name))
        assert "mc play" not in out and ARROW not in out


# ---------------------------------------------------------------------------
# AC2 - actual data only, no invented progress
# ---------------------------------------------------------------------------


class TestData:
    def test_track_artist_source_mood_context_auto_play(self) -> None:
        out = render(state("playing", auto_play=True), 120)
        for text in ("Groove Salad", "by SomaFM", "radio", PLAYING["track"]["source"]):
            assert text in out
        assert "focus" in out and "morning / weekday" in out
        assert row(out, "Auto-play").endswith(" on")

    def test_auto_play_off(self) -> None:
        assert row(render(PLAYING), "Auto-play").endswith(" off")

    @pytest.mark.parametrize("value", [float("nan"), float("inf")])
    def test_non_finite_numbers_are_dropped(self, value: float) -> None:
        track = {**PLAYING["track"], "duration": value}
        record = status_record(state("playing", volume=value, track=track))
        assert record["volume"] is None and record["track"]["duration"] is None

    def test_absent_metadata_is_omitted_not_invented(self) -> None:
        bare = {"state": "playing", "track": {"source": "/music/a.mp3", "source_type": "local"}}
        out = render(bare)
        assert "/music/a.mp3" in out  # the source stands in for the title
        assert "by " not in out
        for label in ("Mood", "Context", "Volume", "From"):
            assert label not in out

    def test_untitled_sourceless_track(self) -> None:
        assert "Unknown track" in render(state("playing", track={}))

    def test_no_progress_is_rendered(self) -> None:
        out = render(state("playing", track={**PLAYING["track"], "position": 42.0}))
        assert "0:42" not in out and "42" not in out

    def test_record_drops_position(self) -> None:
        record = status_record(PLAYING)
        assert "position" not in record["track"]
        assert "metadata" not in record["track"]

    @pytest.mark.parametrize("volume, shown", [(0, "0%"), (100, "100%"), (55, "55%")])
    def test_volume_meter_shows_its_number(self, volume: int, shown: str) -> None:
        for width in WIDTHS:
            assert shown in render(state("playing", volume=volume), width)

    def test_empty_and_full_meter(self) -> None:
        assert FULL not in render(state("playing", volume=0))
        assert EMPTY not in render(state("playing", volume=100))

    @pytest.mark.parametrize("volume", [None, "loud", True])
    def test_missing_or_bad_volume_is_not_invented(self, volume) -> None:
        assert status_record(state("playing", volume=volume))["volume"] is None
        assert "Volume" not in render(state("playing", volume=volume))

    def test_blank_values_count_as_absent(self) -> None:
        track = {"title": " ", "artist": "", "source": "x.mp3", "source_type": "local"}
        record = status_record(state("playing", track=track, mood=""))
        assert record["track"]["title"] is None and record["track"]["artist"] is None
        assert record["mood"] is None

    def test_context_without_day_type(self) -> None:
        out = render(state("playing", context={"time_period": "night"}))
        assert "night" in out and "night /" not in out


# ---------------------------------------------------------------------------
# Layout - narrow widths, long values, hostile text
# ---------------------------------------------------------------------------


class TestLayout:
    @pytest.mark.parametrize("width", WIDTHS)
    @pytest.mark.parametrize("unicode", [True, False])
    @pytest.mark.parametrize("response", [PLAYING, STOPPED, state("error", track=None)])
    def test_no_line_exceeds_the_width(self, width: int, unicode: bool, response: dict) -> None:
        out = render(response, width, unicode=unicode, quote=INSPIRATIONAL_QUOTES[0])
        assert all(cell_len(line) <= width for line in out.splitlines()), out

    @pytest.mark.parametrize("width", WIDTHS)
    def test_long_title_and_url_survive_whole(self, width: int) -> None:
        track = {"title": LONG_TITLE, "source": LONG_URL, "source_type": "radio"}
        out = squash(render(state("playing", track=track), width))
        assert squash(LONG_TITLE) in out
        assert squash(LONG_URL) in out

    def test_frameless_below_30_columns(self) -> None:
        out = render(PLAYING, 24)
        assert TOP_LEFT not in out and out.splitlines()[0] == "Now playing"

    def test_control_characters_are_escaped(self) -> None:
        track = {"title": "Evil\x1b[31mRed\x07", "artist": "\x1b]0;x\x07"}
        out = render(state("playing", track=track))
        assert ESC not in out and "\x07" not in out
        assert "\\x1b[31mRed" in out

    def test_markup_is_literal(self) -> None:
        out = render(state("playing", track={"title": "[bold]Hi[/bold]"}))
        assert "[bold]Hi[/bold]" in out


# ---------------------------------------------------------------------------
# AC3 - quote opt-in, no version or GitHub; JSON; plain records; CLI wiring
# ---------------------------------------------------------------------------


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_mod, "_update_checked", True)
    for name in ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "TERM", "COLORTERM"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def client():
    mock = MagicMock()
    mock.status.return_value = PLAYING
    with patch("music_cli.cli.runtime.ensure_daemon", return_value=mock):
        yield mock


@pytest.fixture
def tty(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the CliRunner's stdout read as an interactive terminal."""
    monkeypatch.setattr("music_cli.cli.style._is_tty", lambda stream: True)
    monkeypatch.setenv("COLUMNS", "80")


class TestCli:
    def test_piped_status_is_plain_records(self, runner, client) -> None:
        result = runner.invoke(main, ["status"])
        assert result.exit_code == 0, result.output
        lines = result.stdout.splitlines()
        assert [line.split("\t")[0] for line in lines] == list(PLAIN_KEYS)
        assert "state\tplaying" in lines and "artist\tSomaFM" in lines
        assert "auto_play\tfalse" in lines and "volume\t80" in lines

    def test_cp1252_pipe_escapes_what_it_cannot_write(self, client) -> None:
        """#218: a CJK title must not raise on a Windows cp1252 pipe."""
        client.status.return_value = {**PLAYING, "track": {**PLAYING["track"], "title": LONG_TITLE}}
        result = CliRunner(charset="cp1252").invoke(main, ["status"])
        assert result.exit_code == 0, result.exception
        escaped = LONG_TITLE.encode("cp1252", "backslashreplace").decode("cp1252")
        assert f"title\t{escaped}" in result.stdout.splitlines()

    def test_plain_records_of_an_empty_status(self) -> None:
        pairs = dict(plain_records(status_record({"state": "stopped"})))
        assert pairs["title"] is None and pairs["volume"] is None

    @pytest.mark.parametrize("args", [["status"], ["st"], []], ids=["status", "st", "bare"])
    def test_json_status_object(self, runner, client, args) -> None:
        result = runner.invoke(main, ["--format", "json", *args])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout) == {
            "state": "playing",
            "track": {
                "title": "Groove Salad",
                "artist": "SomaFM",
                "source": PLAYING["track"]["source"],
                "source_type": "radio",
                "duration": None,
            },
            "volume": 80,
            "mood": "focus",
            "auto_play": False,
            "context": CONTEXT,
        }

    def test_json_quote_only_when_asked(self, runner, client) -> None:
        result = runner.invoke(main, ["--format", "json", "status", "--quote"])
        assert json.loads(result.stdout)["quote"] in INSPIRATIONAL_QUOTES
        assert result.stdout.count("\n") == 1

    def test_bare_mc_matches_status(self, runner, client) -> None:
        assert runner.invoke(main, []).stdout == runner.invoke(main, ["status"]).stdout

    def test_bare_mc_matches_status_on_a_terminal(self, runner, client, tty) -> None:
        bare = runner.invoke(main, []).stdout
        assert "Now playing" in bare
        assert bare == runner.invoke(main, ["status"]).stdout

    @pytest.mark.parametrize("args", [["status"], []], ids=["status", "bare"])
    def test_no_quote_version_or_github_by_default(self, runner, client, tty, args) -> None:
        out = runner.invoke(main, args).stdout
        assert "Now playing" in out
        assert not any(quote in out for quote in INSPIRATIONAL_QUOTES)
        assert "Version" not in out and "GitHub" not in out and "github.com" not in out

    def test_quote_is_opt_in(self, runner, client, tty) -> None:
        with patch("music_cli.cli.playback.get_random_quote", return_value="Q-MARK"):
            out = runner.invoke(main, ["status", "--quote"]).stdout
        assert "Q-MARK" in out and "Now playing" in out

    def test_piped_quote_record(self, runner, client) -> None:
        with patch("music_cli.cli.playback.get_random_quote", return_value="Q-MARK"):
            out = runner.invoke(main, ["status", "--quote"]).stdout
        assert out.splitlines()[-1] == "quote\tQ-MARK"

    def test_terminal_dashboard(self, runner, client, tty) -> None:
        client.status.return_value = STOPPED
        out = runner.invoke(main, ["st"]).stdout
        assert "Stopped" in out and "mc play -M focus" in out

    def test_terminal_no_color_is_ascii(self, runner, client, tty) -> None:
        out = runner.invoke(main, ["--no-color", "status"]).stdout
        assert "[playing]" in out and ESC not in out and out.isascii()

    @pytest.mark.parametrize("fmt", ["text", "json"])
    def test_daemon_error_goes_to_stderr(self, runner, client, fmt) -> None:
        client.status.return_value = {"error": "player crashed"}
        result = runner.invoke(main, ["--format", fmt, "status"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "Error: player crashed" in result.stderr

    def test_connection_error(self, runner, client) -> None:
        client.status.side_effect = ConnectionError("socket gone")
        result = runner.invoke(main, ["status"])
        assert result.exit_code == 1
        assert "Error: socket gone" in result.stderr

    def test_help_lists_quote(self, runner) -> None:
        result = runner.invoke(main, ["status", "--help"])
        assert result.exit_code == 0
        assert "--quote" in result.stdout
