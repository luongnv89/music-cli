"""`mc ai` list, generation progress and completion output (#195).

Rendering is checked through render_text() with explicit capabilities, so it
never depends on the terminal the suite runs in. CLI tests mock the daemon
client and never generate audio: CliRunner's stdout is a pipe, so it gets
plain records, and a terminal is simulated by patching the style module.
Progress runs on an injected console and clock, so no test sleeps.
"""

from __future__ import annotations

import io
import json
import sys
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner
from rich.cells import cell_len

import music_cli.cli.ai_view as ai_view
import music_cli.cli.style as style_mod
from music_cli.cli import main
from music_cli.cli.ai_view import ai_record, build_ai_list, build_completion, completion_record
from music_cli.cli.progress import DelayedProgress
from music_cli.cli.render import render_text
from music_cli.cli.style import ColorTier, TerminalCaps, console_for_caps

WIDTHS = [120, 80, 60, 40, 24]
ELLIPSIS = "\N{HORIZONTAL ELLIPSIS}"
ERASE_LINE = "\x1b[2K"
LONG_PROMPT = (
    "a slow, warm lo-fi beat with vinyl crackle, soft rain on the window, a distant "
    "piano in a minor key, brushed drums, an upright bass walking under it all, "
    "東京の夜 city lights and a saxophone that answers every phrase late at night"
)
HOSTILE_PROMPT = "evil\x1b[31mred\x07 prompt"
HOSTILE_SHOWN = "evil\\x1b[31mred\\x07"
TRACKS = [
    {
        "index": 1,
        "prompt": LONG_PROMPT,
        "duration": 30,
        "timestamp": "2026-12-12T15:24:57.123456",
        "model": "ace-music-v1-flash",
        "file_exists": True,
    },
    {
        "index": 2,
        "prompt": HOSTILE_PROMPT,
        "duration": 15,
        "timestamp": "2026-12-11T08:05:00",
        "model": "musicgen-small",
        "file_exists": False,
    },
    # An older shape: no model, timestamp or file state.
    {"index": 3, "prompt": "jazz", "duration": None},
]
PLAY_TRACK = {
    "source": "/music/ai/track-1.wav",
    "source_type": "ai",
    "title": f"AI: {LONG_PROMPT[:40]}...",
    "metadata": {"prompt": LONG_PROMPT, "duration": 30, "model": "ace-music-v1-flash"},
}
PLAY_RESPONSE = {"status": "playing", "prompt": LONG_PROMPT, "track": PLAY_TRACK}
# A regeneration response has no top-level prompt and a shortened title.
REGEN_RESPONSE = {
    "status": "playing",
    "regenerated": True,
    "track": {
        "source": "/music/ai/track-2.wav",
        "title": f"AI: {LONG_PROMPT[:40]}...",
        "metadata": {"prompt": LONG_PROMPT, "duration": 30, "model": "musicgen-small"},
    },
}


def caps(width: int) -> TerminalCaps:
    return TerminalCaps(ColorTier.MONO, unicode=True, width=width, is_tty=True)


# Panel borders: vertical, the four rounded corners, horizontal and the title notches.
BOX = {chr(code) for code in (0x2502, 0x256D, 0x256E, 0x2570, 0x256F, 0x2500, 0x2524, 0x251C)}


def squash(text: str) -> str:
    return "".join(text.split())


def unframed(text: str) -> str:
    """*text* without whitespace or panel borders, so wrapped values join up."""
    return "".join(ch for ch in squash(text) if ch not in BOX)


def _cell_slice(line: str, start: int, end: int | None) -> str:
    """The characters of *line* between display cells *start* and *end*."""
    kept, pos = [], 0
    for char in line:
        width = cell_len(char)
        if pos >= start and (end is None or pos + width <= end):
            kept.append(char)
        pos += width
    return "".join(kept)


def column(out: str, header: str) -> str:
    """Everything a table shows under *header*, whitespace removed.

    A stacked layout prints each field contiguously, so there the whole
    output is returned (whitespace removed).
    """
    lines = out.splitlines()
    head = next((n for n, line in enumerate(lines) if line.startswith("#  Prompt")), None)
    if head is None:
        return squash(out)
    names = lines[head].split()
    starts = [lines[head].index(name) for name in names]  # headers are ASCII
    i = names.index(header)
    end = starts[i + 1] if i + 1 < len(starts) else None
    parts = []
    for line in lines[head + 1 :]:
        if not line.strip():
            break
        parts.append(_cell_slice(line, starts[i], end))
    return squash("".join(parts))


def assert_fits(text: str, width: int) -> None:
    for line in text.splitlines():
        assert cell_len(line) <= width, f"{line!r} is wider than {width}"


def stdout_after_confirm(stdout: str, typed: str) -> str:
    """Drop the Windows-only echo of a typed confirm answer from stdout.

    On Windows, click hands the prompt's last character to the input function
    without redirecting stdout to stderr, so CliRunner writes " <typed>\n" to
    stdout even for click.confirm(err=True). Only that prefix is removed.
    """
    echo = f" {typed}\n"
    if sys.platform == "win32" and stdout.startswith(echo):
        return stdout[len(echo) :]
    return stdout


class TtyStream(io.StringIO):
    def isatty(self) -> bool:
        return True


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class ProgressSpy:
    """A progress factory on a fake 80-column terminal with no delay."""

    def __init__(self) -> None:
        self.stream = TtyStream()
        self.clock = FakeClock()
        self.bars: list[DelayedProgress] = []
        self.exits = 0

    def __call__(self, label: str):
        spy = self
        console = console_for_caps(caps(80), self.stream, legacy_windows=False, height=24)
        bar = DelayedProgress(label, console=console, clock=self.clock, delay=0)
        self.bars.append(bar)

        class Tracked:
            def __enter__(self):
                return bar.__enter__()

            def __exit__(self, *exc):
                spy.exits += 1
                return bar.__exit__(*exc)

        return Tracked()

    def advance(self, seconds: float) -> None:
        self.clock.now += seconds


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def client() -> MagicMock:
    mock = MagicMock()
    mock.ai_list.return_value = TRACKS
    mock.ai_play.return_value = PLAY_RESPONSE
    mock.ai_replay.return_value = {"status": "playing", "track": PLAY_TRACK}
    mock.ai_remove.return_value = {
        "status": "removed",
        "prompt": LONG_PROMPT,
        "file_path": "/music/ai/track-1.wav",
    }
    with patch("music_cli.cli.runtime.ensure_daemon", return_value=mock):
        yield mock


@pytest.fixture
def terminal(monkeypatch):
    """Make the commands see an 80-column terminal on CliRunner's stdout."""
    monkeypatch.setattr(style_mod, "get_caps", lambda err=False: caps(80))
    monkeypatch.setattr(
        style_mod,
        "make_console",
        lambda err=False, **_: console_for_caps(
            caps(80), sys.stdout, legacy_windows=False, height=24
        ),
    )


@pytest.fixture
def progress(monkeypatch) -> ProgressSpy:
    monkeypatch.setenv("TERM", "xterm-256color")  # Rich spots dumb terminals by TERM
    spy = ProgressSpy()
    monkeypatch.setattr(ai_view, "progress_factory", spy)
    return spy


# ---------------------------------------------------------------------------
# AC1 - complete prompts, model, duration, creation time and status
# ---------------------------------------------------------------------------


class TestRecords:
    def test_record_keeps_every_field_and_marks_status(self) -> None:
        assert ai_record(TRACKS[0]) == {
            "index": 1,
            "prompt": LONG_PROMPT,
            "model": "ace-music-v1-flash",
            "duration": 30,
            "timestamp": "2026-12-12T15:24:57.123456",
            "file_exists": True,
            "status": "ready",
        }
        assert ai_record(TRACKS[1])["status"] == "missing"

    @pytest.mark.parametrize(("value", "status"), [(False, "missing"), ("false", "ready")])
    def test_only_a_reported_false_marks_missing(self, value, status) -> None:
        assert ai_record({"file_exists": value})["status"] == status

    def test_record_tolerates_an_older_shape(self) -> None:
        record = ai_record(TRACKS[2])
        assert record["model"] is None and record["duration"] is None
        assert record["timestamp"] is None and record["status"] == "ready"

    @pytest.mark.parametrize("duration", [float("nan"), -1, True, "15", 10**400])
    def test_invalid_durations_become_null(self, duration) -> None:
        assert ai_record({"duration": duration})["duration"] is None

    @pytest.mark.parametrize("width", WIDTHS)
    def test_terminal_list_keeps_every_value_at_every_width(self, width: int) -> None:
        out = render_text(build_ai_list([ai_record(t) for t in TRACKS]), caps(width))
        assert_fits(out, width)
        assert squash(LONG_PROMPT) in column(out, "Prompt")
        assert squash(HOSTILE_SHOWN) in column(out, "Prompt")
        assert "ace-music-v1-flash" in column(out, "Model")
        assert "0:30" in column(out, "Duration")
        assert "2026-12-1215:24" in column(out, "Created")
        for value in ("ready", "missing"):
            assert value in column(out, "Status")
        assert "\x1b" not in out and "\x07" not in out
        assert ELLIPSIS not in out

    def test_empty_terminal_list_suggests_generation(self) -> None:
        out = render_text(build_ai_list([]), caps(80))
        assert "No AI-generated tracks yet." in out and "mc ai play" in out


class TestListCommand:
    def test_pipe_gets_full_tab_separated_records(self, runner, client) -> None:
        result = runner.invoke(main, ["ai", "list"])
        assert result.exit_code == 0, result.output
        lines = result.stdout.splitlines()
        assert len(lines) == 3
        assert lines[0].split("\t") == [
            "1",
            LONG_PROMPT,
            "ace-music-v1-flash",
            "30",
            "2026-12-12T15:24:57.123456",
            "true",
            "ready",
        ]
        assert lines[1].split("\t")[1] == HOSTILE_SHOWN + " prompt"
        assert lines[1].endswith("\tmissing")

    @pytest.mark.parametrize("args", [["ai"], ["ai", "list"]], ids=" ".join)
    def test_json_is_an_array_of_full_records(self, runner, client, args) -> None:
        result = runner.invoke(main, ["--format", "json", *args])
        assert result.exit_code == 0, result.output
        records = json.loads(result.stdout)
        assert [r["prompt"] for r in records] == [LONG_PROMPT, HOSTILE_PROMPT, "jazz"]
        assert [r["status"] for r in records] == ["ready", "missing", "ready"]
        assert records[0]["model"] == "ace-music-v1-flash" and records[0]["duration"] == 30
        assert "\x1b" not in result.stdout

    def test_terminal_gets_the_table(self, runner, client, terminal) -> None:
        result = runner.invoke(main, ["ai", "list"])
        assert result.exit_code == 0, result.output
        assert "AI-generated tracks" in result.stdout
        assert squash(LONG_PROMPT) in column(result.stdout, "Prompt")
        assert "missing" in result.stdout and "mc ai replay" in result.stdout

    def test_empty_pipe_keeps_stdout_clean(self, runner, client) -> None:
        client.ai_list.return_value = []
        result = runner.invoke(main, ["ai", "list"])
        assert result.exit_code == 0
        assert result.stdout == ""
        assert "No AI-generated tracks yet." in result.stderr

    def test_empty_json_is_an_empty_array(self, runner, client) -> None:
        client.ai_list.return_value = []
        result = runner.invoke(main, ["--format", "json", "ai", "list"])
        assert json.loads(result.stdout) == []

    def test_connection_error_exits_1(self, runner, client) -> None:
        client.ai_list.side_effect = ConnectionError("daemon gone")
        result = runner.invoke(main, ["ai", "list"])
        assert result.exit_code == 1
        assert "daemon gone" in result.stderr and result.stdout == ""

    @pytest.mark.parametrize(
        "args", [["ai", "play"], ["ai", "replay", "1"], ["ai", "remove", "1"]], ids=" ".join
    )
    def test_actions_still_reject_json(self, runner, client, args) -> None:
        result = runner.invoke(main, ["--format", "json", *args])
        assert result.exit_code == 2 and result.stdout == ""
        client.ai_play.assert_not_called()
        client.ai_replay.assert_not_called()
        client.ai_remove.assert_not_called()


# ---------------------------------------------------------------------------
# AC2 - elapsed time on interactive stderr, real result in a completion panel
# ---------------------------------------------------------------------------


class TestCompletion:
    def test_record_prefers_the_full_prompt_over_the_title(self) -> None:
        record = completion_record(REGEN_RESPONSE, index=2, prompt="fallback")
        assert record == {
            "status": "playing",
            "index": 2,
            "prompt": LONG_PROMPT,
            "model": "musicgen-small",
            "duration": 30,
            "file": "/music/ai/track-2.wav",
        }

    def test_record_falls_back_when_the_daemon_says_little(self) -> None:
        record = completion_record({"track": {"title": "AI Track"}}, prompt="lofi")
        assert record["prompt"] == "lofi" and record["model"] is None
        assert completion_record({})["prompt"] is None

    @pytest.mark.parametrize("width", WIDTHS)
    def test_panel_shows_the_whole_result(self, width: int) -> None:
        record = completion_record(PLAY_RESPONSE)
        out = render_text(build_completion(record, "Generated and playing"), caps(width))
        assert_fits(out, width)
        flat = unframed(out)
        for value in (LONG_PROMPT, "ace-music-v1-flash", "0:30", "/music/ai/track-1.wav"):
            assert squash(value) in flat
        assert "Generatedandplaying" in flat


class TestGenerationProgress:
    def test_elapsed_time_on_stderr_and_panel_on_stdout(
        self, runner, client, terminal, progress
    ) -> None:
        def generate(**_):
            progress.advance(75)
            return PLAY_RESPONSE

        client.ai_play.side_effect = generate
        result = runner.invoke(main, ["ai", "play", "-p", LONG_PROMPT])
        assert result.exit_code == 0, result.output
        shown = progress.stream.getvalue()
        assert "Generating AI music" in shown and "1m 15s" in shown
        assert ERASE_LINE in shown.rsplit("Generating AI music", 1)[1]
        assert progress.exits == 1 and not progress.bars[0].visible
        assert "Generating" not in result.stdout
        assert "Generated and playing" in result.stdout
        flat = unframed(result.stdout)
        for value in (LONG_PROMPT, "ace-music-v1-flash", "0:30", "mc ai play -d 30"):
            assert squash(value) in flat

    def test_no_progress_off_a_terminal(self, runner, client) -> None:
        result = runner.invoke(main, ["ai", "play", "-p", "jazz"])
        assert result.exit_code == 0, result.output
        assert "Generating" not in result.output
        assert "composing" not in result.output

    def test_pipe_gets_key_records_and_the_tip_on_stderr(self, runner, client) -> None:
        result = runner.invoke(main, ["ai", "play"])
        assert result.exit_code == 0, result.output
        assert result.stdout.splitlines() == [
            "status\tplaying",
            f"prompt\t{LONG_PROMPT}",
            "model\tace-music-v1-flash",
            "duration\t30",
            "file\t/music/ai/track-1.wav",
        ]
        assert "mc ai play -d 30" in result.stderr
        client.ai_play.assert_called_once_with(
            prompt=None, duration=15, mood=None, model=None, lyrics=None
        )

    def test_no_tip_for_a_chosen_duration(self, runner, client) -> None:
        result = runner.invoke(main, ["ai", "play", "-d", "30"])
        assert result.exit_code == 0
        assert "-d 30" not in result.stderr

    def test_older_response_shape_still_renders(self, runner, client) -> None:
        client.ai_play.return_value = {
            "track": {"title": "AI Track", "metadata": {"model": "musicgen-small"}},
            "prompt": "lofi beats",
        }
        result = runner.invoke(main, ["ai", "play"])
        assert result.exit_code == 0
        assert "prompt\tlofi beats" in result.stdout


# ---------------------------------------------------------------------------
# AC3 - confirmations kept; progress cleaned up after failures and interrupts
# ---------------------------------------------------------------------------


class TestFailureCleanup:
    def test_backend_error_exits_1_after_progress_is_erased(self, runner, client, progress) -> None:
        client.ai_play.return_value = {"error": "Failed to generate AI music"}
        result = runner.invoke(main, ["ai", "play"])
        assert result.exit_code == 1
        assert "Failed to generate AI music" in result.stderr and result.stdout == ""
        assert progress.exits == 1 and not progress.bars[0].visible

    def test_connection_error_exits_1_after_progress_is_erased(
        self, runner, client, progress
    ) -> None:
        client.ai_play.side_effect = ConnectionError("timed out")
        result = runner.invoke(main, ["ai", "play"])
        assert result.exit_code == 1
        assert "timed out" in result.stderr and result.stdout == ""
        assert progress.exits == 1 and not progress.bars[0].visible

    def test_interrupt_erases_progress_and_explains(self, runner, client, progress) -> None:
        client.ai_play.side_effect = KeyboardInterrupt
        result = runner.invoke(main, ["ai", "play"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "daemon may still finish" in result.stderr
        assert progress.exits == 1 and not progress.bars[0].visible
        assert ERASE_LINE in progress.stream.getvalue()

    def test_unknown_model_fails_before_any_progress(self, runner, client, progress) -> None:
        with patch("music_cli.cli.ai.get_config") as config:
            config.return_value.validate_ai_model.return_value = False
            config.return_value.list_ai_models.return_value = ["musicgen-small"]
            result = runner.invoke(main, ["ai", "play", "-m", "nope"])
        assert result.exit_code == 1
        assert progress.bars == []
        client.ai_play.assert_not_called()


class TestReplay:
    def test_existing_file_shows_the_full_prompt_not_the_title(self, runner, client) -> None:
        result = runner.invoke(main, ["ai", "replay", "1"])
        assert result.exit_code == 0, result.output
        assert f"prompt\t{LONG_PROMPT}" in result.stdout
        assert "index\t1" in result.stdout
        client.ai_replay.assert_called_once_with(1)

    def test_missing_file_declined_cancels(self, runner, client, progress) -> None:
        client.ai_replay.return_value = {"status": "file_missing", "prompt": LONG_PROMPT}
        result = runner.invoke(main, ["ai", "replay", "2"], input="n\n")
        assert result.exit_code == 0, result.output
        assert stdout_after_confirm(result.stdout, "n") == ""
        assert "Audio file not found for track #2" in result.stderr
        assert squash(LONG_PROMPT) in squash(result.stderr)
        assert "Regenerate with the same prompt?" in result.stderr
        assert "Cancelled." in result.stderr
        client.ai_replay.assert_called_once_with(2)
        assert progress.bars == []

    def test_missing_file_regenerates_with_progress(
        self, runner, client, terminal, progress
    ) -> None:
        def replay(index, regenerate=False):
            if not regenerate:
                return {"status": "file_missing", "prompt": LONG_PROMPT}
            progress.advance(42)
            return REGEN_RESPONSE

        client.ai_replay.side_effect = replay
        result = runner.invoke(main, ["ai", "replay", "2"], input="y\n")
        assert result.exit_code == 0, result.output
        shown = progress.stream.getvalue()
        assert "Regenerating AI music" in shown and "42s" in shown
        assert not progress.bars[0].visible
        assert "Regenerated and playing" in result.stdout
        assert squash(LONG_PROMPT) in unframed(result.stdout)
        assert client.ai_replay.call_count == 2

    @pytest.mark.parametrize(
        "failure",
        [ConnectionError("lost"), KeyboardInterrupt(), {"error": "Failed to regenerate"}],
        ids=["connection", "interrupt", "backend"],
    )
    def test_failed_regeneration_cleans_up(self, runner, client, progress, failure) -> None:
        def replay(index, regenerate=False):
            if not regenerate:
                return {"status": "file_missing", "prompt": "calm piano"}
            if isinstance(failure, BaseException):
                raise failure
            return failure

        client.ai_replay.side_effect = replay
        result = runner.invoke(main, ["ai", "replay", "1"], input="y\n")
        assert result.exit_code == 1
        assert stdout_after_confirm(result.stdout, "y") == ""
        assert progress.exits == 1 and not progress.bars[0].visible

    def test_existing_file_panel_omits_an_unknown_model(self, runner, client, terminal) -> None:
        client.ai_replay.return_value = {
            "status": "playing",
            "track": {"source": "/music/ai/a.wav", "metadata": {"prompt": "calm", "duration": 15}},
        }
        result = runner.invoke(main, ["ai", "replay", "1"])
        assert result.exit_code == 0, result.output
        assert "Playing" in result.stdout and "calm" in result.stdout
        assert "Model" not in result.stdout and "0:15" in result.stdout

    def test_non_string_prompt_does_not_crash(self, runner, client) -> None:
        client.ai_replay.return_value = {"status": "file_missing", "prompt": ["odd", 1]}
        result = runner.invoke(main, ["ai", "replay", "1"], input="n\n")
        assert result.exit_code == 0, result.output
        assert "['odd', 1]" in result.stderr

    def test_replay_error_exits_1(self, runner, client) -> None:
        client.ai_replay.return_value = {"error": "Invalid index. Choose between 1 and 3"}
        result = runner.invoke(main, ["ai", "replay", "9"])
        assert result.exit_code == 1
        assert "Invalid index" in result.stderr and result.stdout == ""


class TestRemove:
    def test_declined_removal_keeps_the_track(self, runner, client) -> None:
        result = runner.invoke(main, ["ai", "remove", "1"], input="n\n")
        assert result.exit_code == 0, result.output
        assert stdout_after_confirm(result.stdout, "n") == ""
        assert squash(f"Track #1: {LONG_PROMPT}") in squash(result.stderr)
        assert "ace-music-v1-flash" in result.stderr and "ready" in result.stderr
        assert "Remove this track and its audio file?" in result.stderr
        assert "Cancelled." in result.stderr
        client.ai_remove.assert_not_called()

    def test_default_answer_is_no(self, runner, client) -> None:
        result = runner.invoke(main, ["ai", "remove", "1"], input="\n")
        assert result.exit_code == 0
        assert "Cancelled." in result.stderr
        client.ai_remove.assert_not_called()

    def test_confirmed_removal_reports_the_full_prompt(self, runner, client) -> None:
        result = runner.invoke(main, ["ai", "remove", "1"], input="y\n")
        assert result.exit_code == 0, result.output
        assert stdout_after_confirm(result.stdout, "y") == f"Removed: {LONG_PROMPT}\n"
        client.ai_remove.assert_called_once_with(1)

    def test_missing_track_is_shown_as_missing(self, runner, client) -> None:
        result = runner.invoke(main, ["ai", "remove", "2"], input="n\n")
        assert "missing" in result.stderr
        assert HOSTILE_SHOWN in result.stderr and "\x1b" not in result.stderr

    def test_response_without_prompt_uses_the_listed_one(self, runner, client) -> None:
        client.ai_remove.return_value = {"removed": True}
        result = runner.invoke(main, ["ai", "remove", "3"], input="y\n")
        assert result.exit_code == 0
        assert stdout_after_confirm(result.stdout, "y") == "Removed: jazz\n"

    @pytest.mark.parametrize(
        ("tracks", "message"),
        [
            ([], "No AI tracks to remove."),
            (TRACKS, "Invalid track number. Choose between 1 and 3."),
        ],
        ids=["empty", "out-of-range"],
    )
    def test_unknown_track_exits_1(self, runner, client, tracks, message) -> None:
        client.ai_list.return_value = tracks
        result = runner.invoke(main, ["ai", "remove", "9"])
        assert result.exit_code == 1
        assert message in result.stderr
        client.ai_remove.assert_not_called()
