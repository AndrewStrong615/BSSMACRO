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
ALIKE = 0.6                         # of a name that's misread a little
TIME = re.compile(r"\b(?:(\d{1,2})\s*[:.;]\s*(\d\d)|(\d{1,2})\s*[s5]\b)", re.IGNORECASE)


def blocks(frame: np.ndarray) -> np.ndarray | None:
    """What may be such a sign, as dark words on white under each other, or None."""
    h, w = frame.shape[:2]
    y0, y1, x0, x1 = (int(part * side) for part, side in zip(AREA, (h, h, w, w)))
    crop = frame[y0:y1, x0:x1, :3]
    low, high = crop.min(axis=-1), crop.max(axis=-1)
    edge = cv2.dilate((high < BLACK).astype(np.uint8), np.ones((5, 5), np.uint8))
    ink = ((low > LIGHT) & (high - low < GREY) & (edge > 0)).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    fits = (stats[:, cv2.CC_STAT_HEIGHT] <= LETTER) & (stats[:, cv2.CC_STAT_WIDTH] <= LETTER)
    fits[0] = False
    ink = fits[labels].astype(np.uint8)
    near = cv2.dilate(ink, np.ones((7, 9), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(near, connectivity=8)
    grey = np.where(cv2.dilate(ink, np.ones((3, 3), np.uint8)) > 0, 255 - low, 255)
    grey = np.where(grey > 255 - LIGHT // 2, 255, grey).astype(np.uint8)
    out = []
    for x, y, wide, tall, _ in stats[1:]:
        # The letters reach 3 rows and 4 columns less far than what's around them.
        if BLOCK[0][0] <= tall - 6 <= BLOCK[0][1] and BLOCK[1][0] <= wide - 8 <= BLOCK[1][1]:
            out.append(grey[y:y + tall, x:x + wide])
    if not out or len(out) > MOST:
        return None
    sheet = np.full((sum(len(one) + 10 for one in out) + 10, BLOCK[1][1] + 40), 255, np.uint8)
    y = 10
    for one in out:
        sheet[y:y + one.shape[0], 16:16 + one.shape[1]] = one
        y += one.shape[0] + 10
    return np.repeat(sheet[..., None], 3, axis=-1)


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
