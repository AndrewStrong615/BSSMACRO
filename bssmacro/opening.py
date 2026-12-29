"""The first moments: a picture on the screen at once, and one line in the log that says how
long opening took and where that time went.

On its own, so that it runs before anything else is loaded.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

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


# --------------------------------------------------- a picture to look at meanwhile
PICTURE = "opening.bmp"         # made by packaging/opening_picture.py
SIZE = 420, 230                 # of it
RUNNING = "HoneywiseMacro.running"      # as installed.MUTEX, which isn't loaded yet
_picture = None


def show_picture(folder: Path) -> None:
    """Have something on the screen at once. Windows draws it by itself, so it stays while
    everything else loads. Not while the program is open already: it may be playing, and
    nothing may come over the game."""
    global _picture
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    try:
        kernel32, user32 = ctypes.WinDLL("kernel32"), ctypes.WinDLL("user32")
        kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenMutexW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        already = kernel32.OpenMutexW(0x00100000, False, RUNNING)       # SYNCHRONIZE
        if already:
            kernel32.CloseHandle(already)
            return
        # The first window settles this for the whole program: the same as Qt asks for.
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        up = user32.GetDpiForSystem() / 96
        wide, high = (round(side * up) for side in SIZE)
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.LoadImageW.restype = wintypes.HANDLE
        image = user32.LoadImageW(None, str(folder / PICTURE), 0, wide, high, 0x10)   # from a file
        if not image:
            return
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            *[ctypes.c_int] * 4, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.CreateWindowExW.restype = wintypes.HWND
        # On top, but it takes no focus and has no place in the taskbar.
        window = user32.CreateWindowExW(
            0x08000088, "STATIC", "Honeywise Macro is opening", 0x8000000E,
            (user32.GetSystemMetrics(0) - wide) // 2, (user32.GetSystemMetrics(1) - high) // 2,
            wide, high, None, None, None, None)
        if not window:
            return
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_void_p]
        user32.SendMessageW(window, 0x0172, 0, image)       # STM_SETIMAGE
        user32.DisableProcessWindowsGhosting()              # or it's "not responding" after 5 s
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UpdateWindow.argtypes = user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.ShowWindow(window, 4)                        # SW_SHOWNOACTIVATE
        user32.UpdateWindow(window)
        _picture = window
        mark("picture")
    except (OSError, AttributeError):       # it opens without one too
        pass


def take_picture_away() -> None:
    global _picture
    if _picture:
        import ctypes
        ctypes.WinDLL("user32").DestroyWindow(ctypes.c_void_p(_picture))
        _picture = None
