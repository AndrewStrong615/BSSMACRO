"""Finding the Roblox window and capturing it as an RGB numpy array."""

from __future__ import annotations

import logging
import sys
import threading
from dataclasses import dataclass

import numpy as np

try:
    import cv2  # type: ignore
except ImportError:  # pragma: no cover - optional
    cv2 = None

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    @property
    def center(self) -> tuple[int, int]:
        return self.left + self.width // 2, self.top + self.height // 2

    def to_screen(self, fx: float, fy: float) -> tuple[int, int]:
        """Convert a window fraction (0..1, 0..1) to screen pixels."""
        return self.left + int(fx * self.width), self.top + int(fy * self.height)


# --------------------------------------------------------------- windows
def _find_window_win32(title: str) -> tuple[Rect, int] | None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def enum(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if buf.value == title:
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(enum, 0)
    if not found:
        return None
    hwnd = found[0]
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return Rect(pt.x, pt.y, rect.right - rect.left, rect.bottom - rect.top), hwnd


def _activate_win32(hwnd: int) -> bool:
    """Bring Roblox to the front so it receives our key presses.

    Windows refuses SetForegroundWindow from a background app (for example
    right after you click Start in the macro window). Tapping Alt first is
    the standard way around that. Returns True if Roblox is in front.
    """
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    if user32.GetForegroundWindow() == hwnd:
        return True
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    VK_MENU, KEYUP = 0x12, 0x0002
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.keybd_event(VK_MENU, 0, KEYUP, 0)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    return user32.GetForegroundWindow() == hwnd


def _is_foreground_win32(hwnd: int) -> bool:
    import ctypes

    return ctypes.WinDLL("user32").GetForegroundWindow() == hwnd


# ------------------------------------------------------------------ mac
def _find_window_mac(title: str) -> Rect | None:
    try:
        import Quartz  # type: ignore
    except ImportError:
        return None
    windows = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
    for w in windows:
        if w.get("kCGWindowOwnerName") == title and w.get("kCGWindowLayer") == 0:
            b = w["kCGWindowBounds"]
            # Skip the title bar so fractions match the Windows client area.
            bar = 28
            return Rect(int(b["X"]), int(b["Y"]) + bar, int(b["Width"]),
                        int(b["Height"]) - bar)
    return None


def _activate_mac(title: str) -> None:
    import subprocess

    subprocess.run(["osascript", "-e", f'tell application "{title}" to activate'],
                   check=False, capture_output=True)


# --------------------------------------------------------------- screen
class Screen:
    """Grabs the Roblox client area. Falls back to the primary monitor."""

    def __init__(self, title: str = "Roblox", backend: str = "auto"):
        self.title = title
        self.backend = backend
        self._local = threading.local()   # mss handles only work on their own thread
        self._hwnd = None
        self.rect = Rect(0, 0, 1920, 1080)

    def locate(self) -> bool:
        """Refresh ``self.rect``. Returns False if Roblox is not open."""
        if sys.platform == "win32":
            res = _find_window_win32(self.title)
            if res:
                self.rect, self._hwnd = res
                return True
            return False
        if sys.platform == "darwin":
            rect = _find_window_mac(self.title)
            if rect:
                self.rect = rect
                return True
        # Unknown platform or no window API: use the whole primary monitor.
        self.rect = self._monitor_rect()
        return True

    def activate(self) -> bool:
        """Bring Roblox to the front. Returns False if that failed."""
        if sys.platform == "win32":
            if not self._hwnd and not self.locate():
                return False
            return _activate_win32(self._hwnd)
        if sys.platform == "darwin":
            _activate_mac(self.title)
        return True

    def is_foreground(self) -> bool:
        if sys.platform == "win32":
            return bool(self._hwnd) and _is_foreground_win32(self._hwnd)
        return True

    def _monitor_rect(self) -> Rect:
        try:
            m = self._get_mss().monitors[1]
            return Rect(m["left"], m["top"], m["width"], m["height"])
        except Exception:  # pragma: no cover - depends on the display
            return self.rect

    def _get_mss(self):
        # The Discord bot and the dashboard grab from their own threads, and
        # an mss instance can't be shared across threads on Windows.
        sct = getattr(self._local, "mss", None)
        if sct is None:
            import mss

            sct = self._local.mss = mss.mss()
        return sct

    def grab(self, rect: Rect | None = None) -> np.ndarray:
        """Return an HxWx3 uint8 RGB array of ``rect`` (default: window)."""
        r = rect or self.rect
        if self.backend in ("auto", "mss"):
            try:
                shot = self._get_mss().grab(
                    {"left": r.left, "top": r.top, "width": r.width, "height": r.height})
                arr = np.asarray(shot)          # BGRA
                if cv2 is not None:             # several times as quick as numpy
                    return cv2.cvtColor(arr, cv2.COLOR_BGRA2RGB)
                return arr[:, :, 2::-1].copy()
            except Exception as exc:
                if self.backend == "mss":
                    raise
                log.debug("mss failed (%s), falling back to PIL", exc)
        from PIL import ImageGrab

        img = ImageGrab.grab(bbox=(r.left, r.top, r.left + r.width, r.top + r.height))
        return np.asarray(img.convert("RGB"))


class FakeScreen(Screen):
    """Serves frames from a callable, for tests and offline debugging."""

    def __init__(self, frame_fn, size=(1280, 720)):
        super().__init__()
        self.rect = Rect(0, 0, size[0], size[1])
        self.frame_fn = frame_fn

    def locate(self) -> bool:
        return True

    def activate(self) -> bool:
        return True

    def is_foreground(self) -> bool:
        return True

    def grab(self, rect: Rect | None = None) -> np.ndarray:
        frame = self.frame_fn()
        if rect is None:
            return frame
        x0, y0 = rect.left - self.rect.left, rect.top - self.rect.top
        return frame[y0:y0 + rect.height, x0:x0 + rect.width]
