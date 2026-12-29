"""How long opening the program takes, and where that time goes: one line in the log.

On its own, so that it can count from before anything else is loaded.
"""

from __future__ import annotations

import sys
import time

_marks: list[tuple[str, float]] = []


def _since_the_click() -> float:
    """Seconds since Windows started this program, so with what comes before Python."""
    if sys.platform != "win32":
        return 0.0
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    made, *others = (wintypes.FILETIME() for _ in range(4))
    if not kernel32.GetProcessTimes(kernel32.GetCurrentProcess(), *map(ctypes.byref, (made, *others))):
        return 0.0
    now = wintypes.FILETIME()
    kernel32.GetSystemTimeAsFileTime(ctypes.byref(now))
    return ((now.dwHighDateTime - made.dwHighDateTime) * 2 ** 32 + now.dwLowDateTime - made.dwLowDateTime) / 1e7


_begun = time.monotonic() - _since_the_click()


def mark(what: str) -> None:
    """``what`` is done now."""
    _marks.append((what, time.monotonic() - _begun))


def in_words() -> str:
    """Like "2.1 s: Python 0.4, settings 0.1, window 1.6"."""
    before, parts = 0.0, []
    for what, at in _marks:
        parts.append(f"{what} {at - before:.2f}")
        before = at
    return f"{before:.2f} s: {', '.join(parts)}"
