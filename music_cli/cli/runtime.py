"""Runtime services shared by commands: daemon lifecycle and the composing line."""

import logging
import subprocess
import sys
import time
from pathlib import Path
from types import TracebackType
from typing import IO, Any

import click

from ..client import DaemonClient
from ..config import get_config
from ..daemon import is_daemon_running
from ..platform import get_path_provider, is_windows

logger = logging.getLogger(__name__)


COMPOSING_LABEL = "Composing AI music"


class ComposingAnimation:
    """The progress line for `mc play -m ai`, a DelayedProgress under its old name.

    It shows the label and the elapsed time on interactive stderr once the
    generation has run for two seconds, and nothing on a pipe, a file or
    TERM=dumb. Use it as a context manager so the line is erased however the
    block ends; start() and stop() remain for existing callers.
    """

    def __init__(self) -> None:
        from .progress import DelayedProgress  # keeps rich off the daemon-only paths

        self._progress = DelayedProgress(COMPOSING_LABEL)

    def start(self) -> None:
        self._progress.__enter__()

    def stop(self) -> None:
        self._progress.__exit__(None, None, None)

    def __enter__(self) -> "ComposingAnimation":
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._progress.__exit__(exc_type, exc, tb)


def ensure_daemon() -> DaemonClient:
    """Ensure daemon is running and return client."""
    if not is_daemon_running():
        from .style import get_caps

        if get_caps(err=True).is_tty:
            click.echo("Starting daemon...", err=True)
        start_daemon_background()
        # Wait a bit for daemon to start
        for _ in range(10):
            time.sleep(0.2)
            if is_daemon_running():
                break
        else:
            from .output import fail

            fail(
                "Failed to start daemon",
                f"Daemon startup log: {_daemon_log_path()}\n"
                "Fix the cause it reports, then retry or run: mc daemon start",
            )

    return DaemonClient()


def _daemon_log_path() -> Path:
    """Path where the spawned daemon's stderr (startup tracebacks) lands."""
    return get_path_provider().get_daemon_log_file(get_config().config_dir)


def start_daemon_background() -> None:
    """Start the daemon in background.

    Uses platform-appropriate process creation:
    - Linux/macOS: start_new_session=True
    - Windows: CREATE_NEW_PROCESS_GROUP flag

    The child's stderr is redirected to a log file under the config
    directory (daemon.log) so a startup failure leaves a readable traceback.
    """
    python = sys.executable
    cmd = [python, "-m", "music_cli.daemon"]

    # Redirect the child's stderr to the log file; fall back to DEVNULL if
    # the log file cannot be created (config dir missing, permissions, ...).
    # Line-buffered so a crash traceback reaches disk even if the child dies
    # without flushing.
    err_target: int | IO[Any] = subprocess.DEVNULL
    log_file = None
    try:
        log_path = _daemon_log_path()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_file = log_path.open("a", buffering=1)
        err_target = log_file
    except OSError as exc:
        logger.warning("Could not open daemon startup log: %s", exc)

    try:
        if is_windows():
            # Windows: Use CREATE_NEW_PROCESS_GROUP to detach from console
            # These are Windows API constants
            create_new_process_group = 0x00000200
            detached_process = 0x00000008
            subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=err_target,
                stdin=subprocess.DEVNULL,
                creationflags=create_new_process_group | detached_process,
            )
        else:
            # Unix: Use start_new_session to create a new session
            subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=err_target,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
    finally:
        if log_file is not None:
            # Safe to close: Popen dup'ed the fd into the child.
            log_file.close()
