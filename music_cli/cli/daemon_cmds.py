"""Daemon lifecycle control command."""

import os
import signal
import time

import click

from ..daemon import get_daemon_pid, is_daemon_running
from ..platform import is_windows
from . import runtime
from .app import main
from .common import supports_json


def _emit_daemon(record: dict, message: str) -> None:
    """Write a daemon result: a JSON object with --format json, else one line."""
    from .output import emit_json, is_json

    if is_json():
        emit_json(record)
    else:
        click.echo(message)


def _with_pid(message: str, pid: int | None, label: str = "PID") -> str:
    return f"{message} ({label}: {pid})" if pid else message


@supports_json
@main.command("daemon")
@click.argument("action", type=click.Choice(["start", "stop", "restart", "status"]))
def daemon_control(action):
    """Control the background daemon.

    \b
    Actions:
      start   - Start the daemon
      stop    - Stop the daemon
      restart - Restart the daemon
      status  - Check daemon status
    """
    # A just-spawned daemon's PID is not read back: it may not be written yet,
    # and get_daemon_pid()'s stale-file cleanup could race the new daemon's
    # startup. Those results report "pid": null.
    if action == "status":
        pid = get_daemon_pid()
        if pid:
            _emit_daemon(
                {"action": action, "result": "running", "pid": pid},
                _with_pid("Daemon is running", pid),
            )
        else:
            _emit_daemon(
                {"action": action, "result": "not_running", "pid": None}, "Daemon is not running"
            )

    elif action == "start":
        if is_daemon_running():
            pid = get_daemon_pid()
            record = {"action": action, "result": "already_running", "pid": pid}
            _emit_daemon(record, _with_pid("Daemon is already running", pid))
        else:
            runtime.start_daemon_background()
            record = {
                "action": action,
                "result": "started",
                "pid": None,
                "log": str(runtime._daemon_log_path()),
            }
            _emit_daemon(record, "Daemon started")

    elif action == "stop":
        pid = get_daemon_pid()
        if pid:
            _terminate_daemon(pid)
            _emit_daemon(
                {"action": action, "result": "stopped", "pid": pid},
                _with_pid("Daemon stopped", pid),
            )
        else:
            _emit_daemon(
                {"action": action, "result": "not_running", "pid": None}, "Daemon is not running"
            )

    elif action == "restart":
        pid = get_daemon_pid()
        if pid:
            _terminate_daemon(pid)
            time.sleep(0.5)
        runtime.start_daemon_background()
        record = {
            "action": action,
            "result": "restarted",
            "pid": None,
            "previous_pid": pid,
            "log": str(runtime._daemon_log_path()),
        }
        _emit_daemon(record, _with_pid("Daemon restarted", pid, "previous PID"))


def _terminate_daemon(pid: int) -> None:
    """Terminate the daemon process.

    Uses platform-appropriate method:
    - Unix: SIGTERM signal (allows graceful shutdown)
    - Windows: Send stop command via IPC, then terminate
    """
    if is_windows():
        # On Windows, try to send stop command via IPC for graceful shutdown
        # TerminateProcess doesn't give the daemon a chance to cleanup
        try:
            from ..client import DaemonClient

            client = DaemonClient()
            # Try to send stop command - this triggers graceful shutdown
            client.send_command("shutdown", timeout=2.0)
            # Wait a moment for cleanup
            time.sleep(0.3)
        except Exception:  # noqa: S110  # nosec B110
            pass  # If IPC fails, fall through to forceful termination

        # Force terminate if still running
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, OSError):
            pass  # Process already stopped
    else:
        # Unix: SIGTERM triggers graceful shutdown via signal handler
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, OSError):
            pass  # Process already stopped
