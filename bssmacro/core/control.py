"""Run control: start, pause and stop, shared by every long-running step.

All waiting goes through :meth:`Control.sleep` so that a pause or stop takes
effect within a fraction of a second, even in the middle of a long walk.
"""

from __future__ import annotations

import threading
import time


class StopRequested(Exception):
    """Raised inside the macro thread when the user presses stop."""


class Control:
    def __init__(self, clock=time.monotonic, sleeper=time.sleep):
        self._clock = clock
        self._sleeper = sleeper
        self._stop = threading.Event()
        self._running = threading.Event()
        self._running.set()
        self.on_pause = None   # callback(paused: bool), set by the engine
        self.waited = 0.0      # s in all that we stood waiting, paused or for Roblox's window

    # ------------------------------------------------------------- state
    def now(self) -> float:
        return self._clock()

    @property
    def real_time(self) -> bool:
        """False when a test or the simulator drives the clock."""
        return self._clock is time.monotonic

    def stop(self) -> None:
        self._stop.set()
        self._running.set()

    def reset(self) -> None:
        self._stop.clear()
        self._running.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    @property
    def paused(self) -> bool:
        return not self._running.is_set()

    def pause(self) -> None:
        self._running.clear()
        if self.on_pause:
            self.on_pause(True)

    def resume(self) -> None:
        self._running.set()
        if self.on_pause:
            self.on_pause(False)

    def toggle_pause(self) -> None:
        self.resume() if self.paused else self.pause()

    # ----------------------------------------------------------- waiting
    def check(self) -> None:
        """Block while paused and raise if stopped."""
        if self._stop.is_set():
            raise StopRequested
        if self._running.is_set():
            return
        since = self.now()
        while not self._running.is_set():
            self._running.wait(0.1)
            if self._stop.is_set():
                raise StopRequested
        self.waited += self.now() - since

    def sleep(self, seconds: float) -> None:
        """Sleep in small slices so pause and stop stay responsive.

        Paused time does not count toward ``seconds``.
        """
        remaining = max(0.0, seconds)
        while remaining > 0:
            self.check()
            step = min(0.05, remaining)
            before = self.now()
            self._sleeper(step)
            # A real sleep runs a little over, more so on a busy PC. Counted
            # slice by slice that made a cannon's glide longer than planned.
            remaining -= max(step, self.now() - before) if self.real_time else step
        self.check()
