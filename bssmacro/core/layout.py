"""Where the game's own bars and buttons are, in a window of any size.

All of it was measured in one window, 2560 by 1529 at 100% display scale. In another one

* the bars, buffs and buttons are as many pixels as here, from the nearest edge or from the
  middle (Natro Macro's pictures of them, taken in other windows, fit them exactly), while
* the ground is drawn to fit the height: a window half as high shows as much of it up and
  down, half as big, and one that's wider shows more to the sides.

Reading both as shares of the window was right in this window only. In one of 1920 by 1009
the haste was looked for 19 pixels too high, and walks came out 13% short.
"""

from __future__ import annotations

import numpy as np

WIDE, HIGH = 2560, 1529         # the window it was all measured in
SHAPE = WIDE / HIGH
CLOSE_TO = 0.01                 # this near to that shape, a picture is left as it is

# Rows and columns of that window.
TOP_BARS = 138                  # the game's bars at the top end here
HOTBAR, UNDER = 199, 153        # from the bottom: the hotbar with what's over it; the hotbar
HOTBAR_LEFT, HOTBAR_RIGHT = 333, 486    # from the middle

_window = HIGH


def set_window(high: int) -> None:
    """How high the game's window is. Until this is called, a picture of another size is
    taken for a shrunk one of that window, as recordings and the simulator's are."""
    global _window
    _window = max(1, int(high))


def scale(picture: np.ndarray) -> float:
    """How many pixels of this picture a pixel of the window is: 1 unless it was shrunk."""
    return picture.shape[0] / _window


def top() -> float:
    """The share of the window that the bars at the top take."""
    return TOP_BARS / _window


def low() -> float:
    """The share of the window above the hotbar and what's over it."""
    return 1 - HOTBAR / _window


def end() -> float:
    """The share of the window above the hotbar itself."""
    return 1 - UNDER / _window


def half() -> float:
    """How far up and down from the middle the ground can be seen, as a share."""
    return min(0.40, end() - 0.5)


def ground(frame: np.ndarray) -> np.ndarray:
    """The picture in the shape everything on the ground was measured in, so that shares
    of its width are as many studs as there: cut off at the sides, or with black ones."""
    h, w = frame.shape[:2]
    want = round(h * SHAPE)
    if abs(w - want) <= CLOSE_TO * want:
        return frame
    if w > want:
        left = (w - want) // 2
        return frame[:, left:left + want]
    out = np.zeros((h, want, *frame.shape[2:]), frame.dtype)
    left = (want - w) // 2
    out[:, left:left + w] = frame
    return out


def from_ground(x: float, window: tuple[int, int]) -> float:
    """Where column ``x`` of :func:`ground`'s picture is in a window of this width and
    height."""
    w, h = window
    want = round(h * SHAPE)
    return x if abs(w - want) <= CLOSE_TO * want else x + (w - want) / 2
