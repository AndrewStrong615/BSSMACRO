"""A little more of the PC's time while a walk is timed.

Natro Macro plays every walk in a process of its own, set to "above normal", so
other programs can't hold it up between two keys. Ours walks in the one process
it has, so it asks for the same while a route plays or it gathers (Natro walks its
patterns in the field that way too) and gives it back after.
"""

from __future__ import annotations

import logging
import sys
from contextlib import contextmanager

log = logging.getLogger(__name__)

ABOVE_NORMAL = 0x00008000


def _set(priority: int | None) -> int | None:
    """Give this process ``priority`` (None: leave it); what it had before."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
    kernel32.GetPriorityClass.restype = wintypes.DWORD
    kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    me = kernel32.GetCurrentProcess()
    before = kernel32.GetPriorityClass(me)
    if priority and priority != before and not kernel32.SetPriorityClass(me, priority):
        log.debug("Windows didn't change our priority (error %d).", ctypes.get_last_error())
    return before or None


@contextmanager
def above_normal():
    before = _set(ABOVE_NORMAL)
    try:
        yield
    finally:
        _set(before)
