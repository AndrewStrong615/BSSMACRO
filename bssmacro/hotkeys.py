"""Global start / pause / stop hotkeys (F1, F2, F3 by default)."""

from __future__ import annotations

import logging
from typing import Callable

log = logging.getLogger(__name__)


def _fmt(key: str) -> str:
    key = key.strip().lower()
    return f"<{key}>" if len(key) > 1 else key


def start_hotkeys(start: str, pause: str, stop: str,
                  on_start: Callable[[], None], on_pause: Callable[[], None],
                  on_stop: Callable[[], None]):
    """Start a background listener. Returns it (call ``.stop()`` to end)."""
    try:
        from pynput import keyboard
    except Exception as exc:  # pragma: no cover - depends on the desktop
        log.warning("Hotkeys unavailable: %s", exc)
        return None
    try:
        listener = keyboard.GlobalHotKeys({
            _fmt(start): on_start, _fmt(pause): on_pause, _fmt(stop): on_stop})
        listener.daemon = True
        listener.start()
    except Exception as exc:  # pragma: no cover - no display, no permission
        log.warning("Hotkeys unavailable: %s", exc)
        return None
    return listener
