"""`mc config` and `mc daemon` output (#199).

`mc config` groups the paths music-cli actually uses into configuration,
library and runtime sections. `mc daemon` gives one concise line per action,
with the PID when one is known, and a JSON object under --format json. Daemon
process calls are mocked: these tests check what is printed and that the
lifecycle calls happen exactly as before.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pytest
from click.testing import CliRunner
from rich.cells import cell_len

from music_cli.cli import app as app_mod
from music_cli.cli import main
from music_cli.cli import misc as misc_mod

ANSI = re.compile(r"\x1b\[[0-9;]*m")
SIDE = chr(0x2502)  # the panel's vertical border
CORNERS = (chr(0x256D), chr(0x2570))  # top-left and bottom-left corners
LONG_DIR = "/home/jane/a very long directory name with spaces/" + "nested-folder-" * 6 + "music-cli"
WIN_DIR = r"C:\Users\Jane Doe\AppData\Local\music-cli"
GROUPS = {
    "configuration": ["config_dir", "config_file", "radios_file"],
    "library": [
        "music_dir",
        "history_file",
        "ai_tracks_file",
        "ai_music_dir",
        "youtube_cache_dir",
        "youtube_cache_file",
    ],
    "runtime": ["ipc_address", "pid_file", "daemon_log", "auth_token_file"],
}


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_mod, "_update_checked", True)
    for name in ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "TERM", "COLORTERM"):
        monkeypatch.delenv(name, raising=False)


def tty(monkeypatch: pytest.MonkeyPatch, columns: int) -> None:
    """Make the CliRunner's stdout read as a terminal *columns* wide."""
    monkeypatch.setattr("music_cli.cli.style._is_tty", lambda stream: True)
    monkeypatch.setenv("COLUMNS", str(columns))


def fake_paths(monkeypatch: pytest.MonkeyPatch, root: str, sep: str = "/") -> dict[str, str]:
    """Point `mc config` at paths under *root*; return the expected values."""
    join = sep.join
    expected = {
        "config_dir": root,
        "config_file": join([root, "config.toml"]),
        "radios_file": join([root, "radios.txt"]),
        "music_dir": join([root, "My Music"]),
        "history_file": join([root, "history.jsonl"]),
        "ai_tracks_file": join([root, "ai_tracks.json"]),
        "ai_music_dir": join([root, "ai_music"]),
        "youtube_cache_dir": join([root, "youtube_cache"]),
        "youtube_cache_file": join([root, "youtube_cache.json"]),
        "ipc_address": join([root, "music-cli.sock"]),
        "pid_file": join([root, "music-cli.pid"]),
        "daemon_log": join([root, "daemon.log"]),
        "auth_token_file": join([root, "daemon_token"]),
    }
    config = SimpleNamespace(
        socket_path=expected["ipc_address"],
        **{
            k: v for k, v in expected.items() if k not in ("music_dir", "daemon_log", "ipc_address")
        },
    )
    provider = MagicMock()
    provider.get_daemon_log_file.side_effect = lambda d: join([str(d), "daemon.log"])
    monkeypatch.setattr(misc_mod, "get_config", lambda: config)
    monkeypatch.setattr(misc_mod, "get_path_provider", lambda: provider)
    monkeypatch.setattr(misc_mod, "is_windows", lambda: False)  # POSIX branch on every host
    monkeypatch.setattr(
        "music_cli.sources.local.LocalSource",
        lambda: SimpleNamespace(music_dir=expected["music_dir"]),
    )
    return expected


def wrapped_paths(output: str) -> dict[str, str]:
    """Each label's path rejoined from its wrapped terminal rows, spaces kept.

    A wrapped path sits under its label in rows indented by two spaces; every
    row but the last is exactly full, so joining the rows restores the path.
    """
    rows: dict[str, str] = {}
    label = ""
    for line in ANSI.sub("", output).splitlines():
        if line.startswith(CORNERS):
            continue
        if line.startswith(SIDE + " ") and line.endswith(" " + SIDE):
            line = line[2:-2]
        if line.startswith("  ") and label:
            rows[label] += line[2:]
        else:
            label = line.rstrip()
            rows[label] = ""
    labels = {label: key for _, fields in misc_mod.CONFIG_GROUPS.values() for key, label in fields}
    return {labels[label]: path.rstrip() for label, path in rows.items() if path}


# ---------------------------------------------------------------------------
# mc config
# ---------------------------------------------------------------------------


class TestConfigJson:
    def test_groups_every_actual_path(self, runner, monkeypatch) -> None:
        expected = fake_paths(monkeypatch, LONG_DIR)
        result = runner.invoke(main, ["--format", "json", "config"])
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert {group: list(values) for group, values in data.items()} == GROUPS
        for values in data.values():
            for key, value in values.items():
                assert value == expected[key]  # long and spaced paths intact

    def test_real_config_paths(self, runner) -> None:
        result = runner.invoke(main, ["--format", "json", "config"])
        assert result.exit_code == 0, result.output
        data = json.loads(result.stdout)
        assert data["runtime"]["daemon_log"].endswith("daemon.log")
        assert data["library"]["music_dir"].endswith("Music")
        assert data["configuration"]["config_file"].endswith("config.toml")

    def test_windows_shows_the_tcp_endpoint(self, runner, monkeypatch) -> None:
        expected = fake_paths(monkeypatch, WIN_DIR, sep="\\")
        monkeypatch.setattr(misc_mod, "is_windows", lambda: True)
        result = runner.invoke(main, ["--format", "json", "config"])
        data = json.loads(result.stdout)
        assert data["runtime"]["ipc_address"] == "tcp://127.0.0.1:44556"
        assert data["configuration"]["config_file"] == expected["config_file"]
        assert data["library"]["music_dir"] == WIN_DIR + "\\My Music"


class TestConfigPlain:
    def test_piped_output_is_grouped_records(self, runner, monkeypatch) -> None:
        expected = fake_paths(monkeypatch, LONG_DIR)
        result = runner.invoke(main, ["config"])
        assert result.exit_code == 0, result.output
        records = [line.split("\t") for line in result.stdout.splitlines()]
        assert [key for key, _ in records] == [
            f"{group}.{key}" for group, keys in GROUPS.items() for key in keys
        ]
        assert all(value == expected[key.split(".")[1]] for key, value in records)
        assert "\x1b" not in result.stdout

    def test_windows_backslashes_are_escaped_on_a_pipe(self, runner, monkeypatch) -> None:
        fake_paths(monkeypatch, WIN_DIR, sep="\\")
        monkeypatch.setattr(misc_mod, "is_windows", lambda: True)
        lines = dict(
            line.split("\t") for line in runner.invoke(main, ["config"]).stdout.splitlines()
        )
        assert lines["configuration.config_dir"] == WIN_DIR.replace("\\", "\\\\")
        assert lines["runtime.ipc_address"] == "tcp://127.0.0.1:44556"

    def test_cp1252_pipe_escapes_what_it_cannot_write(self, monkeypatch) -> None:
        """#218: a CJK home directory must not raise on a Windows cp1252 pipe."""
        fake_paths(monkeypatch, "/home/" + chr(0x6771) + chr(0x4EAC))
        result = CliRunner(charset="cp1252").invoke(main, ["config"])
        assert result.exit_code == 0, result.exception
        assert "configuration.config_dir\t/home/\\u6771\\u4eac" in result.stdout.splitlines()


class TestConfigTerminal:
    @pytest.mark.parametrize("columns", [120, 60, 40, 24])
    def test_wrapping_keeps_every_character(self, runner, monkeypatch, columns) -> None:
        expected = fake_paths(monkeypatch, LONG_DIR)
        tty(monkeypatch, columns)
        result = runner.invoke(main, ["config"])
        assert result.exit_code == 0, result.output
        for title in ("Configuration", "Library", "Runtime"):
            assert title in result.stdout
        assert wrapped_paths(result.stdout) == expected  # spaces at breaks kept
        assert all(cell_len(line) <= columns for line in ANSI.sub("", result.stdout).splitlines())

    def test_wide_terminal_shows_paths_whole(self, runner, monkeypatch) -> None:
        expected = fake_paths(monkeypatch, "/srv/My Music Box")
        tty(monkeypatch, 120)
        text = ANSI.sub("", runner.invoke(main, ["config"]).stdout)
        for value in expected.values():
            assert value in text
        assert "Daemon log" in text and "Local music" in text

    def test_windows_paths_keep_their_backslashes(self, runner, monkeypatch) -> None:
        expected = fake_paths(monkeypatch, WIN_DIR, sep="\\")
        monkeypatch.setattr(misc_mod, "is_windows", lambda: True)
        tty(monkeypatch, 40)
        paths = wrapped_paths(runner.invoke(main, ["config"]).stdout)
        assert paths["history_file"] == expected["history_file"]
        assert paths["music_dir"] == WIN_DIR + "\\My Music"


class TestFold:
    """misc._fold cuts by cell, whatever rich version is installed."""

    @pytest.mark.parametrize("width", [1, 7, 24])
    def test_spaced_path_rejoins_exactly(self, width) -> None:
        chunks = misc_mod._fold(LONG_DIR, width)
        assert "".join(chunks) == LONG_DIR
        assert all(cell_len(chunk) == width for chunk in chunks[:-1])
        assert 0 < cell_len(chunks[-1]) <= width

    @pytest.mark.parametrize("width", [1, 2, 3])
    def test_wide_characters_are_kept_in_order(self, width) -> None:
        path = "/音楽/a 曲"
        chunks = misc_mod._fold(path, width)
        assert "".join(chunks) == path
        assert all(cell_len(chunk) <= max(width, 2) for chunk in chunks)


# ---------------------------------------------------------------------------
# mc daemon
# ---------------------------------------------------------------------------


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch):
    """Mocked daemon state; set .pid to a PID for a running daemon."""
    state = SimpleNamespace(pid=None, lifecycle=MagicMock())
    lifecycle = state.lifecycle
    lifecycle.get_daemon_pid.side_effect = lambda: state.pid
    lifecycle.is_daemon_running.side_effect = lambda: state.pid is not None
    with (
        patch("music_cli.cli.daemon_cmds.get_daemon_pid", lifecycle.get_daemon_pid),
        patch("music_cli.cli.daemon_cmds.is_daemon_running", lifecycle.is_daemon_running),
        patch("music_cli.cli.daemon_cmds._terminate_daemon", lifecycle.terminate),
        patch("music_cli.cli.daemon_cmds.time.sleep", lifecycle.sleep),
        patch("music_cli.cli.runtime.start_daemon_background", lifecycle.start),
    ):
        yield state


def run_daemon(runner: CliRunner, action: str, json_mode: bool = False):
    args = ["--format", "json"] if json_mode else []
    result = runner.invoke(main, [*args, "daemon", action])
    assert result.exit_code == 0, result.output
    return result


def lifecycle_calls(state) -> list:
    """Calls that start, stop or wait on the daemon, in order."""
    return [c for c in state.lifecycle.mock_calls if c[0] in ("terminate", "sleep", "start")]


class TestDaemonText:
    @pytest.mark.parametrize(
        ("action", "pid", "line"),
        [
            ("status", 4242, "Daemon is running (PID: 4242)"),
            ("status", None, "Daemon is not running"),
            ("start", 4242, "Daemon is already running (PID: 4242)"),
            ("start", None, "Daemon started"),
            ("stop", 4242, "Daemon stopped (PID: 4242)"),
            ("stop", None, "Daemon is not running"),
            ("restart", 4242, "Daemon restarted (previous PID: 4242)"),
            ("restart", None, "Daemon restarted"),
        ],
    )
    def test_one_concise_line(self, runner, daemon, action, pid, line) -> None:
        daemon.pid = pid
        assert run_daemon(runner, action).stdout == line + "\n"


class TestDaemonJson:
    def test_status_running(self, runner, daemon) -> None:
        daemon.pid = 4242
        data = json.loads(run_daemon(runner, "status", json_mode=True).stdout)
        assert data == {"action": "status", "result": "running", "pid": 4242}

    def test_status_stopped(self, runner, daemon) -> None:
        data = json.loads(run_daemon(runner, "status", json_mode=True).stdout)
        assert data == {"action": "status", "result": "not_running", "pid": None}

    def test_start_when_stopped_never_reads_the_new_pid(self, runner, daemon) -> None:
        data = json.loads(run_daemon(runner, "start", json_mode=True).stdout)
        assert data["action"] == "start" and data["result"] == "started"
        assert data["pid"] is None
        assert data["log"].endswith("daemon.log")
        assert lifecycle_calls(daemon) == [call.start()]
        daemon.lifecycle.get_daemon_pid.assert_not_called()

    def test_start_when_running(self, runner, daemon) -> None:
        daemon.pid = 4242
        data = json.loads(run_daemon(runner, "start", json_mode=True).stdout)
        assert data == {"action": "start", "result": "already_running", "pid": 4242}
        assert lifecycle_calls(daemon) == []

    def test_stop_when_running(self, runner, daemon) -> None:
        daemon.pid = 4242
        data = json.loads(run_daemon(runner, "stop", json_mode=True).stdout)
        assert data == {"action": "stop", "result": "stopped", "pid": 4242}
        assert lifecycle_calls(daemon) == [call.terminate(4242)]

    def test_stop_when_stopped(self, runner, daemon) -> None:
        data = json.loads(run_daemon(runner, "stop", json_mode=True).stdout)
        assert data == {"action": "stop", "result": "not_running", "pid": None}
        assert lifecycle_calls(daemon) == []

    def test_restart_when_running(self, runner, daemon) -> None:
        daemon.pid = 4242
        data = json.loads(run_daemon(runner, "restart", json_mode=True).stdout)
        assert data["result"] == "restarted"
        assert data["pid"] is None and data["previous_pid"] == 4242
        assert lifecycle_calls(daemon) == [call.terminate(4242), call.sleep(0.5), call.start()]
        assert daemon.lifecycle.get_daemon_pid.call_count == 1  # only before the stop

    def test_restart_when_stopped(self, runner, daemon) -> None:
        data = json.loads(run_daemon(runner, "restart", json_mode=True).stdout)
        assert data["result"] == "restarted" and data["previous_pid"] is None
        assert lifecycle_calls(daemon) == [call.start()]

    @pytest.mark.parametrize("action", ["start", "stop", "restart", "status"])
    def test_json_and_text_drive_the_same_lifecycle(self, runner, daemon, action) -> None:
        daemon.pid = 4242
        run_daemon(runner, action)
        text_calls = lifecycle_calls(daemon)
        daemon.lifecycle.reset_mock()
        run_daemon(runner, action, json_mode=True)
        assert lifecycle_calls(daemon) == text_calls
