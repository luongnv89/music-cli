"""Global --format text|json and stream handling (issue #189).

JSON is parsed back with json.loads; stdout and stderr are always checked
separately (CliRunner keeps result.stdout and result.stderr apart).
"""

from __future__ import annotations

import io
import json
import re

import click
import pytest
from click.testing import CliRunner

from music_cli.cli import app as app_mod
from music_cli.cli import main
from music_cli.cli import playback as playback_mod
from music_cli.cli.common import AliasedGroup, get_output_format, supports_json
from music_cli.cli.output import echo_err, emit_json, emit_list, emit_object, plain_field, to_json
from music_cli.cli.render import Column

ESC = "\x1b"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
HOSTILE = "Evil\x1b[31mRed\x07"
TITLE = chr(0x6771) + chr(0x4EAC) + " Lo-Fi"
RECORDS = [
    {"index": 1, "name": "Lo-Fi Beats", "url": "https://example.com/lofi", "live": True},
    {"index": 2, "name": "Tab\there\nnewline", "url": None, "live": False},
    {"index": 3, "name": HOSTILE, "url": "C:\\music", "live": True},
]
STATUS = {"state": "playing", "title": TITLE, "volume": 70, "tags": ["chill", "focus"]}
COLUMNS = {"index": Column("#", justify="right"), "name": Column("Name")}


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """No update notice, and no colour variables leaking in from the host."""
    monkeypatch.setattr(app_mod, "_update_checked", True)
    for name in ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "TERM", "COLORTERM"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def demo():
    """JSON-capable test commands on the real root group, removed afterwards."""

    @supports_json
    @main.command("zz-list")
    def zz_list():
        echo_err("listing stations")
        emit_list(RECORDS, COLUMNS)

    @supports_json
    @main.command("zz-status")
    def zz_status():
        emit_object(STATUS, title="Now playing")

    @supports_json
    @main.command("zz-empty")
    def zz_empty():
        emit_list([])

    @main.command("zz-text")
    def zz_text():
        click.echo("plain text only")

    yield
    for name in ("zz-list", "zz-status", "zz-empty", "zz-text"):
        main.commands.pop(name, None)


# ---------------------------------------------------------------------------
# AC1 — global --format text|json, text by default
# ---------------------------------------------------------------------------


class TestFormatOption:
    def test_json_list_is_an_array(self, runner, demo) -> None:
        result = runner.invoke(main, ["--format", "json", "zz-list"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout) == RECORDS
        assert result.stdout.count("\n") == 1
        assert result.stderr == "listing stations\n"

    def test_json_status_is_an_object(self, runner, demo) -> None:
        result = runner.invoke(main, ["--format", "json", "zz-status"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout) == STATUS

    def test_json_empty_list(self, runner, demo) -> None:
        result = runner.invoke(main, ["--format", "json", "zz-empty"])
        assert json.loads(result.stdout) == []

    def test_format_is_case_insensitive(self, runner, demo) -> None:
        result = runner.invoke(main, ["--format", "JSON", "zz-status"])
        assert json.loads(result.stdout) == STATUS

    def test_text_is_the_default(self, runner, demo) -> None:
        default = runner.invoke(main, ["zz-list"])
        explicit = runner.invoke(main, ["--format", "text", "zz-list"])
        assert default.exit_code == explicit.exit_code == 0
        assert default.stdout == explicit.stdout
        with pytest.raises(json.JSONDecodeError):
            json.loads(default.stdout)

    @pytest.mark.parametrize("value", ["xml", "yaml", ""])
    def test_invalid_format_is_a_usage_error(self, runner, value) -> None:
        result = runner.invoke(main, ["--format", value, "mood"])
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "Invalid value for '--format'" in result.stderr

    def test_format_is_listed_in_root_help(self, runner) -> None:
        result = runner.invoke(main, ["--help"])
        assert "--format [text|json]" in result.stdout

    def test_get_output_format_outside_click_is_text(self) -> None:
        assert get_output_format() == "text"

    @pytest.mark.parametrize(
        "args",
        [["mood"], ["radio", "list"], ["radios", "list"], ["moods"], ["config"]],
        ids=" ".join,
    )
    def test_existing_text_output_unchanged(self, runner, args) -> None:
        default = runner.invoke(main, args)
        explicit = runner.invoke(main, ["--format", "text", *args])
        assert explicit.exit_code == default.exit_code
        assert explicit.stdout == default.stdout


# ---------------------------------------------------------------------------
# AC2 — clean JSON, full tab-separated records on pipes
# ---------------------------------------------------------------------------


class TestPlainRecords:
    def test_one_full_record_per_line(self, runner, demo) -> None:
        result = runner.invoke(main, ["zz-list"])
        lines = result.stdout.splitlines()
        assert len(lines) == len(RECORDS)
        assert all(line.count("\t") == 3 for line in lines)
        assert lines[0] == "1\tLo-Fi Beats\thttps://example.com/lofi\ttrue"
        assert lines[1] == "2\tTab\\there\\nnewline\t\tfalse"
        assert lines[2] == "3\tEvil\\x1b[31mRed\\x07\tC:\\\\music\ttrue"

    def test_object_is_key_value_records(self, runner, demo) -> None:
        result = runner.invoke(main, ["zz-status"])
        assert result.stdout.splitlines() == [
            "state\tplaying",
            "title\t" + TITLE,
            "volume\t70",
            'tags\t["chill", "focus"]',
        ]

    def test_records_ignore_terminal_width(self, runner, demo) -> None:
        narrow = runner.invoke(main, ["zz-list"], env={"COLUMNS": "24"})
        wide = runner.invoke(main, ["zz-list"], env={"COLUMNS": "200"})
        assert narrow.stdout == wide.stdout
        assert "https://example.com/lofi" in narrow.stdout

    def test_empty_list_writes_nothing_on_a_pipe(self, runner, demo) -> None:
        assert runner.invoke(main, ["zz-empty"]).stdout == ""

    @pytest.mark.parametrize(
        "value, expected",
        [(None, ""), (True, "true"), (False, "false"), (3.5, "3.5"), ("a\\b", "a\\\\b")],
    )
    def test_plain_field(self, value, expected) -> None:
        assert plain_field(value) == expected

    def test_heterogeneous_records_share_one_key_order(self, runner) -> None:
        @supports_json
        @main.command("zz-mixed")
        def zz_mixed():
            emit_list([{"a": 1}, {"b": 2, "a": 3}])

        try:
            result = runner.invoke(main, ["zz-mixed"])
        finally:
            main.commands.pop("zz-mixed", None)
        assert result.stdout.splitlines() == ["1\t", "3\t2"]

    def test_unencodable_characters_are_escaped_on_a_cp1252_pipe(self, demo) -> None:
        """#218: a Windows pipe is cp1252; a CJK title must not raise UnicodeEncodeError."""
        result = CliRunner(charset="cp1252").invoke(main, ["zz-status"])
        assert result.exit_code == 0, result.exception
        assert "title\t\\u6771\\u4eac Lo-Fi" in result.stdout.splitlines()

    def test_escapes_stay_distinct_from_literal_backslashes(self) -> None:
        @supports_json
        @main.command("zz-cjk")
        def zz_cjk():
            emit_list([{"title": TITLE, "raw": "\\u6771", "latin": "Café"}])

        try:
            result = CliRunner(charset="cp1252").invoke(main, ["zz-cjk"])
        finally:
            main.commands.pop("zz-cjk", None)
        assert result.exit_code == 0, result.exception
        assert result.stdout == "\\u6771\\u4eac Lo-Fi\t\\\\u6771\tCafé\n"

    def test_utf8_pipe_keeps_characters(self, runner, demo) -> None:
        assert "title\t" + TITLE in runner.invoke(main, ["zz-status"]).stdout.splitlines()


class TestEscapeSuppression:
    COLOUR_ENVS = [
        {"FORCE_COLOR": "3", "COLORTERM": "truecolor"},
        {"FORCE_COLOR": "2"},
        {"FORCE_COLOR": "1"},
        {"FORCE_COLOR": "0"},
        {"COLORTERM": "truecolor"},
        {"TERM": "xterm-256color"},
        {"TERM": "xterm"},
        {"NO_COLOR": "1"},
        {"TERM": "dumb"},
    ]

    @pytest.mark.parametrize("env", COLOUR_ENVS, ids=lambda e: ",".join(e))
    @pytest.mark.parametrize("fmt", ["json", "text"])
    def test_no_escapes_under_any_colour_setting(self, runner, demo, env, fmt) -> None:
        baseline = runner.invoke(main, ["--format", fmt, "zz-list"])
        result = runner.invoke(main, ["--format", fmt, "zz-list"], env=env)
        assert result.exit_code == 0
        assert ESC not in result.stdout
        assert result.stdout == baseline.stdout

    def test_no_color_flag_leaves_json_alone(self, runner, demo) -> None:
        plain = runner.invoke(main, ["--format", "json", "zz-list"])
        mono = runner.invoke(main, ["--no-color", "--format", "json", "zz-list"])
        assert mono.stdout == plain.stdout

    @pytest.mark.parametrize("env", COLOUR_ENVS, ids=lambda e: ",".join(e))
    def test_no_color_flag_leaves_text_records_alone(self, runner, demo, env) -> None:
        plain = runner.invoke(main, ["zz-list"])
        mono = runner.invoke(main, ["--no-color", "zz-list"], env=env)
        assert mono.exit_code == 0
        assert ESC not in mono.stdout
        assert mono.stdout == plain.stdout

    def test_control_characters_are_json_escaped(self, runner, demo) -> None:
        result = runner.invoke(main, ["--format", "json", "zz-list"])
        assert json.dumps(HOSTILE) in result.stdout
        assert json.loads(result.stdout)[2]["name"] == HOSTILE

    def test_non_finite_numbers_are_refused(self) -> None:
        with pytest.raises(ValueError):
            to_json({"volume": float("nan")})

    @pytest.mark.parametrize("char", [chr(0x9B), chr(0x7F), chr(0x202E), chr(0x2028)])
    def test_c1_and_format_controls_never_raw(self, char) -> None:
        value = f"A{char}31mB"
        text = to_json({"t": value})
        assert text.isascii()
        assert json.loads(text) == {"t": value}

    def test_unicode_round_trips(self) -> None:
        assert json.loads(to_json(STATUS)) == STATUS


class TestTerminalRendering:
    class Tty(io.StringIO):
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

    def _render(self, monkeypatch, emit) -> str:
        monkeypatch.setenv("COLUMNS", "80")
        monkeypatch.setenv("NO_COLOR", "1")
        stream = self.Tty()
        monkeypatch.setattr("sys.stdout", stream)
        emit()
        return stream.getvalue()

    def test_list_renders_a_table(self, monkeypatch) -> None:
        out = self._render(monkeypatch, lambda: emit_list(RECORDS[:1], COLUMNS))
        assert "\t" not in out
        assert "Lo-Fi Beats" in out and "Url" in out and "yes" in out

    def test_empty_list_shows_the_empty_state(self, monkeypatch) -> None:
        out = self._render(monkeypatch, lambda: emit_list([], empty="No stations yet."))
        assert "No stations yet." in out

    def test_object_renders_a_panel(self, monkeypatch) -> None:
        out = self._render(monkeypatch, lambda: emit_object(STATUS, title="Now playing"))
        assert "Now playing" in out and "playing" in out and "chill, focus" in out

    def test_object_without_title(self, monkeypatch) -> None:
        out = self._render(monkeypatch, lambda: emit_object({"volume": 70}))
        assert "Volume" in out and "70" in out

    def test_emit_json_ignores_the_terminal(self, monkeypatch) -> None:
        out = self._render(monkeypatch, lambda: emit_json({"ok": True}))
        assert out == '{"ok": true}\n'


# ---------------------------------------------------------------------------
# AC3 — diagnostics and prompts on stderr, unsupported JSON rejected
# ---------------------------------------------------------------------------

UNSUPPORTED = [
    ["mood"],
    ["moods"],
    ["radio"],
    ["radio", "list"],
    ["radios", "list"],
    ["radio", "add"],
    ["ai", "model"],
    ["ai", "models", "list"],
    ["cloud", "key", "get", "openai"],
    ["cloud", "key", "set", "openai"],
    ["cloud", "key", "delete", "openai"],
    ["update-radios"],
]


class TestUnsupportedJson:
    @pytest.mark.parametrize("args", UNSUPPORTED, ids=lambda a: " ".join(a) or "bare")
    def test_rejected_before_any_output(self, runner, args) -> None:
        result = runner.invoke(main, ["--format", "json", *args], input="secret\n")
        assert result.exit_code == 2, result.output
        assert result.stdout == ""
        assert "does not support --format json; use --format text." in result.stderr
        assert "API key" not in result.stderr  # no prompt was shown
        assert "Aborted" not in result.stderr

    def test_rejected_play_never_starts_playback(self, runner, monkeypatch) -> None:
        def boom(*args, **kwargs):
            raise AssertionError("playback started")

        monkeypatch.setattr(playback_mod, "_run_play", boom)
        result = runner.invoke(main, ["--format", "json", "play", "song.mp3"])
        assert result.exit_code == 2
        assert result.stdout == ""

    def test_text_only_command_rejected_but_works_as_text(self, runner, demo) -> None:
        assert runner.invoke(main, ["--format", "json", "zz-text"]).exit_code == 2
        assert runner.invoke(main, ["zz-text"]).stdout == "plain text only\n"

    @pytest.mark.parametrize(
        "args",
        [["--help"], ["radio", "--help"], ["cloud", "key", "set", "-h"], ["--version"]],
        ids=" ".join,
    )
    def test_help_and_version_stay_available(self, runner, args) -> None:
        result = runner.invoke(main, ["--format", "json", *args])
        assert result.exit_code == 0
        assert result.stdout

    def test_group_mark_covers_its_default_action(self, runner) -> None:
        @supports_json
        @main.group("zz-group", invoke_without_command=True)
        @click.pass_context
        def zz_group(ctx):
            if ctx.invoked_subcommand is None:
                emit_list([{"n": 1}])

        @zz_group.command("text")
        def zz_group_text():
            click.echo("text")

        try:
            bare = runner.invoke(main, ["--format", "json", "zz-group"])
            sub = runner.invoke(main, ["--format", "json", "zz-group", "text"])
        finally:
            main.commands.pop("zz-group", None)
        assert json.loads(bare.stdout) == [{"n": 1}]
        assert sub.exit_code == 2 and sub.stdout == ""

    def test_subgroups_are_guarded_aliased_groups(self) -> None:
        from music_cli.cli.cloud import key_group

        assert isinstance(key_group, AliasedGroup)


class TestPromptsOnStderr:
    def test_radio_add_prompts_on_stderr(self, runner) -> None:
        result = runner.invoke(main, ["radio", "add"], input="My Station\nftp://x\nn\n")
        assert result.exit_code == 0, result.output
        for prompt in ("Station name", "Stream URL", "Add anyway?"):
            assert prompt in result.stderr
            assert prompt not in result.stdout
        assert "Cancelled." in result.stderr
        assert "Cancelled." not in result.stdout

    def test_ai_replay_missing_file_diagnostics_on_stderr(self, runner, monkeypatch) -> None:
        from unittest.mock import MagicMock

        from music_cli.cli import runtime

        client = MagicMock()
        client.ai_list.return_value = [{"index": 1, "prompt": "calm piano"}]
        client.ai_replay.return_value = {"status": "file_missing", "prompt": "calm piano"}
        monkeypatch.setattr(runtime, "ensure_daemon", lambda: client)
        result = runner.invoke(main, ["ai", "replay", "1"], input="n\n")
        assert result.exit_code == 0, result.output
        for message in ("Audio file not found for track #1", "Regenerate", "Cancelled."):
            assert message in result.stderr
            assert message not in result.stdout
        client.ai_replay.assert_called_once_with(1)

    @pytest.mark.parametrize(
        "answer, args, exit_code, deleted",
        [("y\n", [], 0, True), ("n\n", [], 0, False), ("", ["--yes"], 0, True)],
        ids=["yes", "no", "flag"],
    )
    def test_key_delete_confirms_on_stderr(
        self, runner, monkeypatch, answer, args, exit_code, deleted
    ) -> None:
        from music_cli.cli import cloud as cloud_mod

        calls = []
        monkeypatch.setattr(cloud_mod, "_load_keyring", lambda: None)
        monkeypatch.setattr(
            cloud_mod._secrets, "delete_api_key", lambda p, keyring_module: calls.append(p)
        )
        result = runner.invoke(main, ["cloud", "key", "delete", "gmi", *args], input=answer)
        assert result.exit_code == exit_code, result.output
        assert "Delete the stored API key?" not in result.stdout
        assert ("Delete the stored API key?" in result.stderr) is not bool(args)
        assert ("Cancelled." in result.stderr) is not deleted
        assert calls == (["gmi"] if deleted else [])

    def test_api_key_prompt_on_stderr(self, runner, monkeypatch) -> None:
        from music_cli.cli import cloud as cloud_mod

        stored = {}
        monkeypatch.setattr(cloud_mod, "_load_keyring", lambda: None)
        monkeypatch.setattr(
            cloud_mod._secrets, "store_api_key", lambda p, k, keyring_module: stored.update({p: k})
        )
        result = runner.invoke(main, ["cloud", "key", "set", "gmi"], input="sk-test\n")
        assert result.exit_code == 0, result.output
        assert "API key" in result.stderr
        assert "GMI API key" not in result.stdout
        assert stored == {"gmi": "sk-test"}

    @pytest.mark.parametrize(
        ("args", "answers", "exit_code", "stdout"),
        [
            (["cloud", "key", "delete", "gmi"], "n\n", 0, ""),
            (["cloud", "key", "set", "gmi"], "sk-test\n", 0, "API key for 'gmi' stored"),
            (["radio", "add"], "  \n", 2, ""),
            (["radio", "add"], "My Station\nftp://x\nn\n", 0, ""),
        ],
        ids=["confirm", "hidden", "empty-prompt", "add-anyway"],
    )
    def test_windows_prompt_path_keeps_stdout_clean(
        self, runner, monkeypatch, args, answers, exit_code, stdout
    ) -> None:
        """On Windows click feeds the prompt's last character to input() without
        redirecting stdout; that character and the typed answer stay on stderr."""
        from music_cli.cli import cloud as cloud_mod

        monkeypatch.setattr(click.termui, "WIN", True)
        monkeypatch.setattr(cloud_mod, "_load_keyring", lambda: None)
        monkeypatch.setattr(cloud_mod._secrets, "store_api_key", lambda *a, **k: None)
        result = runner.invoke(main, args, input=answers)
        assert result.exit_code == exit_code, result.output
        if stdout:
            assert result.stdout.startswith(stdout)
            assert "sk-test" not in result.output
        else:
            assert result.stdout == ""


# ---------------------------------------------------------------------------
# #200 - one error contract: stderr only, exit 1 for failures, 2 for bad input
# ---------------------------------------------------------------------------

CROSS = chr(0x2717)
PLAY = chr(0x25B6)


class _Daemon:
    """A daemon client whose every call returns *outcome*, or raises it."""

    def __init__(self, outcome) -> None:
        self.outcome = outcome

    def __getattr__(self, name: str):
        def call(*_args, **_kwargs):
            if isinstance(self.outcome, BaseException):
                raise self.outcome
            return self.outcome

        return call


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch):
    """Route every command to a _Daemon with the given outcome."""
    from unittest.mock import MagicMock

    from music_cli.cli import radio as radio_mod
    from music_cli.cli import runtime

    config = MagicMock()
    config.get_radio_by_index.return_value = ("Lo-Fi", "https://example.com/lofi")
    monkeypatch.setattr(radio_mod, "get_config", lambda: config)
    monkeypatch.setattr(playback_mod, "check_ffplay_available", lambda: True)

    def install(outcome) -> None:
        monkeypatch.setattr(runtime, "ensure_daemon", lambda: _Daemon(outcome))

    return install


@pytest.fixture
def daemon_socket(monkeypatch: pytest.MonkeyPatch):
    """A real DaemonClient over a fake socket; tests script its sendall and recv."""
    from unittest.mock import MagicMock

    from music_cli import client as client_mod
    from music_cli.cli import runtime

    sock = MagicMock()
    sock.recv.return_value = b""
    ipc = MagicMock()
    ipc.connect.return_value = sock
    monkeypatch.setattr(client_mod, "get_ipc_client", lambda: ipc)
    monkeypatch.setattr(runtime, "ensure_daemon", client_mod.DaemonClient)
    return sock


# Commands that check the daemon's reply for an error payload.
REPLY_CHECKED = [
    ["stop"],
    ["status"],
    ["play"],
    ["radio", "play", "1"],
    ["yt", "list"],
    ["yt", "play", "1"],
    ["history", "play", "1"],
    ["mood", "focus"],
    ["ai", "play"],
    ["ai", "replay", "1"],
]


def tty_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every stream, stderr included, look like an 80-column terminal."""
    monkeypatch.setattr("music_cli.cli.style._is_tty", lambda stream: True)
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setenv("TERM", "xterm-256color")


class TestErrorStreams:
    @pytest.mark.parametrize("args", REPLY_CHECKED, ids=" ".join)
    def test_daemon_error_reply(self, runner, daemon, args) -> None:
        daemon({"error": "player crashed"})
        result = runner.invoke(main, args)
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == "Error: player crashed\n"

    @pytest.mark.parametrize(
        "args", [*REPLY_CHECKED, ["ai", "list"], ["history", "list"]], ids=" ".join
    )
    def test_daemon_unreachable(self, runner, daemon, args) -> None:
        daemon(ConnectionError("daemon not running"))
        result = runner.invoke(main, args)
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == "Error: daemon not running\n"

    def test_pipe_error_is_one_unwrapped_line_without_glyph(self, runner, daemon) -> None:
        message = "a very long failure message that a narrow terminal would wrap " * 3
        daemon({"error": message + HOSTILE + TITLE})
        result = runner.invoke(main, ["status"], env={"COLUMNS": "20"})
        assert result.exit_code == 1
        assert result.stderr == f"Error: {message}Evil\\x1b[31mRed\\x07{TITLE}\n"
        assert ESC not in result.stderr

    def test_pipe_hint_lines_stay_as_written(self, runner, monkeypatch) -> None:
        monkeypatch.setattr(playback_mod, "check_ffplay_available", lambda: False)
        monkeypatch.setattr(playback_mod, "is_windows", lambda: False)
        result = runner.invoke(main, ["play"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == (
            "Error: ffplay not found. Please install FFmpeg.\n"
            "  macOS: brew install ffmpeg\n"
            "  Linux: apt install ffmpeg\n"
        )

    def test_terminal_error_has_glyph_and_indented_hint(self, runner, monkeypatch) -> None:
        tty_stderr(monkeypatch)
        monkeypatch.setattr(playback_mod, "check_ffplay_available", lambda: False)
        monkeypatch.setattr(playback_mod, "is_windows", lambda: False)
        result = runner.invoke(main, ["play"])
        assert result.exit_code == 1
        assert result.stdout == ""
        err = [line.rstrip() for line in ANSI.sub("", result.stderr).splitlines()]
        assert err == [
            f"{CROSS} ffplay not found. Please install FFmpeg.",
            "    macOS: brew install ffmpeg",
            "    Linux: apt install ffmpeg",
        ]

    KEYRING_ERROR = (
        "The 'keyring' package is not installed.\n"
        "Install it with: pip install 'coder-music-cli[gmi]'"
    )

    @pytest.fixture
    def no_keyring(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from music_cli.cli import cloud as cloud_mod

        def missing():
            raise cloud_mod._secrets.KeyringUnavailableError(self.KEYRING_ERROR)

        monkeypatch.setattr(cloud_mod._secrets, "load_keyring", missing)

    def test_missing_keyring_on_a_pipe(self, runner, no_keyring) -> None:
        result = runner.invoke(main, ["cloud", "key", "get", "gmi"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == f"Error: {self.KEYRING_ERROR}\n"

    def test_missing_keyring_on_a_terminal_has_glyph_and_hint(
        self, runner, monkeypatch, no_keyring
    ) -> None:
        tty_stderr(monkeypatch)
        result = runner.invoke(main, ["cloud", "key", "get", "gmi"])
        assert result.exit_code == 1
        assert result.stdout == ""
        err = [line.rstrip() for line in ANSI.sub("", result.stderr).splitlines()]
        assert err == [
            f"{CROSS} The 'keyring' package is not installed.",
            "  Install it with: pip install 'coder-music-cli[gmi]'",
        ]

    @pytest.mark.parametrize(
        "args",
        [
            ["history"],
            ["history", "list"],
            ["ai"],
            ["ai", "list"],
            ["ai", "remove", "1"],
            ["yt", "remove", "1"],
            ["yt", "clear"],
        ],
        ids=" ".join,
    )
    def test_list_error_payload_is_not_an_empty_list(self, runner, daemon_socket, args) -> None:
        daemon_socket.recv.side_effect = iter([b'{"error": "history file unreadable"}', b""])
        result = runner.invoke(main, args, input="y\n")
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == "Error: history file unreadable\n"

    @pytest.mark.parametrize("step", ["sendall", "recv"])
    @pytest.mark.parametrize(
        ("failure", "message"),
        [
            (TimeoutError("timed out"), "Daemon not responding (timeout after 10s)"),
            (OSError("Bad file descriptor"), "Connection failed: Bad file descriptor"),
            (ConnectionResetError("reset by peer"), "reset by peer"),
        ],
        ids=["timeout", "os-error", "reset"],
    )
    def test_transport_failure_is_an_error_not_a_traceback(
        self, runner, daemon_socket, failure, message, step
    ) -> None:
        getattr(daemon_socket, step).side_effect = failure
        result = runner.invoke(main, ["status"])
        assert isinstance(result.exception, SystemExit)
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr == f"Error: {message}\n"
        daemon_socket.close.assert_called_once()


INDEXED = [
    (["history", "play"], "play", "Invalid number", "List entries with: mc history list"),
    (["yt", "play"], "youtube_play", "Invalid number", "List entries with: mc yt list"),
    (["ai", "replay"], "ai_replay", "Invalid track number", "List the tracks with: mc ai list"),
]
INDEXED_IDS = ["history play", "yt play", "ai replay"]


@pytest.fixture
def listed(monkeypatch: pytest.MonkeyPatch):
    """A daemon client holding two history, YouTube and AI entries."""
    from unittest.mock import MagicMock

    from music_cli.cli import runtime

    entries = [
        {"index": 1, "title": "One", "prompt": "one"},
        {"index": 2, "title": "Two", "prompt": "two"},
    ]
    client = MagicMock()
    client.list_history.side_effect = lambda limit=20: entries[:limit]
    client.youtube_cached.return_value = {"tracks": entries}
    client.ai_list.return_value = entries
    reply = {"status": "playing", "track": {"title": "Two", "source_type": "radio"}}
    client.play.return_value = reply
    client.youtube_play.return_value = reply
    client.ai_replay.return_value = reply
    monkeypatch.setattr(runtime, "ensure_daemon", lambda: client)
    return client


class TestInvalidInput:
    @pytest.mark.parametrize(("command", "method", "error", "hint"), INDEXED, ids=INDEXED_IDS)
    def test_last_number_reaches_the_daemon(
        self, runner, listed, command, method, error, hint
    ) -> None:
        result = runner.invoke(main, [*command, "2"])
        assert result.exit_code == 0, result.output
        assert getattr(listed, method).call_count == 1

    @pytest.mark.parametrize("number", ["3", "17"])
    @pytest.mark.parametrize(("command", "method", "error", "hint"), INDEXED, ids=INDEXED_IDS)
    def test_out_of_range_number_exits_2(
        self, runner, listed, command, method, error, hint, number
    ) -> None:
        result = runner.invoke(main, [*command, number])
        assert result.exit_code == 2
        assert result.stdout == ""
        assert f" {' '.join(command)} [OPTIONS] " in result.stderr
        assert f"Error: {error}. Choose between 1 and 2.\n{hint}\n" in result.stderr
        getattr(listed, method).assert_not_called()

    @pytest.mark.parametrize(("command", "method", "error", "hint"), INDEXED, ids=INDEXED_IDS)
    def test_number_zero_exits_2(self, runner, listed, command, method, error, hint) -> None:
        result = runner.invoke(main, [*command, "0"])
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "Error: " in result.stderr
        getattr(listed, method).assert_not_called()

    @pytest.mark.parametrize(
        ("command", "method", "empty"),
        [
            (["history", "play"], "play", "No playback history yet."),
            (["yt", "play"], "youtube_play", "No YouTube history yet."),
            (["ai", "replay"], "ai_replay", "No AI tracks to replay."),
        ],
        ids=INDEXED_IDS,
    )
    def test_empty_list_is_a_failure(self, runner, listed, command, method, empty) -> None:
        listed.list_history.side_effect = lambda limit=20: []
        listed.youtube_cached.return_value = {"tracks": []}
        listed.ai_list.return_value = []
        result = runner.invoke(main, [*command, "1"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert result.stderr.startswith(f"Error: {empty}\n")
        getattr(listed, method).assert_not_called()

    def test_history_beyond_the_listing_default_still_plays(self, runner, listed) -> None:
        entries = [{"index": i, "title": f"Song {i}"} for i in range(1, 31)]
        listed.list_history.side_effect = lambda limit=20: entries[:limit]
        result = runner.invoke(main, ["history", "play", "25"])
        assert result.exit_code == 0, result.output
        listed.list_history.assert_called_once_with(limit=25)
        assert listed.play.call_count == 1

    def test_key_delete_rejects_unknown_provider_before_asking(self, runner, monkeypatch) -> None:
        from music_cli.cli import cloud as cloud_mod

        monkeypatch.setattr(cloud_mod, "_load_keyring", lambda: None)
        result = runner.invoke(main, ["cloud", "key", "delete", "anthropic"], input="y\n")
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "unsupported provider 'anthropic'" in result.stderr
        assert "Delete the stored API key?" not in result.stderr

    @pytest.mark.parametrize(
        "args", [["radio", "play", "9999"], ["radio", "remove", "9999"]], ids=["play", "remove"]
    )
    def test_out_of_range_station_exits_2(self, runner, args) -> None:
        result = runner.invoke(main, args)
        assert result.exit_code == 2
        assert result.stdout == ""
        assert f" radio {args[1]} [OPTIONS] NUMBER\nTry '" in result.stderr
        error = result.stderr.split("Error: ", 1)[1]
        assert error.startswith("Invalid station number. Choose between 1 and ")
        assert error.endswith("\nSee the numbers with 'mc radio list'.\n")

    def test_last_station_number_is_still_valid(self, runner, monkeypatch) -> None:
        from music_cli.cli import runtime
        from music_cli.config import get_config

        monkeypatch.setattr(runtime, "ensure_daemon", lambda: _Daemon({"track": {}}))
        last = str(len(get_config().get_radios()))
        result = runner.invoke(main, ["radio", "play", last])
        assert result.exit_code == 0, result.output

    @pytest.mark.parametrize(
        ("answers", "message"),
        [("  \n", "Station name cannot be empty."), ("Lo-Fi\n  \n", "Stream URL cannot be empty.")],
        ids=["name", "url"],
    )
    def test_empty_radio_fields_exit_2(self, runner, answers, message) -> None:
        result = runner.invoke(main, ["radio", "add"], input=answers)
        assert result.exit_code == 2
        assert result.stdout == ""
        assert " radio add [OPTIONS]\nTry '" in result.stderr
        assert f"Error: {message}\nRun 'mc radio add' again" in result.stderr

    def test_radio_add_header_is_on_stderr(self, runner) -> None:
        result = runner.invoke(main, ["radio", "add"], input="Lo-Fi\nhttps://example.com/x\n")
        assert result.exit_code == 0, result.output
        assert "Add a new radio station" in result.stderr
        assert "Add a new radio station" not in result.stdout
        assert "Added: Lo-Fi" in result.stdout


class TestDaemonStart:
    @pytest.fixture
    def starting(self, monkeypatch: pytest.MonkeyPatch):
        from music_cli.cli import runtime

        states = iter([False, True])
        monkeypatch.setattr(runtime, "is_daemon_running", lambda: next(states))
        monkeypatch.setattr(runtime.time, "sleep", lambda _s: None)
        monkeypatch.setattr(runtime, "DaemonClient", lambda: "client")
        return runtime

    def test_no_starting_notice_off_a_terminal(self, starting, capsys) -> None:
        assert starting.ensure_daemon() == "client"
        assert capsys.readouterr().err == ""

    def test_starting_notice_on_a_terminal(self, starting, monkeypatch, capsys) -> None:
        tty_stderr(monkeypatch)
        assert starting.ensure_daemon() == "client"
        captured = capsys.readouterr()
        assert captured.err == "Starting daemon...\n"
        assert captured.out == ""

    def test_failed_start_names_the_log_and_the_next_step(self, monkeypatch, capsys) -> None:
        from music_cli.cli import runtime

        monkeypatch.setattr(runtime, "is_daemon_running", lambda: False)
        monkeypatch.setattr(runtime.time, "sleep", lambda _s: None)
        with pytest.raises(SystemExit) as exit_info:
            runtime.ensure_daemon()
        assert exit_info.value.code == 1
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == (
            "Error: Failed to start daemon\n"
            f"Daemon startup log: {runtime._daemon_log_path()}\n"
            "Fix the cause it reports, then retry or run: mc daemon start\n"
        )


class TestComposingProgress:
    """mc play -m ai keeps its progress line on stderr and always closes it."""

    @pytest.fixture
    def composing(self, progress_recorder):
        from music_cli.cli import progress

        return progress_recorder(progress, "DelayedProgress")

    def test_shown_around_the_generation_only(self, runner, daemon, composing) -> None:
        daemon({"track": {"title": "Dawn", "source_type": "ai"}})
        result = runner.invoke(main, ["play", "-m", "ai"])
        assert result.exit_code == 0, result.output
        assert composing.labels == ["Composing AI music"]
        assert composing.endings == [None]
        assert result.stdout == f"{PLAY} Playing: Dawn [ai]\n"

    @pytest.mark.parametrize("error", [ConnectionError, KeyboardInterrupt])
    def test_closed_when_generation_fails(self, runner, daemon, composing, error) -> None:
        daemon(error("daemon not running"))
        result = runner.invoke(main, ["play", "-m", "ai"])
        assert result.exit_code == 1
        assert composing.endings == [error]
        assert result.stdout == ""

    def test_not_used_for_other_modes(self, runner, daemon, composing) -> None:
        daemon({"track": {"title": "Lo-Fi", "source_type": "radio"}})
        result = runner.invoke(main, ["play", "-m", "radio"])
        assert result.exit_code == 0, result.output
        assert composing.labels == []


class TestYoutubeProgress:
    """mc play <YouTube URL> waits up to a minute; it gets the same transient line."""

    URL = "https://youtube.com/watch?v=abc"
    REPLY = {"track": {"title": "Clip", "source_type": "youtube"}}

    @pytest.fixture
    def loading(self, progress_recorder):
        from music_cli.cli import progress

        return progress_recorder(progress, "DelayedProgress")

    @pytest.mark.parametrize(
        "args",
        [["play", URL], ["play", "-m", "youtube", URL], ["play", "-m", "yt", URL]],
        ids=["detected", "youtube", "yt"],
    )
    def test_shown_around_the_request(self, runner, daemon, loading, args) -> None:
        daemon(self.REPLY)
        result = runner.invoke(main, args)
        assert result.exit_code == 0, result.output
        assert loading.labels == ["Loading YouTube audio"]
        assert loading.endings == [None]
        assert result.stdout == f"{PLAY} Playing: Clip [youtube]\n"

    @pytest.mark.parametrize("error", [ConnectionError, KeyboardInterrupt])
    def test_closed_when_the_request_fails(self, runner, daemon, loading, error) -> None:
        daemon(error("daemon not running"))
        result = runner.invoke(main, ["play", self.URL])
        assert result.exit_code == 1
        assert loading.endings == [error]
        assert result.stdout == ""

    def _client(self, monkeypatch, on_play) -> None:
        from music_cli.cli import runtime

        class Client:
            def play(self, _request):
                on_play()
                return TestYoutubeProgress.REPLY

        monkeypatch.setattr(runtime, "ensure_daemon", Client)
        monkeypatch.setattr(playback_mod, "check_ffplay_available", lambda: True)

    def test_elapsed_after_two_seconds_on_a_terminal_then_cleared(
        self, runner, monkeypatch
    ) -> None:
        from unittest.mock import MagicMock

        from music_cli.cli import progress
        from music_cli.cli.style import make_console

        monkeypatch.setenv("TERM", "xterm-256color")
        stream = TestTerminalRendering.Tty()
        now = [100.0]
        timers: list[MagicMock] = []
        real = progress.DelayedProgress

        def timer(delay, callback):
            timers.append(MagicMock(delay=delay, callback=callback))
            return timers[-1]

        def delayed(label):
            console = make_console(stream=stream, env={"TERM": "xterm"}, no_color=False)
            return real(label, console=console, clock=lambda: now[0], timer=timer)

        def slow_request() -> None:
            now[0] += 3
            timers[0].callback()

        monkeypatch.setattr(progress, "DelayedProgress", delayed)
        self._client(monkeypatch, slow_request)
        result = runner.invoke(main, ["play", self.URL])
        assert result.exit_code == 0, result.output
        assert [t.delay for t in timers] == [2.0]
        timers[0].cancel.assert_called_once()
        shown = stream.getvalue()
        assert "Loading YouTube audio  3s" in ANSI.sub("", shown)
        assert "\x1b[2K" in shown.rsplit("Loading YouTube audio", 1)[1]
        assert result.stdout == f"{PLAY} Playing: Clip [youtube]\n"
        assert result.stderr == ""

    def test_nothing_on_a_pipe(self, runner, monkeypatch) -> None:
        self._client(monkeypatch, lambda: None)
        result = runner.invoke(main, ["play", self.URL])
        assert result.exit_code == 0, result.output
        assert result.stdout == f"{PLAY} Playing: Clip [youtube]\n"
        assert result.stderr == ""
