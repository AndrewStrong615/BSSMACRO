"""Reads how long until a bug is back, which the game writes where it comes back.

Small white letters with a black edge: "Spider:" and under it "1:42", or "Ladybug:" and
"25s" (andrew's pictures, Dec 31). They're about 9 rows high at 2560 across, too small
for Windows to find in a whole picture, so first everything else is painted over.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

import cv2
import numpy as np

AREA = (0.12, 0.65, 0.2, 0.8)       # of the window: rows, then columns
LIGHT, GREY = 110, 50               # of a letter: its darkest colour, and how far apart they are
BLACK = 60                          # of its edge: the brightest colour
LETTER = 13                         # rows or columns of one at most; webs and our own name are larger
BLOCK = ((15, 36), (16, 110))       # rows and columns of both lines together
MOST = 12                           # blocks to read
AROUND, LARGER = 10, 4              # pixels around each, and how many times enlarged
ALIKE = 0.6                         # of a name that's misread a little
TIME = re.compile(r"\b(?:(\d{1,2})\s*[:.;]\s*(\d\d)|(\d{1,2})\s*[s5]\b)", re.IGNORECASE)


def blocks(frame: np.ndarray) -> list[np.ndarray]:
    """What may be such a sign, each enlarged, as dark words on light: three times side by
    side, since Windows misses or misreads a single short word, on what's really behind it
    (painted white, it read "25s" as 259; tried on Windows, Jan 1)."""
    h, w = frame.shape[:2]
    y0, y1, x0, x1 = (int(part * side) for part, side in zip(AREA, (h, h, w, w)))
    crop = frame[y0:y1, x0:x1, :3]
    low, high = crop.min(axis=-1), crop.max(axis=-1)
    edge = cv2.dilate((high < BLACK).astype(np.uint8), np.ones((5, 5), np.uint8))
    ink = ((low > LIGHT) & (high - low < GREY) & (edge > 0)).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    fits = (stats[:, cv2.CC_STAT_HEIGHT] <= LETTER) & (stats[:, cv2.CC_STAT_WIDTH] <= LETTER)
    fits[0] = False
    near = cv2.dilate(fits[labels].astype(np.uint8), np.ones((7, 9), np.uint8))
    out = []
    for x, y, wide, tall, _ in cv2.connectedComponentsWithStats(near, connectivity=8)[2][1:]:
        # The letters reach 3 rows and 4 columns less far than what's around them.
        if BLOCK[0][0] <= tall - 6 <= BLOCK[0][1] and BLOCK[1][0] <= wide - 8 <= BLOCK[1][1]:
            grey = 255 - low[max(0, y - AROUND):y + tall + AROUND, max(0, x - AROUND):x + wide + AROUND]
            out.append(cv2.resize(np.repeat(np.hstack([grey] * 3)[..., None], 3, axis=-1), None,
                                  fx=LARGER, fy=LARGER, interpolation=cv2.INTER_CUBIC))
    return out if len(out) <= MOST else []


def seconds(text: str, mob: str) -> float | None:
    """How long until this bug is back, from the words read off such signs."""
    lines = [line.strip() for line in text.lower().splitlines()]
    for i, line in enumerate(lines):
        name = re.match(r"[a-z| ]+", line)
        if not name or SequenceMatcher(None, name[0].strip(), mob).ratio() < ALIKE:
            continue
        # The time is under it, or Windows took both for one line.
        for words in (line[name.end():], lines[i + 1] if i + 1 < len(lines) else ""):
            if found := TIME.search(words):
                minutes, rest, alone = found.groups()
                return float(alone) if alone else int(minutes) * 60.0 + int(rest)
    return None
