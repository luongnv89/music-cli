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
import types
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner
from rich.cells import cell_len

import music_cli.cli.ai_models as ai_models_mod
import music_cli.cli.ai_view as ai_view
import music_cli.cli.style as style_mod
from music_cli.cli import main
from music_cli.cli.ai_models_view import (
    EMPTY_HINT,
    EMPTY_MESSAGE,
    TYPE_LABELS,
    build_inventory,
    format_size,
    inventory_stats,
    model_record,
    size_of,
    storage_pairs,
)
from music_cli.cli.ai_view import ai_record, build_ai_list, build_completion, completion_record
from music_cli.cli.progress import DelayedProgress
from music_cli.cli.render import render_text
from music_cli.cli.style import ColorTier, TerminalCaps, console_for_caps
from music_cli.model_manager import ModelInfo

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

    def test_cp1252_pipe_escapes_what_it_cannot_write(self, client) -> None:
        """#218: a Windows pipe is cp1252; the CJK in the prompt must not raise."""
        result = CliRunner(charset="cp1252").invoke(main, ["ai", "play"])
        assert result.exit_code == 0, result.exception
        escaped = LONG_PROMPT.encode("cp1252", "backslashreplace").decode("cp1252")
        assert f"prompt\t{escaped}" in result.stdout.splitlines()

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
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "Error: Unknown or disabled model 'nope'" in result.stderr
        assert "Available models: musicgen-small" in result.stderr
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
        client.ai_replay.return_value = {"error": "Audio player failed to start"}
        result = runner.invoke(main, ["ai", "replay", "3"])
        assert result.exit_code == 1
        assert "Audio player failed to start" in result.stderr and result.stdout == ""

    def test_out_of_range_replay_is_invalid_input(self, runner, client) -> None:
        result = runner.invoke(main, ["ai", "replay", "9"])
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "Error: Invalid track number. Choose between 1 and 3." in result.stderr
        assert "mc ai list" in result.stderr
        client.ai_replay.assert_not_called()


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

    def test_empty_library_exits_1(self, runner, client) -> None:
        client.ai_list.return_value = []
        result = runner.invoke(main, ["ai", "remove", "9"])
        assert result.exit_code == 1
        assert "No AI tracks to remove." in result.stderr
        client.ai_remove.assert_not_called()

    def test_out_of_range_number_is_invalid_input(self, runner, client) -> None:
        client.ai_list.return_value = TRACKS
        result = runner.invoke(main, ["ai", "remove", "9"])
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "Error: Invalid track number. Choose between 1 and 3." in result.stderr
        assert "mc ai list" in result.stderr
        client.ai_remove.assert_not_called()


# ---------------------------------------------------------------------------
# #196 - AI model inventory and storage (mc ai model list/download/delete/default)
# ---------------------------------------------------------------------------


def model_info(
    model_id: str,
    model_type: str = "musicgen",
    *,
    description: str = "",
    expected: float = 0.0,
    downloaded: bool = False,
    cached: float | None = None,
    default: bool = False,
    enabled: bool = True,
) -> ModelInfo:
    return ModelInfo(
        id=model_id,
        hf_model_id=f"org/{model_id}",
        model_type=model_type,
        description=description,
        expected_size_gb=expected,
        is_downloaded=downloaded,
        cached_size_gb=cached,
        is_default=default,
        enabled=enabled,
        max_duration=30,
    )


# Every state at once: default + downloaded, a downloaded model whose size the
# cache does not report, a disabled one, a remote one, one without an
# estimate, one whose real size is 0 GB, and a plain downloadable one.
MODELS = [
    model_info(
        "musicgen-small",
        description="Fast music",
        expected=1.2,
        downloaded=True,
        cached=1.18,
        default=True,
    ),
    model_info("musicgen-medium", description="Balanced", expected=6.0, downloaded=True),
    model_info("musicgen-large", description="Best quality", expected=13.0, enabled=False),
    model_info("musicgen-melody", description="Melody", expected=2.0),
    model_info("ace-music-v1-flash", "remote", description="Remote endpoint"),
    model_info("audioldm-s-full-v2", "audioldm", description="Sound effects"),
    model_info(
        "bark-small", "bark", description="Speech", expected=1.5, downloaded=True, cached=0.0
    ),
]
BY_ID = {m.id: m for m in MODELS}
METER_GLYPHS = ("\N{FULL BLOCK}", "\N{LIGHT SHADE}")


def plain(records_text: str) -> dict[str, list[str]]:
    return {line.split("\t")[0]: line.split("\t") for line in records_text.splitlines()}


class TestModelRecords:
    @pytest.mark.parametrize(
        "model_id,expected,shown",
        [
            ("musicgen-small", (1.18, "actual"), "1.2 GB"),
            ("musicgen-medium", (None, "unknown"), "unknown"),  # never the estimate
            ("musicgen-large", (13.0, "estimated"), "~13.0 GB est."),
            ("ace-music-v1-flash", (None, "none"), "no local files"),
            ("audioldm-s-full-v2", (None, "unknown"), "unknown"),
            ("bark-small", (0.0, "actual"), "0.0 GB"),
        ],
    )
    def test_sizes_say_whether_they_are_actual_or_estimated(
        self, model_id, expected, shown
    ) -> None:
        assert size_of(BY_ID[model_id]) == expected
        assert format_size(*expected) == shown

    def test_record_separates_availability_from_flags(self) -> None:
        assert model_record(BY_ID["musicgen-small"]) == {
            "id": "musicgen-small",
            "type": "musicgen",
            "status": "downloaded",
            "default": True,
            "enabled": True,
            "size_gb": 1.18,
            "size_kind": "actual",
            "description": "Fast music",
        }
        large = model_record(BY_ID["musicgen-large"])
        assert (large["status"], large["enabled"], large["size_kind"]) == (
            "available",
            False,
            "estimated",
        )
        assert model_record(BY_ID["ace-music-v1-flash"])["status"] == "remote"

    def test_stats_count_local_models_and_unknown_sizes(self) -> None:
        stats = inventory_stats(MODELS)
        assert (stats.local, stats.downloaded, stats.remote, stats.disabled) == (6, 3, 1, 1)
        assert stats.actual_gb == pytest.approx(1.18)
        assert stats.actual_unknown == 1
        assert stats.estimated_gb == pytest.approx(15.0)
        assert stats.estimated_unknown == 1

    def test_storage_summary_uses_the_real_counts(self) -> None:
        pairs = dict(storage_pairs(inventory_stats(MODELS), "musicgen-small", MODELS))
        assert pairs == {
            "Default": "musicgen-small",
            "On disk": "1.2 GB actual + 1 model of unknown size",
            "Not downloaded": "3 models, ~15.0 GB est. (1 without an estimate)",
            "Remote": "1 model, no local files",
            "Disabled": "1 model",
        }

    def test_unconfigured_default_is_flagged(self) -> None:
        pairs = dict(storage_pairs(inventory_stats(MODELS), "ghost", MODELS))
        assert pairs["Default"] == "ghost (not configured)"

    def test_nothing_downloaded_and_remote_only(self) -> None:
        fresh = [BY_ID["musicgen-melody"]]
        assert dict(storage_pairs(inventory_stats(fresh), None, fresh))["On disk"] == (
            "nothing downloaded"
        )
        remote = [BY_ID["ace-music-v1-flash"]]
        pairs = dict(storage_pairs(inventory_stats(remote), None, remote))
        assert pairs["Downloaded"] == "no local models" and pairs["Default"] == "none"


class TestInventoryView:
    @pytest.mark.parametrize("width", WIDTHS)
    def test_every_model_state_and_description_at_every_width(self, width: int) -> None:
        out = render_text(build_inventory(MODELS, "musicgen-small"), caps(width))
        assert_fits(out, width)
        flat = unframed(out)
        for model in MODELS:
            assert squash(model.id) in flat
            assert squash(model.description) in flat
        for word in ("default", "downloaded", "available", "disabled", "remote", "est."):
            assert word in flat
        assert "~13.0GBest." in flat and "1.2GB" in flat and "3/6" in flat
        positions = [flat.index(squash(TYPE_LABELS[t])) for t in ("musicgen", "remote", "bark")]
        assert positions == sorted(positions)  # one heading per type, in listing order

    def test_ascii_mono_uses_fallback_glyphs_and_no_escapes(self) -> None:
        ascii_caps = TerminalCaps(ColorTier.MONO, unicode=False, width=80, is_tty=True)
        out = render_text(build_inventory(MODELS, "musicgen-small"), ascii_caps)
        assert "\x1b" not in out
        assert "#" in out and "->" in out
        assert not any(ord(char) > 127 for char in out)

    def test_meter_is_left_out_without_local_models(self) -> None:
        remote = [BY_ID["ace-music-v1-flash"]]
        out = render_text(build_inventory(remote, "ace-music-v1-flash"), caps(80))
        assert not any(mark in out for mark in METER_GLYPHS)
        assert "no local models" in out

    def test_hostile_description_is_escaped(self) -> None:
        hostile = [model_info("evil", description="bad\x1b[31mred")]
        out = render_text(build_inventory(hostile, None), caps(80))
        assert "\x1b[31m" not in out and "\\x1b[31mred" in out

    def test_empty_configuration(self) -> None:
        out = render_text(build_inventory([], None), caps(80))
        assert EMPTY_MESSAGE in out and EMPTY_HINT in out


@pytest.fixture
def manager():
    """A mocked ModelManager over MODELS; downloads update what get_model reports."""
    state = dict(BY_ID)
    mock = MagicMock()
    mock.list_models.side_effect = lambda: list(state.values())
    mock.get_model.side_effect = state.get
    mock.validate_model.return_value = (True, "")
    mock.state = state
    config = MagicMock()
    config.get_default_ai_model.return_value = "musicgen-small"
    mock.config = config
    with (
        patch("music_cli.cli.ai_models.get_config", return_value=config),
        patch("music_cli.model_manager.ModelManager", return_value=mock),
    ):
        yield mock


@pytest.fixture
def download_progress(monkeypatch) -> ProgressSpy:
    monkeypatch.setenv("TERM", "xterm-256color")  # Rich spots dumb terminals by TERM
    spy = ProgressSpy()
    monkeypatch.setattr(ai_models_mod, "progress_factory", spy)
    return spy


@pytest.fixture
def hub_bars(monkeypatch) -> dict:
    """A stand-in huggingface_hub whose progress-bar switch records its calls."""
    record: dict = {"disabled": False, "calls": []}
    utils = types.ModuleType("huggingface_hub.utils")
    utils.are_progress_bars_disabled = lambda: record["disabled"]

    def switch(off: bool):
        def call() -> None:
            record["calls"].append("off" if off else "on")
            record["disabled"] = off

        return call

    utils.disable_progress_bars = switch(True)
    utils.enable_progress_bars = switch(False)
    hub = types.ModuleType("huggingface_hub")
    hub.utils = utils
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    monkeypatch.setitem(sys.modules, "huggingface_hub.utils", utils)
    return record


class TestModelList:
    @pytest.mark.parametrize("args", [["ai", "model", "list"], ["ai", "model"], ["ai", "models"]])
    def test_pipe_gets_one_record_per_model(self, runner, manager, args) -> None:
        result = runner.invoke(main, args)
        assert result.exit_code == 0, result.output
        records = plain(result.stdout)
        assert list(records) == [m.id for m in MODELS]
        assert records["musicgen-small"] == [
            "musicgen-small",
            "musicgen",
            "downloaded",
            "true",
            "true",
            "1.18",
            "actual",
            "Fast music",
        ]
        assert records["musicgen-medium"][2:7] == ["downloaded", "false", "true", "", "unknown"]
        assert records["musicgen-large"][2:7] == [
            "available",
            "false",
            "false",
            "13.0",
            "estimated",
        ]
        assert records["ace-music-v1-flash"][2:7] == ["remote", "false", "true", "", "none"]
        assert result.stderr == ""

    def test_cp1252_pipe_escapes_what_it_cannot_write(self, manager) -> None:
        """#218: a model description in CJK must not raise on a cp1252 pipe."""
        manager.state["zz-cjk"] = model_info("zz-cjk", description=chr(0x6771) + chr(0x4EAC))
        result = CliRunner(charset="cp1252").invoke(main, ["ai", "model", "list"])
        assert result.exit_code == 0, result.exception
        assert plain(result.stdout)["zz-cjk"][-1] == "\\u6771\\u4eac"

    def test_terminal_gets_the_grouped_inventory(self, runner, manager, terminal) -> None:
        result = runner.invoke(main, ["ai", "model", "list"])
        assert result.exit_code == 0, result.output
        assert_fits(result.stdout, 80)
        flat = unframed(result.stdout)
        for value in ("AImodels", "Storage", "3/6", "mcaimodeldownload<model_id>"):
            assert value in flat
        manager.list_models.assert_called_once()  # one cache scan feeds every figure
        manager.get_summary.assert_not_called()

    def test_empty_configuration_keeps_stdout_clean(self, runner, manager) -> None:
        manager.state.clear()
        result = runner.invoke(main, ["ai", "model", "list"])
        assert result.exit_code == 0
        assert result.stdout == ""
        assert EMPTY_MESSAGE in result.stderr and "[ai.models]" in result.stderr

    def test_empty_configuration_on_a_terminal(self, runner, manager, terminal) -> None:
        manager.state.clear()
        result = runner.invoke(main, ["ai", "model"])
        assert result.exit_code == 0
        assert EMPTY_MESSAGE in result.stdout and EMPTY_HINT in result.stdout


class TestModelDownload:
    def test_elapsed_time_while_downloading_then_actual_size(
        self, runner, manager, download_progress
    ) -> None:
        def download(model_id):
            download_progress.advance(65)
            manager.state[model_id] = model_info(
                model_id, description="Melody", expected=2.0, downloaded=True, cached=2.3
            )
            return True, f"Successfully downloaded '{model_id}'"

        manager.download_model.side_effect = download
        result = runner.invoke(main, ["ai", "model", "download", "musicgen-melody"])
        assert result.exit_code == 0, result.output
        shown = download_progress.stream.getvalue()
        assert "Downloading musicgen-melody" in shown and "1m 05s" in shown
        assert download_progress.exits == 1 and not download_progress.bars[0].visible
        assert result.stdout == (
            "Successfully downloaded 'musicgen-melody' (2.3 GB on disk, took 1m 05s)\n"
        )
        assert "Downloading musicgen-melody (org/musicgen-melody), ~2.0 GB est." in result.stderr
        assert "Tip: mc ai play -m musicgen-melody" in result.stderr

    def test_failure_exits_1_after_progress_is_erased(
        self, runner, manager, download_progress
    ) -> None:
        message = "Failed to download 'musicgen-melody'. Check your network connection."
        manager.download_model.return_value = (False, message)
        result = runner.invoke(main, ["ai", "model", "download", "musicgen-melody"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert message in result.stderr
        assert download_progress.exits == 1 and not download_progress.bars[0].visible

    def test_interrupt_erases_progress(self, runner, manager, download_progress) -> None:
        manager.download_model.side_effect = KeyboardInterrupt
        result = runner.invoke(main, ["ai", "model", "download", "musicgen-melody"])
        assert result.exit_code == 1
        assert download_progress.exits == 1 and not download_progress.bars[0].visible

    def test_remote_model_refused_before_any_progress(
        self, runner, manager, download_progress
    ) -> None:
        result = runner.invoke(main, ["ai", "model", "download", "ace-music-v1-flash"])
        assert result.exit_code == 1
        assert "is remote-managed; no local download is needed" in result.stderr
        assert result.stdout == ""
        assert download_progress.bars == []
        manager.download_model.assert_not_called()

    def test_disabled_model_is_invalid_input(self, runner, manager, download_progress) -> None:
        manager.validate_model.return_value = (False, "Model 'musicgen-large' is disabled")
        result = runner.invoke(main, ["ai", "model", "download", "musicgen-large"])
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "Error: Model 'musicgen-large' is disabled" in result.stderr
        assert download_progress.bars == []
        manager.download_model.assert_not_called()

    @pytest.mark.parametrize(
        "model_id,size",
        [("musicgen-small", "1.2 GB on disk"), ("musicgen-medium", "size on disk unknown")],
    )
    def test_already_downloaded_reports_the_actual_size(
        self, runner, manager, download_progress, model_id, size
    ) -> None:
        result = runner.invoke(main, ["ai", "model", "download", model_id])
        assert result.exit_code == 0
        assert result.stdout == f"Model '{model_id}' is already downloaded ({size})\n"
        assert download_progress.bars == []

    def test_hub_bars_are_quiet_on_a_terminal_and_restored(
        self, runner, manager, terminal, download_progress, hub_bars
    ) -> None:
        manager.download_model.side_effect = RuntimeError("boom")
        result = runner.invoke(main, ["ai", "model", "download", "musicgen-melody"])
        assert isinstance(result.exception, RuntimeError)
        assert hub_bars["calls"] == ["off", "on"] and hub_bars["disabled"] is False

    def test_hub_bars_left_off_when_already_off(
        self, runner, manager, terminal, download_progress, hub_bars
    ) -> None:
        hub_bars["disabled"] = True
        manager.download_model.return_value = (True, "Successfully downloaded 'musicgen-melody'")
        result = runner.invoke(main, ["ai", "model", "download", "musicgen-melody"])
        assert result.exit_code == 0, result.output
        assert hub_bars["calls"] == ["off"] and hub_bars["disabled"] is True

    def test_hub_bars_quiet_on_a_dumb_terminal(
        self, runner, manager, terminal, download_progress, hub_bars, monkeypatch
    ) -> None:
        monkeypatch.setenv("TERM", "dumb")  # no elapsed line, and no redrawn bars either
        manager.download_model.return_value = (True, "Successfully downloaded 'musicgen-melody'")
        result = runner.invoke(main, ["ai", "model", "download", "musicgen-melody"])
        assert result.exit_code == 0, result.output
        assert hub_bars["calls"] == ["off", "on"] and hub_bars["disabled"] is False

    def test_hub_bars_quiet_off_a_terminal(
        self, runner, manager, download_progress, hub_bars
    ) -> None:
        manager.download_model.return_value = (True, "Successfully downloaded 'musicgen-melody'")
        result = runner.invoke(main, ["ai", "model", "download", "musicgen-melody"])
        assert result.exit_code == 0, result.output
        assert hub_bars["calls"] == ["off", "on"] and hub_bars["disabled"] is False


class TestModelDelete:
    PROMPT = "Delete this model from cache? [y/N]"

    @pytest.mark.parametrize("answer", ["n\n", "\n"], ids=["declined", "default-no"])
    def test_cancel_keeps_the_model(self, runner, manager, answer) -> None:
        result = runner.invoke(main, ["ai", "model", "delete", "musicgen-small"], input=answer)
        assert result.exit_code == 0
        assert "Model: musicgen-small (1.2 GB on disk)" in result.stderr
        assert "Description: Fast music" in result.stderr
        assert "Warning: This is currently the default model!" in result.stderr
        assert self.PROMPT in result.stderr and "Cancelled." in result.stderr
        assert stdout_after_confirm(result.stdout, answer.strip()) == ""
        manager.delete_model.assert_not_called()

    def test_confirmed_delete_reports_freed_space(self, runner, manager) -> None:
        manager.delete_model.return_value = (True, "Deleted 'musicgen-medium' (freed 6.1 GB)", 1)
        result = runner.invoke(main, ["ai", "model", "delete", "musicgen-medium"], input="y\n")
        assert result.exit_code == 0, result.output
        assert "Model: musicgen-medium (size on disk unknown)" in result.stderr
        assert "default model" not in result.stderr
        assert stdout_after_confirm(result.stdout, "y") == (
            "Deleted 'musicgen-medium' (freed 6.1 GB)\n"
        )

    def test_failed_delete_exits_1(self, runner, manager) -> None:
        manager.delete_model.return_value = (False, "Failed to delete 'musicgen-medium'", 0)
        result = runner.invoke(main, ["ai", "model", "delete", "musicgen-medium"], input="y\n")
        assert result.exit_code == 1
        assert "Failed to delete 'musicgen-medium'" in result.stderr

    @pytest.mark.parametrize(
        "model_id,message",
        [
            ("ace-music-v1-flash", "there is no local cache to delete"),
            ("musicgen-melody", "Model 'musicgen-melody' is not downloaded."),
        ],
    )
    def test_refused_without_a_prompt(self, runner, manager, model_id, message) -> None:
        result = runner.invoke(main, ["ai", "model", "delete", model_id], input="y\n")
        assert result.exit_code == 1
        assert message in result.stderr and self.PROMPT not in result.stderr
        manager.delete_model.assert_not_called()

    def test_unknown_model_is_invalid_input(self, runner, manager) -> None:
        result = runner.invoke(main, ["ai", "model", "delete", "ghost"], input="y\n")
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "Error: Unknown model 'ghost'" in result.stderr
        assert "Available models: musicgen-small" in result.stderr
        assert self.PROMPT not in result.stderr
        manager.delete_model.assert_not_called()


class TestModelDefault:
    def test_change_names_the_previous_default_and_download_state(self, runner, manager) -> None:
        manager.set_default_model.return_value = (True, "Default model set to 'musicgen-melody'")
        result = runner.invoke(main, ["ai", "model", "default", "musicgen-melody"])
        assert result.exit_code == 0, result.output
        assert result.stdout == "Default model set to 'musicgen-melody' (was 'musicgen-small')\n"
        assert "'musicgen-melody' is not downloaded yet (~2.0 GB est.)" in result.stderr
        assert "Tip: mc ai model download musicgen-melody" in result.stderr

    @pytest.mark.parametrize("model_id", ["musicgen-small", "ace-music-v1-flash"])
    def test_ready_default_suggests_playing(self, runner, manager, model_id) -> None:
        manager.set_default_model.return_value = (True, f"Default model set to '{model_id}'")
        result = runner.invoke(main, ["ai", "model", "default", model_id])
        assert result.exit_code == 0, result.output
        if model_id == "musicgen-small":  # unchanged: nothing to compare with
            assert "(was" not in result.stdout
        assert "not downloaded" not in result.stderr
        assert "Tip: mc ai play" in result.stderr

    def test_terminal_shows_the_next_step_as_an_action(self, runner, manager, terminal) -> None:
        manager.set_default_model.return_value = (True, "Default model set to 'bark-small'")
        result = runner.invoke(main, ["ai", "model", "default", "bark-small"])
        assert result.exit_code == 0, result.output
        assert "mc ai play" in result.stdout and "Tip:" not in result.output

    @pytest.mark.parametrize(
        "model_id, message",
        [
            ("musicgen-large", "Model 'musicgen-large' is disabled"),
            ("ghost", "Unknown model: ghost"),
        ],
        ids=["disabled", "unknown"],
    )
    def test_rejected_default_is_invalid_input(self, runner, manager, model_id, message) -> None:
        manager.set_default_model.return_value = (False, message)
        result = runner.invoke(main, ["ai", "model", "default", model_id])
        assert result.exit_code == 2
        assert result.stdout == ""
        assert f"Error: {message}\nSee all models with: mc ai model" in result.stderr
