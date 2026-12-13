"""Side-effect-free commands on a real pseudo-terminal (#201).

CliRunner never gives a command a terminal, so the matrix fakes one. These
runs start "python -m music_cli" on a pty instead, proving that isatty, the
window size and the colour variables are detected for real. Only commands
that never reach the daemon or the network run here: --help and --version
are eager, and config, mood and radio list read local files only (the
once-per-session update check compares the config version and the bundled
station list on disk). HOME is a fresh temp dir.
"""

from __future__ import annotations

import os
import re
import select
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from rich.cells import cell_len

from music_cli import __version__

termios = pytest.importorskip("termios", reason="pseudo-terminals are POSIX-only")
fcntl = pytest.importorskip("fcntl", reason="pseudo-terminals are POSIX-only")

ESC = "\x1b"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
TIMEOUT = 30.0
VIEWS = [["config"], ["mood"], ["radio", "list"]]
MODULE = ("-m", "music_cli")
# The installed "mc" script names itself mc; "python -m" would put
# "python -m music_cli" on the usage line, wider than a 24-column help.
AS_MC = ("-c", "from music_cli.cli import main; main(prog_name='mc')")


def run_on_pty(
    args: list[str],
    home: Path,
    env: dict[str, str] | None = None,
    *,
    columns: int = 80,
    launcher: tuple[str, ...] = MODULE,
) -> tuple[str, str, int]:
    """Run mc on a pty *columns* wide; return its terminal output, stderr and exit code."""
    master, slave = os.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, columns, 0, 0))
    full_env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "PYTHONIOENCODING": "utf-8",
        "TERM": "xterm-256color",
        **(env or {}),
    }
    try:
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            [sys.executable, *launcher, *args],
            stdin=slave,
            stdout=slave,
            stderr=subprocess.PIPE,
            env=full_env,
            cwd=home,
        )
    finally:
        os.close(slave)
    chunks: list[bytes] = []
    try:
        while True:
            ready, _, _ = select.select([master], [], [], TIMEOUT)
            if not ready:
                proc.kill()
                raise AssertionError(f"mc {' '.join(args)} wrote nothing for {TIMEOUT}s")
            try:
                data = os.read(master, 65536)
            except OSError:  # EIO: every writer closed the terminal
                break
            if not data:
                break
            chunks.append(data)
        _, err = proc.communicate(timeout=TIMEOUT)
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    out = b"".join(chunks).decode("utf-8").replace("\r\n", "\n")
    return out, err.decode("utf-8"), proc.returncode


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / ".config").mkdir()
    return tmp_path


def widest(text: str) -> int:
    return max(cell_len(line) for line in ANSI.sub("", text).splitlines())


class TestTerminalDetection:
    @pytest.mark.parametrize("args", VIEWS, ids=" ".join)
    @pytest.mark.parametrize("columns", [40, 24])
    def test_window_size_sets_the_width(self, home, args, columns) -> None:
        out, err, code = run_on_pty(args, home, columns=columns)
        assert code == 0, err
        assert widest(out) <= columns
        assert "\t" not in out  # a terminal view, not the tab-separated pipe records

    def test_wider_window_gets_a_wider_view(self, home) -> None:
        narrow, _, _ = run_on_pty(["config"], home, columns=40)
        wide, _, _ = run_on_pty(["config"], home, columns=120)
        assert widest(narrow) <= 40 < widest(wide)

    @pytest.mark.parametrize("columns", [40, 24])
    def test_columns_overrides_the_window(self, home, columns) -> None:
        out, err, code = run_on_pty(["config"], home, {"COLUMNS": str(columns)}, columns=120)
        assert code == 0, err
        assert widest(out) <= columns

    def test_panel_frame_on_a_terminal(self, home) -> None:
        out, err, code = run_on_pty(["config"], home, columns=40)
        assert code == 0, err
        assert "╭" in out  # rounded top-left corner


class TestColourDetection:
    @pytest.mark.parametrize(
        "env",
        [
            {},
            {"COLORTERM": "truecolor"},
            {"FORCE_COLOR": "1"},
            {"TERM": "dumb", "FORCE_COLOR": "3"},
        ],
        ids=["256", "truecolor", "force-1", "force-beats-dumb"],
    )
    def test_colour_on_a_terminal(self, home, env) -> None:
        out, err, code = run_on_pty(["config"], home, env)
        assert code == 0, err
        assert ESC in out

    @pytest.mark.parametrize(
        "env",
        [{"TERM": "dumb"}, {"FORCE_COLOR": "0"}, {"NO_COLOR": "1"}],
        ids=["TERM=dumb", "force-0", "NO_COLOR"],
    )
    def test_no_colour_on_a_terminal(self, home, env) -> None:
        out, err, code = run_on_pty(["config"], home, env)
        assert code == 0, err
        assert ESC not in out
        assert "\t" not in out  # still the terminal view

    def test_no_color_flag_gives_ascii(self, home) -> None:
        out, err, code = run_on_pty(["--no-color", "config"], home, columns=40)
        assert code == 0, err
        assert ESC not in out
        assert out.isascii()


class TestEagerOptions:
    @pytest.mark.parametrize("columns", [40, 24])
    def test_help_fits_the_window(self, home, columns) -> None:
        out, err, code = run_on_pty(["--help"], home, columns=columns, launcher=AS_MC)
        assert code == 0, err
        assert out.startswith("Usage: mc ")
        assert widest(out) <= columns

    def test_version(self, home) -> None:
        out, err, code = run_on_pty(["--version"], home)
        assert code == 0, err
        assert __version__ in out
