"""Delayed, transient progress for slow operations on interactive stderr (#188).

Nothing is shown for operations that finish within the delay (two seconds by
default), nor on a pipe, a file or TERM=dumb, so machine output stays clean.
Once shown, the line reports the elapsed time and is erased when the block
exits, whether it succeeded, raised or was interrupted. It never writes to
stdout.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from types import TracebackType
from typing import Any, Protocol

from rich.console import Console
from rich.live import Live
from rich.text import Text

from music_cli.cli.render import literal
from music_cli.cli.style import make_console

PROGRESS_DELAY = 2.0


class _Timer(Protocol):
    def start(self) -> None: ...

    def cancel(self) -> None: ...


def _thread_timer(delay: float, callback: Callable[[], None]) -> _Timer:
    timer = threading.Timer(delay, callback)
    timer.daemon = True
    return timer


def format_elapsed(seconds: float) -> str:
    """Elapsed time as 5s, 1m 05s or 1h 02m 03s."""
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


class DelayedProgress:
    """Context manager showing "label  elapsed" after *delay* seconds.

    *clock* and *timer* are injectable so tests can drive time without
    sleeping; *timer(delay, callback)* returns an object with start/cancel.
    """

    def __init__(
        self,
        label: str,
        *,
        delay: float = PROGRESS_DELAY,
        console: Console | None = None,
        clock: Callable[[], float] = time.monotonic,
        timer: Callable[[float, Callable[[], None]], _Timer] = _thread_timer,
    ):
        self.label = label
        self.delay = delay
        self.console = console if console is not None else make_console(err=True)
        self._clock = clock
        self._timer_factory = timer
        self._timer: _Timer | None = None
        self._live: Live | None = None
        self._lock = threading.Lock()
        self._closed = False
        self._started = clock()

    @property
    def enabled(self) -> bool:
        """True only on a real interactive terminal."""
        caps = getattr(self.console, "caps", None)
        is_tty = caps.is_tty if caps is not None else self.console.is_terminal
        return bool(is_tty and self.console.is_terminal and not self.console.is_dumb_terminal)

    @property
    def visible(self) -> bool:
        return self._live is not None

    def elapsed(self) -> float:
        return self._clock() - self._started

    def update(self, label: str) -> None:
        """Change the label; a visible line picks it up on its next refresh."""
        self.label = label

    def show(self) -> None:
        """Display the line now; the timer calls this once the delay passes."""
        with self._lock:
            if self._closed or self._live is not None or not self.enabled:
                return
            self._live = Live(
                console=self.console,
                get_renderable=self._renderable,
                transient=True,
                refresh_per_second=4,
                redirect_stdout=False,
                redirect_stderr=False,
            )
            self._live.start()

    def _renderable(self) -> Text:
        line = literal(self.label)
        line.no_wrap = True
        line.overflow = "ellipsis"
        line.append("  ")
        line.append(format_elapsed(self.elapsed()), style="hint")
        return line

    def __enter__(self) -> DelayedProgress:
        self._started = self._clock()
        if self.enabled:
            if self.delay <= 0:
                self.show()
            else:
                self._timer = self._timer_factory(self.delay, self.show)
                self._timer.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> Any:
        with self._lock:
            self._closed = True
            if self._timer is not None:
                self._timer.cancel()
            live, self._live = self._live, None
        if live is not None:
            live.stop()
        return None
