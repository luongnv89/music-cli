"""`mc history` and `mc yt` replay lists (#194).

Rendering is checked through render_text() with explicit capabilities, so
it never depends on the terminal the suite runs in. CLI tests mock the
daemon client: CliRunner's stdout is a pipe, so it gets plain records, and
a terminal is simulated by patching the style module's capabilities.
"""

from __future__ import annotations

import json
import sys
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner
from rich.cells import cell_len

import music_cli.cli.style as style_mod
from music_cli.cli import main
from music_cli.cli.history import build_history_list, format_played, history_record
from music_cli.cli.render import render_text
from music_cli.cli.style import ColorTier, TerminalCaps, console_for_caps
from music_cli.cli.youtube import (
    build_youtube_list,
    cache_label,
    format_duration,
    youtube_record,
)
from music_cli.client import PlayRequest

WIDTHS = [120, 80, 60, 40, 24]
LONG_TITLE = (
    "An extremely long track title that keeps going well past the width of any "
    "narrow terminal window 東京 Lo-Fi Session Number Forty-Two"
)
LONG_SOURCE = "/home/listener/Music/Some Artist/Some Album (Deluxe Edition)/01 - Opening.flac"

HISTORY = [
    {
        "index": 1,
        "timestamp": "2026-12-12T15:24:57.123456",
        "source": LONG_SOURCE,
        "source_type": "local",
        "title": LONG_TITLE,
        "artist": "Some Artist",
        "mood": None,
        "context": "morning",
    },
    {
        "index": 2,
        "timestamp": None,
        "source": "https://ice1.somafm.com/groovesalad-128-mp3",
        "source_type": "radio",
        "title": None,
        "artist": None,
        "mood": "focus",
        "context": None,
    },
]

TRACKS = [
    {
        "index": 1,
        "video_id": "abc",
        "url": "https://youtube.com/watch?v=abc",
        "title": LONG_TITLE,
        "artist": "Uploader",
        "duration": 4500,
        "timestamp": "2026-12-11T08:05:00",
        "file_exists": True,
        "file_size_mb": 3.5,
    },
    {
        "index": 2,
        "video_id": "def",
        "url": "https://youtube.com/watch?v=def",
        "title": "Short one",
        "artist": None,
        "duration": None,
        "timestamp": None,
        "file_exists": False,
        "file_size_mb": 0,
    },
    # The shape older mocks and entries use: no timestamp, artist or size.
    {"index": 3, "title": "Zero", "url": "https://youtu.be/z", "duration": 0, "file_exists": True},
]
STATS = {"count": 3, "total_size_mb": 3.5, "max_size_gb": 2.0, "usage_percent": 0.17}


def caps(width: int) -> TerminalCaps:
    return TerminalCaps(ColorTier.MONO, unicode=True, width=width, is_tty=True)


def squash(text: str) -> str:
    return "".join(text.split())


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
    head = next((n for n, line in enumerate(lines) if line.startswith("#  Title")), None)
    if head is None:
        return squash(out)
    names = lines[head].split()
    starts = [lines[head].index(name) for name in names]  # headers are ASCII
    i = names.index(header)
    end = starts[i + 1] if i + 1 < len(starts) else None
    parts = []
    for line in lines[head + 1 :]:
        if not line.strip() or line.startswith("Hidden at this width"):
            break
        parts.append(_cell_slice(line, starts[i], end))
    return squash("".join(parts))


def stdout_after_confirm(stdout: str, typed: str) -> str:
    """Drop the Windows-only echo of a typed confirm answer from stdout.

    On Windows, click's _readline_prompt hands the prompt's last character to
    the input function without redirecting stdout to stderr, so CliRunner
    writes " <typed>\n" to stdout even for click.confirm(err=True). Only that
    exact prefix is removed, and only on Windows; everything else must match.
    """
    echo = f" {typed}\n"
    if sys.platform == "win32" and stdout.startswith(echo):
        return stdout[len(echo) :]
    return stdout


def assert_fits(text: str, width: int) -> None:
    for line in text.splitlines():
        assert cell_len(line) <= width, f"{line!r} is wider than {width}"


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def client() -> MagicMock:
    mock = MagicMock()
    mock.list_history.return_value = HISTORY
    mock.youtube_cached.return_value = {"tracks": TRACKS, "stats": STATS}
    mock.youtube_remove.return_value = {"title": "Short one"}
    mock.youtube_clear.return_value = {"removed_count": 3}
    mock.play.return_value = {"status": "playing", "track": {"title": LONG_TITLE}}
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


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("seconds", "shown"),
    [
        (None, "unknown"),
        ("3:00", "unknown"),
        (True, "unknown"),
        (float("nan"), "unknown"),
        (-5, "unknown"),
        (10**400, "unknown"),
        (0, "0:00"),
        (59, "0:59"),
        (180, "3:00"),
        (3599, "59:59"),
        (3600, "1:00:00"),
        (4500, "1:15:00"),
        (3725.7, "1:02:05"),
        (36000, "10:00:00"),
    ],
)
def test_format_duration(seconds, shown) -> None:
    assert format_duration(seconds) == shown


def test_cache_label_is_explicit() -> None:
    assert cache_label({"file_exists": True, "file_size_mb": 3.5}) == "cached (3.5 MB)"
    assert cache_label({"file_exists": True}) == "cached"
    assert cache_label({"file_exists": False, "file_size_mb": 0}) == "not cached (will stream)"
    assert cache_label({}) == "not cached (will stream)"


@pytest.mark.parametrize(
    ("timestamp", "shown"),
    [
        ("2026-12-12T15:24:57.123456", "2026-12-12 15:24"),
        ("2026-12-12T15:24:57+05:00", "2026-12-12 15:24"),  # as recorded, never shifted
        (None, "unknown"),
        ("", "unknown"),
        ("yesterday", "yesterday"),
    ],
)
def test_format_played(timestamp, shown) -> None:
    assert format_played(timestamp) == shown


def test_records_tolerate_missing_keys() -> None:
    assert history_record({})["timestamp"] is None
    record = youtube_record(TRACKS[2])
    assert record["duration"] == 0  # a real duration, not unknown
    assert record["timestamp"] is None and record["artist"] is None
    assert record["file_size_mb"] is None and record["file_exists"] is True
    assert youtube_record({"duration": float("inf")})["duration"] is None


# ---------------------------------------------------------------------------
# Terminal rendering
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("width", WIDTHS)
def test_history_table_keeps_every_required_field(width: int) -> None:
    records = [history_record(entry) for entry in HISTORY]
    out = render_text(build_history_list(records), caps(width))
    assert_fits(out, width)
    titles = column(out, "Title")
    assert squash(LONG_TITLE) in titles
    assert "https://ice1.somafm.com/groovesalad-128-mp3" in titles  # untitled: full source
    assert squash(LONG_SOURCE) in column(out, "Source")
    played = column(out, "Played")
    assert "2026-12-1215:24" in played
    assert "unknown" in played  # missing timestamp
    for line in out.splitlines():
        if line.lstrip().startswith("Hidden at this width"):
            assert "Source" not in line and "Played" not in line


@pytest.mark.parametrize("width", WIDTHS)
def test_youtube_table_keeps_every_required_field(width: int) -> None:
    records = [youtube_record(track) for track in TRACKS]
    out = render_text(build_youtube_list(records, STATS), caps(width))
    assert_fits(out, width)
    assert squash(LONG_TITLE) in column(out, "Title")
    durations = column(out, "Duration")
    assert "1:15:00" in durations
    assert "0:00" in durations
    assert "unknown" in durations  # missing duration
    cache = column(out, "Cache")
    assert "cached(3.5MB)" in cache
    assert "notcached(willstream)" in cache
    for line in out.splitlines():
        if line.lstrip().startswith("Hidden at this width"):
            for header in ("Duration", "Cache", "Title"):
                assert header not in line
    assert "Total: 3 track(s)" in out


def test_long_title_at_80_columns_hides_nothing_required() -> None:
    out = render_text(build_history_list([history_record(HISTORY[0])]), caps(80))
    assert "Source" in out and "Played" in out


@pytest.mark.parametrize(
    ("builder", "message", "action"),
    [
        (build_history_list, "No playback history yet.", "mc play"),
        (build_youtube_list, "No YouTube history yet.", "mc play 'https://youtube.com"),
    ],
)
def test_empty_states_suggest_a_next_step(builder, message, action) -> None:
    out = render_text(builder([]), caps(80))
    assert message in out
    assert action in out


# ---------------------------------------------------------------------------
# mc history
# ---------------------------------------------------------------------------


class TestHistoryCommand:
    @pytest.mark.parametrize("args", [["history"], ["h"], ["history", "list"]])
    def test_json_records(self, runner, client, args) -> None:
        result = runner.invoke(main, ["--format", "json", *args])
        assert result.exit_code == 0, result.output
        records = json.loads(result.stdout)
        assert [r["index"] for r in records] == [1, 2]
        assert records[0]["title"] == LONG_TITLE
        assert records[0]["source"] == LONG_SOURCE
        assert records[0]["timestamp"] == "2026-12-12T15:24:57.123456"
        assert records[1]["timestamp"] is None
        assert result.stderr == ""

    def test_limit_passed_through(self, runner, client) -> None:
        runner.invoke(main, ["history", "list", "-n", "5"])
        client.list_history.assert_called_once_with(limit=5)

    def test_pipe_gets_one_full_record_per_entry(self, runner, client) -> None:
        result = runner.invoke(main, ["history"])
        assert result.exit_code == 0
        lines = result.stdout.splitlines()
        assert len(lines) == 2
        fields = lines[0].split("\t")
        assert fields[:4] == ["1", LONG_TITLE, "Some Artist", LONG_SOURCE]
        assert "Replay with" not in result.stdout

    @pytest.mark.parametrize("fmt", ["text", "json"])
    def test_empty_history(self, runner, client, fmt) -> None:
        client.list_history.return_value = []
        result = runner.invoke(main, ["--format", fmt, "history"])
        assert result.exit_code == 0
        if fmt == "json":
            assert result.stdout == "[]\n"
            assert result.stderr == ""
        else:
            assert result.stdout == ""
            assert "No playback history yet." in result.stderr
            assert "mc play" in result.stderr

    def test_terminal_table(self, runner, client, terminal) -> None:
        result = runner.invoke(main, ["history"])
        assert result.exit_code == 0
        assert squash(LONG_TITLE) in column(result.stdout, "Title")
        assert "mc history play <number>" in result.stdout

    def test_terminal_empty_state(self, runner, client, terminal) -> None:
        client.list_history.return_value = []
        result = runner.invoke(main, ["history"])
        assert "No playback history yet." in result.stdout
        assert "mc radio list" in result.stdout

    def test_replay_selection(self, runner, client) -> None:
        result = runner.invoke(main, ["history", "play", "2"])
        assert result.exit_code == 0
        client.play.assert_called_once_with(PlayRequest(mode="history", index=2))
        assert f"Replaying: {LONG_TITLE}" in result.stdout

    def test_replay_untitled_shows_source(self, runner, client) -> None:
        client.play.return_value = {"track": {"title": None, "source": LONG_SOURCE}}
        result = runner.invoke(main, ["history", "play", "1"])
        assert f"Replaying: {LONG_SOURCE}" in result.stdout

    def test_replay_missing_file_fails(self, runner, client) -> None:
        client.play.return_value = {"error": "Could not find track to play"}
        result = runner.invoke(main, ["history", "play", "1"])
        assert result.exit_code == 1
        assert result.stdout == ""
        assert "Could not find track to play" in result.stderr


# ---------------------------------------------------------------------------
# mc yt
# ---------------------------------------------------------------------------


class TestYoutubeCommand:
    @pytest.mark.parametrize("args", [["yt"], ["yt", "list"], ["youtube", "cached"]])
    def test_json_records(self, runner, client, args) -> None:
        result = runner.invoke(main, ["--format", "json", *args])
        assert result.exit_code == 0, result.output
        records = json.loads(result.stdout)
        assert [r["index"] for r in records] == [1, 2, 3]
        assert records[0]["title"] == LONG_TITLE
        assert records[0]["duration"] == 4500
        assert records[1]["duration"] is None
        assert records[2]["duration"] == 0
        assert [r["file_exists"] for r in records] == [True, False, True]

    def test_pipe_records(self, runner, client) -> None:
        result = runner.invoke(main, ["yt"])
        assert result.exit_code == 0
        lines = result.stdout.splitlines()
        assert len(lines) == 3
        assert lines[0].split("\t")[:5] == ["1", LONG_TITLE, "Uploader", "4500", "true"]
        assert lines[1].split("\t")[3:5] == ["", "false"]
        assert "Total" not in result.stdout

    @pytest.mark.parametrize("fmt", ["text", "json"])
    def test_empty_list(self, runner, client, fmt) -> None:
        client.youtube_cached.return_value = {"tracks": [], "stats": {"count": 0}}
        result = runner.invoke(main, ["--format", fmt, "yt"])
        assert result.exit_code == 0
        if fmt == "json":
            assert result.stdout == "[]\n"
        else:
            assert result.stdout == ""
            assert "No YouTube history yet." in result.stderr
            assert "mc play 'https://youtube.com/watch?v=...'" in result.stderr

    def test_terminal_table(self, runner, client, terminal) -> None:
        result = runner.invoke(main, ["yt"])
        assert result.exit_code == 0
        assert squash(LONG_TITLE) in column(result.stdout, "Title")
        assert "notcached(willstream)" in column(result.stdout, "Cache")
        assert "Total: 3 track(s), cache 3.5 MB of 2 GB (0%)" in result.stdout

    def test_daemon_error(self, runner, client) -> None:
        client.youtube_cached.return_value = {"error": "boom"}
        result = runner.invoke(main, ["yt"])
        assert result.exit_code == 1
        assert "Error: boom" in result.stderr

    def test_play_selection(self, runner, client) -> None:
        client.youtube_play.return_value = {"track": {"title": "Short one"}}
        result = runner.invoke(main, ["yt", "play", "2"])
        assert result.exit_code == 0
        client.youtube_play.assert_called_once_with(2)
        assert "Playing: Short one" in result.stdout

    def test_remove_cancelled(self, runner, client) -> None:
        result = runner.invoke(main, ["yt", "remove", "2"], input="n\n")
        assert result.exit_code == 0
        assert stdout_after_confirm(result.stdout, "n") == ""
        assert "Track #2: Short one" in result.stderr
        assert "Remove this entry? [y/N]" in result.stderr
        assert "Cancelled." in result.stderr
        client.youtube_remove.assert_not_called()

    def test_remove_default_is_no(self, runner, client) -> None:
        result = runner.invoke(main, ["yt", "remove", "2"], input="\n")
        assert "Cancelled." in result.stderr
        client.youtube_remove.assert_not_called()

    def test_remove_confirmed(self, runner, client) -> None:
        result = runner.invoke(main, ["yt", "remove", "2"], input="y\n")
        assert result.exit_code == 0
        client.youtube_remove.assert_called_once_with(2)
        assert stdout_after_confirm(result.stdout, "y") == "Removed: Short one\n"

    def test_remove_invalid_number_is_actionable(self, runner, client) -> None:
        result = runner.invoke(main, ["yt", "remove", "9"])
        assert result.exit_code == 2
        assert result.stdout == ""
        assert "Error: Invalid number. Choose between 1 and 3." in result.stderr
        assert "mc yt list" in result.stderr

    def test_remove_from_empty_history(self, runner, client) -> None:
        client.youtube_cached.return_value = {"tracks": [], "stats": {"count": 0}}
        result = runner.invoke(main, ["yt", "remove", "1"])
        assert result.exit_code == 1
        assert "No YouTube history to remove." in result.stderr

    def test_clear_cancelled(self, runner, client) -> None:
        result = runner.invoke(main, ["yt", "clear"], input="n\n")
        assert result.exit_code == 0
        assert stdout_after_confirm(result.stdout, "n") == ""
        assert "This will remove 3 YouTube history entry(s)." in result.stderr
        assert "Clear entire YouTube history? [y/N]" in result.stderr
        assert "Cancelled." in result.stderr
        client.youtube_clear.assert_not_called()

    def test_clear_confirmed(self, runner, client) -> None:
        result = runner.invoke(main, ["yt", "clear"], input="y\n")
        assert result.exit_code == 0
        assert stdout_after_confirm(result.stdout, "y") == "Cleared 3 entry(s).\n"

    def test_clear_empty(self, runner, client) -> None:
        client.youtube_cached.return_value = {"tracks": [], "stats": {"count": 0}}
        result = runner.invoke(main, ["yt", "clear"])
        assert result.exit_code == 0
        assert "History is already empty." in result.stdout
        client.youtube_clear.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [["history", "play", "1"], ["yt", "play", "1"], ["yt", "remove", "1"], ["yt", "clear"]],
    ids=" ".join,
)
def test_actions_stay_text_only(runner, client, args) -> None:
    result = runner.invoke(main, ["--format", "json", *args], input="y\n")
    assert result.exit_code == 2
    assert result.stdout == ""
    client.play.assert_not_called()
    client.youtube_remove.assert_not_called()
    client.youtube_clear.assert_not_called()
