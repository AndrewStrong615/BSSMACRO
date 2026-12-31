"""The player's own pictures of the fields, which the window shows instead of the built-in ones.

While the macro gathers it looks at the game anyway. Of those looks each trip keeps the best one,
and each field the best ``MOST`` of all trips, so the folder never grows past some 25 MB. They
can show names and the chat: they stay on this PC, and no web page, report or preset has them.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

from . import constants
from .config import DATA_DIR

if TYPE_CHECKING:           # the window shows before NumPy and OpenCV are loaded (opening.py)
    import numpy as np

log = logging.getLogger(__name__)

FOLDER = DATA_DIR / "shots"
MOST = 6                    # pictures of a field
EVERY = 10.0                # seconds between looks at how good one would be
SIZE = (1280, 720)
QUALITY = 82                # a JPEG of 150 to 250 KB
# What a good one is, from 0 to 1. Of 107 shots from andrew's runs those above it show flowers
# by day, one of them on the way home; hives, walls, the shop and the night's are below it.
GOOD = 0.45
BLOCK = 20                  # pixels of the small copy that is judged, 320 by 180


def name_of(field: str) -> str:
    return field.replace(" ", "_")


def cut(frame: np.ndarray) -> np.ndarray | None:
    """The middle of the game, 16 by 9: without its bars, the quests and the messages, which
    are as large as the window is high."""
    h, w = frame.shape[:2]
    side, top, low = round(0.23 * h), round(0.108 * h), h - round(0.17 * h)
    wide = min(w - 2 * side, round((low - top) * 16 / 9))
    if wide < 320:
        return None
    high = round(wide * 9 / 16)
    x, y = (w - wide) // 2, top + (low - top - high) // 2
    return frame[y:y + high, x:x + wide]


def score(pic: np.ndarray) -> float:
    """How much of it is flowers, bees and tokens by daylight: small things close together.
    A wall or a tree in front of the camera is plain, and an explosion white."""
    import cv2
    import numpy as np

    small = cv2.resize(pic, (16 * BLOCK, 9 * BLOCK), interpolation=cv2.INTER_AREA).astype(np.float32)

    def blocks(a: np.ndarray) -> np.ndarray:
        return a.reshape(9, BLOCK, 16, BLOCK).swapaxes(1, 2).reshape(9 * 16, -1)

    steps = np.abs(np.diff(small, axis=1, prepend=small[:, :1])).sum(axis=2)
    white = small.min(axis=2)
    good = ((blocks(steps).mean(axis=1) > 22) & (np.median(blocks(small.max(axis=2)), axis=1) > 75)
            & ((blocks(white) > 200).mean(axis=1) < 0.35))
    return float(good.mean() - (white > 215).mean())


def shots(field: str, folder: Path | None = None) -> list[Path]:
    """The pictures of a field, the oldest first."""
    found = (folder or FOLDER).glob(f"{name_of(field)}_[0-9]*.jpg")
    return sorted(found, key=lambda f: f.stem.rsplit("_", 1)[-1])


def _score_of(file: Path) -> int:
    try:
        return int(file.stem.split("_")[-2])
    except (IndexError, ValueError):        # not one of ours
        return 0


class Album:
    """Takes them. ``offer`` it what the macro sees in a field, and ``keep`` the trip's best."""

    def __init__(self, folder: Path | None = None, clock=time.time):
        self.folder = folder or FOLDER
        self.clock = clock
        self._forget()

    def _forget(self) -> None:
        self.field, self.best, self.score, self._last = "", None, GOOD, float("-inf")

    def offer(self, frame: np.ndarray, field: str, now: float) -> None:
        """``frame`` (RGB) was taken in the field."""
        if field != self.field:
            self._forget()
            self.field = field
        if now - self._last < EVERY:
            return
        self._last = now
        pic = cut(frame)
        if pic is None:
            return
        good = score(pic)
        if good > self.score:
            import cv2

            self.score, self.best = good, cv2.resize(pic, SIZE, interpolation=cv2.INTER_AREA)

    def keep(self) -> Path | None:
        """The trip is over: save its best picture, if it's a good one and better than the worst
        there is. The macro goes on whatever happens here."""
        best, points, field = self.best, round(self.score * 1000), self.field
        self._forget()
        if best is None or field not in constants.FIELDS:
            return None
        import cv2

        try:
            there = sorted(shots(field, self.folder), key=_score_of)
            if len(there) >= MOST and _score_of(there[0]) >= points:
                return None
            ok, data = cv2.imencode(".jpg", cv2.cvtColor(best, cv2.COLOR_RGB2BGR),
                                    [cv2.IMWRITE_JPEG_QUALITY, QUALITY])
            if not ok:
                return None
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / f"{name_of(field)}_{points:04d}_{int(self.clock() * 1000)}.jpg"
            half = path.with_suffix(".tmp")         # the window may look just now
            half.write_bytes(data.tobytes())
            half.replace(path)
            for old in there[:max(0, len(there) + 1 - MOST)]:
                old.unlink(missing_ok=True)
            return path
        except OSError as exc:
            log.debug("No picture of %s kept: %s", field, exc)
            return None
