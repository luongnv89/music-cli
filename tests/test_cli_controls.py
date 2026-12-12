"""Playback controls and the volume meter (issue #192).

The daemon client is mocked; stdout and stderr are checked separately.
Rendering is checked through pure builders with explicit capabilities, so
nothing depends on the terminal, platform or encoding the suite runs in.
"""

from __future__ import annotations

import io
import json
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner

from music_cli.cli import app as app_mod
from music_cli.cli import main, runtime
from music_cli.cli.controls import ACTIONS, action_line, action_record, run_volume, volume_meter
from music_cli.cli.render import render_text
from music_cli.cli.style import ColorTier, TerminalCaps

ESC = "\x1b"
FULL = "\u2588"
TRACK = {"title": "Groove Salad", "source": "https://ice1.somafm.com/gs", "source_type": "radio"}
PLAYING = {"state": "playing", "track": TRACK, "volume": 70}
STOPPED = {"state": "stopped", "track": None, "volume": 70}
REPLIES = {
    "stop": {"status": "stopped"},
    "pause": {"status": "paused"},
    "resume": {"status": "playing"},
    "next": {"status": "playing_next"},
}
METHODS = {"stop": "stop", "pause": "pause", "resume": "resume", "next": "next_track"}
# command name or alias -> action
COMMANDS = {
    "stop": "stop",
    "s": "stop",
    "pause": "pause",
    "pp": "pause",
    "resume": "resume",
    "r": "resume",
    "next": "next",
    "n": "next",
}


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """No update notice, and no colour variables leaking in from the host."""
    monkeypatch.setattr(app_mod, "_update_checked", True)
    for name in ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "TERM", "COLORTERM", "WT_SESSION"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """A daemon client that succeeds; status() reports PLAYING (STOPPED after stop)."""
    mock = MagicMock()
    for action, method in METHODS.items():
        getattr(mock, method).return_value = dict(REPLIES[action])
    mock.status.return_value = PLAYING

    def stop():
        mock.status.return_value = STOPPED
        return {"status": "stopped"}

    mock.stop.side_effect = stop
    mock.send_command.return_value = {"volume": 65}
    mock.set_volume.side_effect = lambda level: {"volume": level}
    monkeypatch.setattr(runtime, "ensure_daemon", lambda: mock)
    return mock


def caps(width: int = 80, *, unicode: bool = True) -> TerminalCaps:
    return TerminalCaps(color_tier=ColorTier.MONO, unicode=unicode, width=width, is_tty=True)


def record(action: str, track: dict | None = TRACK) -> dict:
    return {"action": action, "status": REPLIES[action]["status"], "track": track}


# ---------------------------------------------------------------------------
# AC1 - one-line feedback with title and source
# ---------------------------------------------------------------------------


class TestActionLine:
    @pytest.mark.parametrize(
        "action, expected",
        [
            ("stop", "Stopped: Groove Salad [radio]"),
            ("pause", "Paused: Groove Salad [radio]"),
            ("resume", "Resumed: Groove Salad [radio]"),
            ("next", "Next: Groove Salad [radio]"),
        ],
    )
    def test_title_and_source(self, action, expected) -> None:
        assert action_line(record(action), unicode=True) == f"{ACTIONS[action][0]} {expected}"

    @pytest.mark.parametrize(
        "action, expected",
        [
            ("stop", "[stopped] Stopped"),
            ("pause", "[paused] Paused"),
            ("resume", "[resumed] Resumed"),
            ("next", "[skip] Skipped to next track"),
        ],
    )
    def test_without_a_track_in_ascii(self, action, expected) -> None:
        assert action_line(record(action, None), unicode=False) == expected

    def test_source_stands_in_for_a_missing_title(self) -> None:
        track = {"title": None, "source": "/music/a.mp3", "source_type": "local"}
        assert action_line(record("pause", track), unicode=False) == (
            "[paused] Paused: /music/a.mp3 [local]"
        )

    def test_no_source_type_drops_the_brackets(self) -> None:
        track = {"title": "Song", "source": None, "source_type": None}
        assert action_line(record("pause", track), unicode=False) == "[paused] Paused: Song"

    def test_control_characters_are_escaped(self) -> None:
        track = {"title": "Evil\x1b[31mRed\nTwo", "source": None, "source_type": "radio"}
        line = action_line(record("pause", track), unicode=False)
        assert ESC not in line and "\n" not in line
        assert "Evil\\x1b[31mRed\\nTwo" in line

    def test_record_prefers_the_reply_track(self) -> None:
        reply = {"status": "playing_next", "track": {"title": "From reply"}}
        result = action_record("next", reply, PLAYING)
        assert result["track"]["title"] == "From reply"

    @pytest.mark.parametrize("status", [None, {"state": "playing", "track": "nope"}])
    def test_record_without_a_usable_track(self, status) -> None:
        assert action_record("pause", {"status": "paused"}, status)["track"] is None


class TestControlCommands:
    @pytest.mark.parametrize("cmd", list(COMMANDS))
    def test_one_line_with_title_and_source(self, runner, client, cmd) -> None:
        result = runner.invoke(main, ["--no-color", cmd])
        assert result.exit_code == 0, result.output
        lines = result.stdout.splitlines()
        assert len(lines) == 1
        assert lines[0].startswith(ACTIONS[COMMANDS[cmd]][1])
        assert lines[0].endswith(": Groove Salad [radio]")
        assert result.stderr == ""
        getattr(client, METHODS[COMMANDS[cmd]]).assert_called_once_with()

    def test_unicode_glyph_by_default(self, runner, client) -> None:
        result = runner.invoke(main, ["pause"])
        assert result.stdout == f"{ACTIONS['pause'][0]} Paused: Groove Salad [radio]\n"

    def test_ascii_when_the_stream_cannot_encode_glyphs(self, client) -> None:
        result = CliRunner(charset="cp1252").invoke(main, ["pause"])
        assert result.exit_code == 0, result.output
        assert result.stdout == "[paused] Paused: Groove Salad [radio]\n"

    def test_stop_reads_the_track_before_stopping(self, runner, client) -> None:
        result = runner.invoke(main, ["stop"])
        assert result.exit_code == 0, result.output
        assert "Groove Salad" in result.stdout
        names = [call[0] for call in client.method_calls]
        assert names == ["status", "stop"]

    @pytest.mark.parametrize("action", ["pause", "resume", "next"])
    def test_other_controls_read_the_track_after(self, runner, client, action) -> None:
        runner.invoke(main, [action])
        assert [call[0] for call in client.method_calls] == [METHODS[action], "status"]

    def test_reply_track_skips_the_status_lookup(self, runner, client) -> None:
        client.next_track.return_value = {"track": {"title": "Next Up", "source_type": "local"}}
        result = runner.invoke(main, ["--no-color", "next"])
        assert result.stdout == "[skip] Next: Next Up [local]\n"
        client.status.assert_not_called()

    @pytest.mark.parametrize(
        "status",
        [ConnectionError("gone"), {"error": "busy"}, "not a dict", {"state": "playing"}],
        ids=["unreachable", "error", "not-a-dict", "no-track"],
    )
    def test_status_lookup_is_best_effort(self, runner, client, status) -> None:
        if isinstance(status, Exception):
            client.status.side_effect = status
        else:
            client.status.return_value = status
        result = runner.invoke(main, ["--no-color", "pause"])
        assert result.exit_code == 0, result.output
        assert result.stdout == "[paused] Paused\n"
        assert result.stderr == ""

    @pytest.mark.parametrize("cmd", list(COMMANDS))
    def test_json_object(self, runner, client, cmd) -> None:
        result = runner.invoke(main, ["--format", "json", cmd])
        assert result.exit_code == 0, result.output
        action = COMMANDS[cmd]
        assert json.loads(result.stdout) == {
            "action": action,
            "status": REPLIES[action]["status"],
            "track": {**TRACK, "artist": None, "duration": None},
        }
        assert result.stdout.count("\n") == 1

    def test_json_track_is_null_when_unknown(self, runner, client) -> None:
        client.status.return_value = STOPPED
        result = runner.invoke(main, ["--format", "json", "pause"])
        assert json.loads(result.stdout) == {"action": "pause", "status": "paused", "track": None}


# ---------------------------------------------------------------------------
# AC3 - failures on stderr with a nonzero exit
# ---------------------------------------------------------------------------


class TestFailures:
    @pytest.mark.parametrize("fmt", ["text", "json"])
    @pytest.mark.parametrize("cmd", list(COMMANDS))
    def test_daemon_error(self, runner, client, cmd, fmt) -> None:
        method = getattr(client, METHODS[COMMANDS[cmd]])
        method.side_effect = None
        method.return_value = {"error": "Auto-play not enabled"}
        result = runner.invoke(main, ["--format", fmt, cmd])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == "Error: Auto-play not enabled\n"

    @pytest.mark.parametrize("fmt", ["text", "json"])
    @pytest.mark.parametrize("cmd", list(COMMANDS))
    def test_connection_error(self, runner, client, cmd, fmt) -> None:
        getattr(client, METHODS[COMMANDS[cmd]]).side_effect = ConnectionError("daemon not running")
        result = runner.invoke(main, ["--format", fmt, cmd])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == "Error: daemon not running\n"

    def test_unusable_reply(self, runner, client) -> None:
        client.pause.return_value = "garbage"
        result = runner.invoke(main, ["pause"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "Error: unexpected reply from the daemon" in result.stderr

    def test_hostile_error_is_escaped(self, runner, client) -> None:
        client.pause.return_value = {"error": "bad\x1b[2Jthing"}
        result = runner.invoke(main, ["pause"])
        assert ESC not in result.stderr
        assert result.exit_code == 1


# ---------------------------------------------------------------------------
# AC2 - volume meter on terminals, clean values in machine modes
# ---------------------------------------------------------------------------


class TestVolumeMeter:
    @pytest.mark.parametrize("level, filled", [(0, 0), (50, 20), (100, 40)])
    def test_bar_and_percentage(self, level, filled) -> None:
        out = render_text(volume_meter(level), caps(120))
        assert out.count("\n") == 1
        assert out.startswith("Volume ")
        assert out.rstrip().endswith(f"{level}%")
        assert out.count(FULL) == filled

    def test_meter_does_not_stretch_to_the_terminal(self) -> None:
        out = render_text(volume_meter(50), caps(200)).rstrip("\n")
        assert len(out.rstrip()) <= 52

    def test_ascii_meter(self) -> None:
        out = render_text(volume_meter(50), caps(80, unicode=False))
        assert "#" * 20 in out and "-" * 20 in out and "50%" in out

    @pytest.mark.parametrize("width", [40, 24, 20])
    def test_narrow_terminal_keeps_the_number(self, width) -> None:
        out = render_text(volume_meter(73), caps(width))
        assert "73%" in out
        assert all(len(line) <= width for line in out.splitlines())

    def test_terminal_shows_the_meter(self, monkeypatch, client) -> None:
        class Tty(io.StringIO):
            encoding = "utf-8"

            def isatty(self) -> bool:
                return True

        monkeypatch.setenv("COLUMNS", "80")
        monkeypatch.setenv("NO_COLOR", "1")
        stream = Tty()
        monkeypatch.setattr("sys.stdout", stream)
        run_volume(client, None)
        out = stream.getvalue()
        assert "Volume" in out and "65%" in out and "#" in out


class TestVolCommand:
    def test_get_on_a_pipe_is_the_bare_number(self, runner, client) -> None:
        result = runner.invoke(main, ["vol"])
        assert result.exit_code == 0, result.output
        assert result.stdout == "65\n"
        client.send_command.assert_called_once_with("volume")

    @pytest.mark.parametrize("level", [0, 50, 100])
    def test_set_on_a_pipe(self, runner, client, level) -> None:
        result = runner.invoke(main, ["vol", str(level)])
        assert result.exit_code == 0, result.output
        assert result.stdout == f"{level}\n"
        client.set_volume.assert_called_once_with(level)

    @pytest.mark.parametrize("args, expected", [([], 65), (["0"], 0), (["100"], 100)])
    @pytest.mark.parametrize("name", ["vol", "volume"])
    def test_json(self, runner, client, name, args, expected) -> None:
        result = runner.invoke(main, ["--format", "json", name, *args])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout) == {"volume": expected}

    def test_set_falls_back_to_the_requested_level(self, runner, client) -> None:
        client.set_volume.side_effect = lambda level: {}
        assert runner.invoke(main, ["vol", "30"]).stdout == "30\n"

    def test_reported_float_is_a_whole_percentage(self, runner, client) -> None:
        client.send_command.return_value = {"volume": 49.6}
        assert runner.invoke(main, ["vol"]).stdout == "50\n"

    @pytest.mark.parametrize("level", ["-1", "101"])
    def test_out_of_range_is_a_usage_error(self, runner, client, level) -> None:
        result = runner.invoke(main, ["vol", level])
        assert result.exit_code == 2
        assert result.stdout == ""
        client.set_volume.assert_not_called()

    @pytest.mark.parametrize(
        "reply, message",
        [
            ({"error": "player crashed"}, "Error: player crashed"),
            ({}, "Error: the daemon did not report a volume"),
            ({"volume": float("nan")}, "Error: the daemon did not report a volume"),
            ({"volume": True}, "Error: the daemon did not report a volume"),
        ],
        ids=["error", "missing", "nan", "bool"],
    )
    @pytest.mark.parametrize("fmt", ["text", "json"])
    def test_get_failures(self, runner, client, reply, message, fmt) -> None:
        client.send_command.return_value = reply
        result = runner.invoke(main, ["--format", fmt, "vol"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == message + "\n"

    @pytest.mark.parametrize("fmt", ["text", "json"])
    def test_set_failure(self, runner, client, fmt) -> None:
        client.set_volume.side_effect = lambda level: {"error": "player crashed"}
        result = runner.invoke(main, ["--format", fmt, "vol", "40"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == "Error: player crashed\n"

    @pytest.mark.parametrize("args", [[], ["40"]])
    def test_connection_error(self, runner, client, args) -> None:
        client.send_command.side_effect = ConnectionError("daemon not running")
        client.set_volume.side_effect = ConnectionError("daemon not running")
        result = runner.invoke(main, ["vol", *args])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == "Error: daemon not running\n"


class TestPlayUnchanged:
    def test_play_still_rejects_json(self, runner, client) -> None:
        result = runner.invoke(main, ["--format", "json", "play", "song.mp3"])
        assert result.exit_code == 2
        assert result.stdout == ""
        client.play.assert_not_called()
