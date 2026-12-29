"""Read the honey counter at the top of the screen ("Honey 224,412,371,810").

Windows' text reader finds nothing in this small outlined text (live, Dec 23),
and it takes seconds. The font never changes, so each digit is compared with
pictures of the ten digits instead, which takes milliseconds.
"""

from __future__ import annotations

import re
from functools import lru_cache

import numpy as np

from . import layout

try:  # OpenCV is optional; without it the counter isn't read.
    import cv2  # type: ignore
except Exception:  # pragma: no cover - depends on install
    cv2 = None

SIZE = (228, 40)      # the counter's box as captured live, in a 2560x1529 window
FIRST = 12            # the first digit starts left of this, or one is hidden
SMALL = 10            # digits this low are those of a longer number: from 1,000,000,000,000
                      # on the game writes it smaller (live, Dec 28), 10 high for 12
MAX_GAP = 8           # the number ends where the next sign is further off than this
DIGIT_HIGH, DIGIT_MIDDLE = 11.8, 25     # how high the pictured digits are, and where in the box
ALIKE = 0.7           # a digit matches its picture at least this well (live: 0.89 and up,
                      # 0.75 in a picture scaled to 1920 wide) ...
CLEAR = 0.06          # ... and better than any other by this much (live: 0.12 and up)

# How gold each pixel of a digit is, "." none to 9 full: the mean of 20 to 40
# live digits each, 0 to 9.
DIGITS = (
    ("...........",
     "...16851...",
     "..3899972..",
     "..593.495..",
     ".3861.2761.",
     ".396..1682.",
     ".495..1683.",
     ".495..1683.",
     "1396..1682.",
     "12861.2861.",
     "..594.495..",
     "..3899972..",
     "...16851...",
     "..........."),
    ("...........",
     "....397....",
     "..39997....",
     "..27897....",
     "....297....",
     "....297....",
     "....298....",
     "....297....",
     "....297....",
     "....297....",
     "....298....",
     "..6999998..",
     "..6999998..",
     "..........."),
    ("...........",
     "...3885....",
     ".17999971..",
     "..44.1694..",
     "......396..",
     "......495..",
     ".....1793..",
     ".....496...",
     "1...3982...",
     "1..3893....",
     "..3895.....",
     ".289999983.",
     ".399999983.",
     "..........."),
    ("...........",
     "...28861...",
     "..6999993..",
     "..15..597..",
     "......297..",
     "......596..",
     "....6996...",
     "....7996...",
     "......397..",
     "......1882.",
     "..43..2981.",
     ".18999995..",
     "...48961...",
     "..........."),
    ("...........",
     "....16983..",
     "....39983..",
     "...178883..",
     "...484683..",
     "..2861683..",
     "..583.683..",
     ".386.1683..",
     "15999999951",
     "1599999995.",
     "......683..",
     "......683..",
     ".....1683..",
     "..........."),
    ("...........",
     "..2999997..",
     "..3999997..",
     "..395......",
     "..494......",
     "..59754....",
     "..5999995..",
     "......4981.",
     "......1892.",
     "......1881.",
     ".162..597..",
     ".29999982..",
     "...4895....",
     "..........."),
    ("...........",
     "....28851..",
     "...6999971.",
     "..3971.32..",
     ".1683......",
     ".2871......",
     ".2871684...",
     ".289988971.",
     ".2882..693.",
     ".1771..593.",
     "..594.1782.",
     "..1799995..",
     "....4872...",
     "..........."),
    ("...........",
     ".289999982.",
     ".289999982.",
     "......495..",
     ".....1771..",
     ".....494...",
     "....1771...",
     "....396....",
     "....594....",
     "....693....",
     "...1782....",
     "...2882....",
     "...2871....",
     "..........."),
    ("...........",
     "...16861...",
     "..2897983..",
     "..583.286..",
     "..682.176..",
     "..4971394..",
     "...59995...",
     "..1688982..",
     ".1671.4971.",
     ".286..1682.",
     ".2871.1782.",
     "..5987895..",
     "...27862...",
     "..........."),
    ("...........",
     "...2884....",
     "..4999971..",
     ".2871.495..",
     ".396..2871.",
     ".396..1782.",
     ".3871.3983.",
     ".159999982.",
     "...25317821",
     "......28611",
     "...1.1694..",
     ".2899996...",
     "..15983....",
     "..........."),
)


def honey_box(frame: np.ndarray) -> np.ndarray:
    """The part of the picture with the counter's number, left of the pollen box."""
    k, cx = layout.scale(frame), frame.shape[1] // 2
    return frame[int(15 * k):max(1, int(55.1 * k)), max(0, cx - int(243.2 * k)):cx - int(15.4 * k)]


@lru_cache(maxsize=1)
def _pictures() -> np.ndarray:
    p = np.array([[[0 if c == "." else int(c) for c in row] for row in digit]
                  for digit in DIGITS], dtype=np.float32)
    return np.stack([_even(d) for d in p])


def _even(a: np.ndarray) -> np.ndarray:
    return (a - a.mean()) / (a.std() + 1e-6)


def _digit(gold: np.ndarray, x: int, y: int, w: int, h: int) -> str:
    """The digit in this box, or "?" if it isn't clearly one."""
    rows, cols = len(DIGITS[0]), len(DIGITS[0][0])
    seen = cv2.getRectSubPix(gold, (cols, rows), (x + w / 2 - 0.5, y + h / 2 - 0.5))
    alike = (_pictures() * _even(seen)).mean(axis=(1, 2))
    best, second = np.argsort(-alike)[:2]
    if alike[best] < ALIKE or alike[best] - alike[second] < CLEAR:
        return "?"
    return str(best)


def honey_text(frame: np.ndarray) -> str:
    """The counter as it stands on the screen, such as "224,412,371,810", with
    "?" for a digit that isn't clear; "" if there is no number."""
    if cv2 is None:
        return ""
    box = honey_box(frame)
    if box.size == 0:
        return ""
    if box.shape[1::-1] != SIZE:
        box = cv2.resize(box, SIZE, interpolation=cv2.INTER_CUBIC)
    text, y, h = _read(box)
    if "?" in text and h <= SMALL:
        larger = cv2.resize(box, None, fx=DIGIT_HIGH / h, fy=DIGIT_HIGH / h,
                            interpolation=cv2.INTER_CUBIC)
        top = max(0, round((y + h / 2) * DIGIT_HIGH / h - DIGIT_MIDDLE))
        text = _read(larger[top:top + SIZE[1], :SIZE[0]])[0]
    return text


def _read(box: np.ndarray) -> tuple[str, int, int]:
    """The number in a box of SIZE, and where its first digit starts and how high it is."""
    c = box.astype(np.float32)
    gold = np.clip((np.minimum(c[..., 0], c[..., 1]) - 120) / 100, 0, 1)
    gold[c[..., 0] - c[..., 2] <= 30] = 0         # white and grey aren't gold
    _, _, found, _ = cv2.connectedComponentsWithStats((gold > 0.35).astype(np.uint8),
                                                      connectivity=8)
    text, right, row = "", None, None
    for x, y, w, h, _area in sorted(tuple(int(v) for v in s) for s in found[1:]):
        digit = 10 <= h <= 14 and w <= 11 and 16 <= y <= 23
        comma = 3 <= h <= 8 and w <= 6 and 25 <= y <= 32
        if not digit and (right is None or not comma):
            continue                    # no number starts with a comma: that's what's behind
        if right is None and x > FIRST:
            return "", 0, 0
        row = row or (y, h)             # every digit of the number is as high
        if right is not None and x - right > MAX_GAP:
            if digit and w >= 4 and (y, h) == row:
                return text + "?", *row       # more of the number past something hiding it
            continue                    # the honey a second: smaller, further right
        text += _digit(gold, x, y, w, h) if digit else ","
        right = x + w
    return text, *(row or (0, 0))


def honey_total(frame: np.ndarray) -> int | None:
    """The honey we have, or None if any part of the number isn't clear."""
    text = honey_text(frame)
    if not re.fullmatch(r"\d{1,3}(,\d{3})*", text):
        return None
    return int(text.replace(",", ""))
