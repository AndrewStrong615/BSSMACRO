"""Finding the Roblox window and capturing it as an RGB numpy array."""

from __future__ import annotations

import importlib
import logging
import queue
import sys
import threading
from dataclasses import dataclass

import numpy as np

from . import layout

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
# The game's own program, and the one round it when it's from the Microsoft Store.
PROGRAMS = ("robloxplayerbeta.exe", "applicationframehost.exe")


def _real_pixels() -> None:
    """Have Windows tell us sizes in the screen's own pixels at any display scale. The
    window's toolkit does it too, but there isn't always a window."""
    import ctypes

    try:
        user32 = ctypes.WinDLL("user32")
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))     # each screen's own
    except (OSError, AttributeError):
        pass


def _program(hwnd: int) -> str:
    """The name of the program a window belongs to, like robloxplayerbeta.exe."""
    import ctypes
    from ctypes import wintypes

    pid = wintypes.DWORD()
    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    process = kernel32.OpenProcess(0x1000, False, pid.value)    # QUERY_LIMITED_INFORMATION
    if not process:
        return ""
    try:
        size = wintypes.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
            return ""
        return path.value.rsplit("\\", 1)[-1].lower()
    finally:
        kernel32.CloseHandle(process)


def pick_window(found: list[tuple[int, str]]) -> int | None:
    """Of the windows with the right title, each with its program, the game's. A folder
    called Roblox has that title too."""
    for program in PROGRAMS:
        for hwnd, name in found:
            if name == program:
                return hwnd
    return next((hwnd for hwnd, name in found if name != "explorer.exe"), None)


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
        return True

    user32.EnumWindows(enum, 0)
    hwnd = pick_window([(h, _program(h)) for h in found])
    if hwnd is None:
        return None
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return Rect(pt.x, pt.y, rect.right - rect.left, rect.bottom - rect.top), hwnd


def _scale_win32(hwnd: int | None) -> int:
    """The display scale in percent of the screen a window is on, or of the first one."""
    import ctypes
    from ctypes import wintypes

    try:
        user32, shcore = ctypes.WinDLL("user32"), ctypes.WinDLL("shcore")
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        shcore.GetDpiForMonitor.argtypes = [wintypes.HMONITOR, ctypes.c_int,
                                            ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT)]
        x, y = wintypes.UINT(), wintypes.UINT()
        if shcore.GetDpiForMonitor(user32.MonitorFromWindow(hwnd, 1), 0,
                                   ctypes.byref(x), ctypes.byref(y)) == 0:
            return round(x.value * 100 / 96)
    except (OSError, AttributeError):
        pass
    return 100


def bring_forward(hwnd: int) -> bool:
    """Bring a window to the front: Roblox so it receives our key presses.

    Windows refuses SetForegroundWindow from a background app (for example
    right after you click Start in the macro window). Tapping Alt first is
    the standard way around that. Returns True if it's in front.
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
        self._grabber: _Grabber | None = None
        self._grabber_lock = threading.Lock()
        self._hwnd = None
        self.minimized = False
        self.rect = Rect(0, 0, 1920, 1080)
        if sys.platform == "win32":
            _real_pixels()

    def locate(self) -> bool:
        """Refresh ``self.rect``. Returns False if Roblox is not open."""
        if sys.platform == "win32":
            res = _find_window_win32(self.title)
            if res:
                rect, self._hwnd = res
                self.minimized = not (rect.width and rect.height)     # it has no size then
                if not self.minimized:
                    self.rect = rect
                    layout.set_window(rect.height)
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
            return bring_forward(self._hwnd)
        if sys.platform == "darwin":
            _activate_mac(self.title)
        return True

    def is_foreground(self) -> bool:
        if sys.platform == "win32":
            return bool(self._hwnd) and _is_foreground_win32(self._hwnd)
        return True

    def scale(self) -> int:
        """Windows' display scale in percent, on the screen Roblox is on."""
        return _scale_win32(self._hwnd) if sys.platform == "win32" else 100

    def on_screen(self) -> float:
        """The share of the game's window that is on a monitor. The rest can't be seen."""
        try:
            monitors = self._call(lambda sct: [dict(m) for m in sct.monitors[1:]])
        except Exception as exc:  # noqa: BLE001 - depends on the display
            log.debug("Can't tell where the monitors are: %s", exc)
            return 1.0
        r, seen = self.rect, 0
        for m in monitors:
            wide = min(r.left + r.width, m["left"] + m["width"]) - max(r.left, m["left"])
            high = min(r.top + r.height, m["top"] + m["height"]) - max(r.top, m["top"])
            seen += max(0, wide) * max(0, high)
        return min(1.0, seen / max(1, r.width * r.height)) if monitors else 1.0

    def _monitor_rect(self) -> Rect:
        try:
            m = self._call(lambda sct: sct.monitors[1])
            return Rect(m["left"], m["top"], m["width"], m["height"])
        except Exception:  # pragma: no cover - depends on the display
            return self.rect

    def _call(self, fn):
        """Run ``fn(mss)`` on the one thread that owns the screen grabber.

        The gatherer looks from a thread of its own, and the Discord bot and
        the dashboard grab from theirs. Each thread used to open its own mss
        handle and never close it; live (Dec 22, a 17-field round) grabs on
        the gatherer's look thread began failing after about half an hour
        ("screen grab failed", 8 a second) while the main thread's kept
        working. One long-lived grabber thread serves every caller instead.
        """
        with self._grabber_lock:
            if self._grabber is None or not self._grabber.is_alive():
                self._grabber = _Grabber()
                self._grabber.start()
            grabber = self._grabber
        return grabber.call(fn)

    def grab(self, rect: Rect | None = None) -> np.ndarray:
        """Return an HxWx3 uint8 RGB array of ``rect`` (default: window)."""
        r = rect or self.rect
        box = {"left": r.left, "top": r.top, "width": r.width, "height": r.height}
        if self.backend in ("auto", "mss"):
            try:
                shot = self._call(lambda sct: np.array(sct.grab(box)))
                return shot[:, :, 2::-1].copy()   # BGRA -> RGB
            except Exception as exc:
                if self.backend == "mss":
                    raise
                log.debug("mss failed (%s), falling back to PIL", exc)
        from PIL import ImageGrab

        img = ImageGrab.grab(bbox=(r.left, r.top, r.left + r.width, r.top + r.height))
        return np.asarray(img.convert("RGB"))


def _plain_copies() -> None:
    """Copy the screen as Natro does, with a plain BitBlt.

    mss also asks for layered windows (CAPTUREBLT). That makes the mouse flicker
    and can hold the picture up; what we look at is in the plain copy too.
    """
    for name in ("mss.windows", "mss.windows.gdi"):     # mss 9, mss 10
        module = sys.modules.get(name)
        if module is None and sys.platform == "win32":
            try:
                module = importlib.import_module(name)
            except ImportError:
                continue
        if hasattr(module, "CAPTUREBLT"):
            module.CAPTUREBLT = 0


class _Grabber(threading.Thread):
    """Owns the only mss handle; runs grab requests from any thread in turn.

    An mss handle only works on the thread that opened it. After a failed
    grab the handle is closed and opened afresh for the next request.
    """

    TIMEOUT = 10.0

    def __init__(self):
        super().__init__(name="screen-grabber", daemon=True)
        self.jobs: queue.Queue = queue.Queue()
        self.sct = None

    def call(self, fn):
        done = threading.Event()
        box: dict = {}
        self.jobs.put((fn, done, box))
        if not done.wait(self.TIMEOUT):
            raise OSError("screen grab timed out")
        if "error" in box:
            raise box["error"]
        return box["value"]

    def run(self) -> None:
        while True:
            fn, done, box = self.jobs.get()
            try:
                if self.sct is None:
                    import mss

                    _plain_copies()
                    self.sct = mss.mss()
                box["value"] = fn(self.sct)
            except BaseException as exc:  # noqa: BLE001 - handed to the caller
                box["error"] = exc
                self._reopen()
            finally:
                done.set()

    def _reopen(self) -> None:
        try:
            if self.sct is not None:
                self.sct.close()
        except Exception:  # noqa: BLE001
            pass
        self.sct = None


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
