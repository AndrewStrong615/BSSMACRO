"""Keyboard and mouse output.

Roblox reads hardware scan codes, so on Windows we call ``SendInput`` with
``KEYEVENTF_SCANCODE`` directly through ctypes. On macOS (and Linux, for
development) we fall back to ``pynput``. ``FakeInput`` records every event so
tests can assert on exactly what the macro would press.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Iterable

log = logging.getLogger(__name__)

# Set 1 scan codes for the keys the macro uses.
SCANCODES: dict[str, int] = {
    "esc": 0x01, "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06,
    "6": 0x07, "7": 0x08, "8": 0x09, "9": 0x0A, "0": 0x0B, "backspace": 0x0E, "tab": 0x0F,
    "q": 0x10, "w": 0x11, "e": 0x12, "r": 0x13, "t": 0x14, "y": 0x15,
    "u": 0x16, "i": 0x17, "o": 0x18, "p": 0x19, "enter": 0x1C,
    "ctrl": 0x1D, "a": 0x1E, "s": 0x1F, "d": 0x20, "f": 0x21, "g": 0x22,
    "h": 0x23, "j": 0x24, "k": 0x25, "l": 0x26, "shift": 0x2A, "z": 0x2C,
    "x": 0x2D, "c": 0x2E, "v": 0x2F, "b": 0x30, "n": 0x31, "m": 0x32,
    ",": 0x33, ".": 0x34, "/": 0x35, "space": 0x39, "f1": 0x3B, "f2": 0x3C,
    "f3": 0x3D, "pageup": 0xE049, "pagedown": 0xE051, "left": 0xE04B,
    "right": 0xE04D, "up": 0xE048, "down": 0xE050,
}

# Keys that walk, jump or change the view.
MOVE_KEYS = frozenset({"w", "a", "s", "d", "space", "shift", "left", "right", "up", "down",
                       ",", ".", "pageup", "pagedown", "i", "o"})


class InputBackend:
    """Common interface. Subclasses implement the ``_raw_*`` methods."""

    def __init__(self, key_delay: float = 0.03):
        self.key_delay = key_delay
        self.held: set[str] = set()
        self.mouse_held = False
        self.moves = 0      # goes up whenever we may have moved or turned
        # During a pause: what's to be held after it. The pause comes from another thread than
        # the walking, which may have been about to press or let go of something.
        self._suspended: tuple[set[str], bool] | None = None
        self._lock = threading.RLock()

    # -------------------------------------------------------- keyboard
    def key_down(self, key: str) -> None:
        key = key.lower()
        with self._lock:
            if self._suspended is not None:
                self._suspended[0].add(key)
            elif key not in self.held:
                self._raw_key(key, True)
                self.held.add(key)
                self.moves += key in MOVE_KEYS

    def key_up(self, key: str) -> None:
        key = key.lower()
        with self._lock:
            if self._suspended is not None:
                self._suspended[0].discard(key)
            elif key in self.held:
                self._raw_key(key, False)
                self.held.discard(key)

    def press(self, key: str, hold: float | None = None) -> None:
        self._stroke(key, hold if hold is not None else self.key_delay)
        time.sleep(self.key_delay)

    def tap(self, key: str, times: int = 1) -> None:
        """Down and up ``times`` times with no pause, as Natro's Send does."""
        for _ in range(times):
            self._stroke(key)

    def _stroke(self, key: str, hold: float = 0.0) -> None:
        """Down and up. One that comes just as a pause begins still goes through: it
        holds nothing down, and nobody would press it again."""
        with self._lock:
            paused = self._suspended is not None
            if paused:
                self._raw_key(key.lower(), True)
                self.moves += key.lower() in MOVE_KEYS
            else:
                self.key_down(key)
        if hold:
            time.sleep(hold)
        if paused:
            self._raw_key(key.lower(), False)
        else:
            self.key_up(key)

    def keys_down(self, keys: Iterable[str]) -> None:
        for k in keys:
            self.key_down(k)

    def keys_up(self, keys: Iterable[str]) -> None:
        for k in keys:
            self.key_up(k)

    def release_all(self) -> None:
        with self._lock:
            if self._suspended is not None:
                self._suspended = (set(), False)
            for key in list(self.held):
                self._raw_key(key, False)
            self.held.clear()
            if self.mouse_held:
                self._raw_mouse(False)
                self.mouse_held = False

    def suspend(self) -> None:
        """Let go of everything for a pause, remembering what was held."""
        with self._lock:
            if self._suspended is not None:
                return
            held, mouse = set(self.held), self.mouse_held
            self.release_all()
            self.moves += 1     # the player may walk about during a pause
            self._suspended = (held, mouse)

    def restore(self) -> None:
        """After a pause, press again what :meth:`suspend` let go of, so a
        walk that was interrupted carries on moving."""
        with self._lock:
            if self._suspended is None:
                return
            held, mouse = self._suspended
            self._suspended = None
            self.keys_down(sorted(held))
            if mouse:
                self.mouse_down()

    # ----------------------------------------------------------- mouse
    def move_mouse(self, x: int, y: int) -> None:
        self._raw_move(int(x), int(y))

    def click(self, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None:
            self.move_mouse(x, y)
            time.sleep(self.key_delay)
        self._raw_mouse(True)
        time.sleep(self.key_delay)
        self._raw_mouse(False)

    def mouse_down(self) -> None:
        self._hold_mouse(True)

    def mouse_up(self) -> None:
        self._hold_mouse(False)

    def _hold_mouse(self, down: bool) -> None:
        with self._lock:
            if self._suspended is not None:
                self._suspended = (self._suspended[0], down)
            elif self.mouse_held != down:
                self._raw_mouse(down)
                self.mouse_held = down

    def scroll(self, clicks: int) -> None:
        self._raw_scroll(clicks)

    def drag_camera(self, dx: int, dy: int) -> None:
        """Turn the camera with the right mouse button held, from where the mouse is."""
        self._raw_mouse(True, right=True)
        try:
            time.sleep(0.1)
            self._raw_shove(dx, dy)
            time.sleep(0.1)
        finally:
            self._raw_mouse(False, right=True)
        self.moves += 1

    # -------------------------------------------------------- raw hooks
    def _raw_key(self, key: str, down: bool) -> None:
        raise NotImplementedError

    def _raw_move(self, x: int, y: int) -> None:
        raise NotImplementedError

    def _raw_mouse(self, down: bool, right: bool = False) -> None:
        raise NotImplementedError

    def _raw_shove(self, dx: int, dy: int) -> None:
        """Move the mouse by so much, which turns the camera while the right button is held."""
        raise NotImplementedError

    def _raw_scroll(self, clicks: int) -> None:
        raise NotImplementedError


class WindowsInput(InputBackend):
    """SendInput with scan codes, which Roblox accepts as real key presses."""

    def __init__(self, key_delay: float = 0.03):
        super().__init__(key_delay)
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32 = user32

        ULONG_PTR = ctypes.c_size_t

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ULONG_PTR)]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                        ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT),
                        ("pad", ctypes.c_byte * 32)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        self._KEYBDINPUT, self._MOUSEINPUT, self._INPUT = KEYBDINPUT, MOUSEINPUT, INPUT

    def _send(self, inp) -> None:
        self._user32.SendInput(1, self._ctypes.byref(inp), self._ctypes.sizeof(inp))

    def _raw_key(self, key: str, down: bool) -> None:
        code = SCANCODES.get(key)
        if code is None:
            log.warning("No scan code for key %r", key)
            return
        flags = 0x0008  # KEYEVENTF_SCANCODE
        if code > 0xFF:
            flags |= 0x0001  # KEYEVENTF_EXTENDEDKEY
            code &= 0xFF
        if not down:
            flags |= 0x0002  # KEYEVENTF_KEYUP
        inp = self._INPUT(type=1)
        inp.u.ki = self._KEYBDINPUT(0, code, flags, 0, 0)
        self._send(inp)

    def _raw_move(self, x: int, y: int) -> None:
        self._user32.SetCursorPos(x, y)
        # SetCursorPos alone doesn't reach Roblox: its menus only notice a
        # cursor that a mouse event moved, so clicks on them did nothing
        # (live, Dec 21: the quest book wouldn't open). Nudge it one pixel
        # and back with real move events, as Natro does.
        for dx in (1, -1):
            inp = self._INPUT(type=0)
            inp.u.mi = self._MOUSEINPUT(dx, 0, 0, 0x0001, 0, 0)
            self._send(inp)

    def _raw_mouse(self, down: bool, right: bool = False) -> None:
        flag = (0x0008 if down else 0x0010) if right else (0x0002 if down else 0x0004)
        inp = self._INPUT(type=0)
        inp.u.mi = self._MOUSEINPUT(0, 0, 0, flag, 0, 0)
        self._send(inp)

    def _raw_shove(self, dx: int, dy: int) -> None:
        inp = self._INPUT(type=0)
        inp.u.mi = self._MOUSEINPUT(dx, dy, 0, 0x0001, 0, 0)
        self._send(inp)

    def _raw_scroll(self, clicks: int) -> None:
        inp = self._INPUT(type=0)
        inp.u.mi = self._MOUSEINPUT(0, 0, clicks * 120 & 0xFFFFFFFF, 0x0800, 0, 0)
        self._send(inp)


class PynputInput(InputBackend):
    """Cross-platform fallback used on macOS."""

    def __init__(self, key_delay: float = 0.03):
        super().__init__(key_delay)
        from pynput import keyboard, mouse

        self._kb = keyboard.Controller()
        self._mouse = mouse.Controller()
        self._Key = keyboard.Key
        self._Button = mouse.Button
        self._special = {
            "esc": keyboard.Key.esc, "enter": keyboard.Key.enter,
            "space": keyboard.Key.space, "shift": keyboard.Key.shift,
            "ctrl": keyboard.Key.ctrl, "tab": keyboard.Key.tab,
            "backspace": keyboard.Key.backspace,
            "pageup": keyboard.Key.page_up, "pagedown": keyboard.Key.page_down,
            "left": keyboard.Key.left, "right": keyboard.Key.right,
            "up": keyboard.Key.up, "down": keyboard.Key.down,
            "f1": keyboard.Key.f1, "f2": keyboard.Key.f2, "f3": keyboard.Key.f3,
        }

    def _raw_key(self, key: str, down: bool) -> None:
        k = self._special.get(key, key)
        (self._kb.press if down else self._kb.release)(k)

    def _raw_move(self, x: int, y: int) -> None:
        self._mouse.position = (x, y)

    def _raw_mouse(self, down: bool, right: bool = False) -> None:
        button = self._Button.right if right else self._Button.left
        (self._mouse.press if down else self._mouse.release)(button)

    def _raw_shove(self, dx: int, dy: int) -> None:
        self._mouse.move(dx, dy)

    def _raw_scroll(self, clicks: int) -> None:
        self._mouse.scroll(0, clicks)


class FakeInput(InputBackend):
    """Records events instead of sending them. Used by tests and dry runs."""

    def __init__(self, key_delay: float = 0.0):
        super().__init__(key_delay)
        self.events: list[tuple] = []

    def _raw_key(self, key: str, down: bool) -> None:
        self.events.append(("key", key, down))

    def _raw_move(self, x: int, y: int) -> None:
        self.events.append(("move", x, y))

    def _raw_mouse(self, down: bool, right: bool = False) -> None:
        self.events.append(("right mouse" if right else "mouse", down))

    def _raw_shove(self, dx: int, dy: int) -> None:
        self.events.append(("shove", dx, dy))

    def _raw_scroll(self, clicks: int) -> None:
        self.events.append(("scroll", clicks))

    def pressed_keys(self) -> list[str]:
        return [e[1] for e in self.events if e[0] == "key" and e[2]]


def create_input(key_delay: float = 0.03, dry_run: bool = False) -> InputBackend:
    if dry_run:
        return FakeInput(key_delay)
    if sys.platform == "win32":
        return WindowsInput(key_delay)
    return PynputInput(key_delay)
