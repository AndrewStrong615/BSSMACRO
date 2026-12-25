"""Mobs on the screen: their health bars, and what the game says about them.

Natro Macro (GPL-3.0) tells a mob by the exact green and dark red of its health
bar, and a kill by the words of the game's message at the bottom right. Both
hold on andrew's screen, with two things to mind there (pictures of Dec 21-22):

* a bloom's bar and a ripe planter's sign have the same green. A bloom's bar has
  round ends and grey for what's missing; a planter's can only be told by its words;
* the message's letters aren't Natro's to the pixel ("You died!" isn't found even
  at a variation of 70), so they are compared by shape.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from . import pictures

try:
    import cv2
except ImportError:  # optional, see requirements.txt
    cv2 = None

HEALTH = (31, 231, 68)
DAMAGE = (107, 19, 26)
MIN_WIDTH, MIN_HEIGHT = 30, 8       # px; from all the way zoomed out they are 200 by 30
# "You died!" scores 0.82 live. In 25 pictures the best of anything else was 0.71
# ("crab", on the word Treat).
NEWS_MATCH = 0.77
# Live (Dec 24) it was 0.77 while fading away, and nothing else came over 0.64.
NEWS_MATCHES = {"died": 0.72}
NEWS_VARIATION = 50
SIGN_SIZE = (96, 14)
SAME_SIGN = 0.75    # planters' signs from near and far: 0.87 or more; with a mob's: 0.32 at most


class Bar(NamedTuple):
    x: int
    y: int
    width: int
    height: int
    percent: float      # health left


def _is(frame: np.ndarray, colour: tuple[int, int, int]) -> np.ndarray:
    r, g, b = colour
    return (frame[..., 1] == g) & (frame[..., 0] == r) & (frame[..., 2] == b)


def _length(line: np.ndarray) -> int:
    """How many are set from the start on."""
    return len(line) if line.all() else int(np.argmin(line))


def health_bars(frame: np.ndarray, right_half: bool = False) -> list[Bar]:
    """The health bars of mobs in view. A ripe planter counts as a full one."""
    left = frame.shape[1] // 2 if right_half else 0
    view = frame[:, left:]
    green = _is(view, HEALTH)
    bar = green | _is(view, DAMAGE)
    found: list[Bar] = []
    for y in np.flatnonzero(bar.sum(axis=1) >= MIN_WIDTH):
        edges = np.flatnonzero(np.diff(np.concatenate(([0], bar[y].view(np.int8), [0]))))
        for x0, x1 in zip(edges[::2], edges[1::2]):
            if x1 - x0 < MIN_WIDTH or any(
                    b.x - left < x1 and x0 < b.x - left + b.width and b.y <= y < b.y + b.height
                    for b in found):
                continue
            height = _length(bar[y:, x0])
            health = _length(green[y, x0:x1])
            if height < MIN_HEIGHT or green[y, x0 + health:x1].any():
                continue
            if x0 and bar[y + height // 2, x0 - 1]:     # wider further down: round ends
                continue
            found.append(Bar(int(x0) + left, int(y), int(x1 - x0), height,
                             100.0 * health / (x1 - x0)))
    return found


def sign(frame: np.ndarray, bar: Bar) -> np.ndarray:
    """The white words on a bar, as a small picture of always the same size."""
    words = frame[bar.y:bar.y + bar.height, bar.x:bar.x + bar.width].min(axis=2) >= 170
    w, h = SIGN_SIZE
    ys = np.arange(h + 1) * bar.height // h
    xs = np.arange(w + 1) * bar.width // w
    sums = np.pad(words.cumsum(0).cumsum(1), ((1, 0), (1, 0)))[np.ix_(ys, xs)]
    cells = np.maximum(1, np.outer(np.diff(ys), np.diff(xs)))
    return np.diff(np.diff(sums, axis=0), axis=1) / cells


def same_sign(one: np.ndarray, other: np.ndarray) -> bool:
    a, b = one - one.mean(), other - other.mean()
    size = np.sqrt((a * a).sum() * (b * b).sum())
    return bool((a * b).sum() >= SAME_SIGN * size) if size else not (one.any() or other.any())


def news(frame: np.ndarray, word: str) -> bool:
    """Whether a message at the bottom right has this word (a ``news_`` picture)."""
    h, w = frame.shape[:2]
    corner = frame[int(h * 0.80):, int(w * 0.70):]
    name = f"news_{word}"
    if pictures.find(corner, name, NEWS_VARIATION):
        return True
    pw, ph = pictures.size(name)
    if cv2 is None or corner.shape[0] < ph or corner.shape[1] < pw:
        return False
    grey = cv2.cvtColor(np.ascontiguousarray(corner), cv2.COLOR_RGB2GRAY)
    word_grey = cv2.cvtColor(np.ascontiguousarray(pictures.load(name)[0]), cv2.COLOR_RGB2GRAY)
    match = cv2.matchTemplate(grey, word_grey, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(np.where(np.isfinite(match), match, 0.0))
    # On a plain surface the score means nothing.
    return score >= NEWS_MATCHES.get(word, NEWS_MATCH) and grey[y:y + ph, x:x + pw].std() > 5


def plain_block(frame: np.ndarray, colour: tuple[int, int, int], size: int, variation: int,
                half: str) -> bool:
    """Whether a square of one plain colour is in the "top" or "bottom" half."""
    middle = frame.shape[0] // 2
    view = frame[:middle] if half == "top" else frame[middle:]
    if min(view.shape[:2]) < size:
        return False
    ok = np.ones(view.shape[:2], dtype=bool)
    for channel, want in enumerate(colour):
        ok &= (view[..., channel] >= max(0, want - variation)) \
            & (view[..., channel] <= min(255, want + variation))
    sums = np.pad(ok.cumsum(0, dtype=np.int32).cumsum(1, dtype=np.int32), ((1, 0), (1, 0)))
    inside = sums[size:, size:] - sums[:-size, size:] - sums[size:, :-size] + sums[:-size, :-size]
    return bool((inside == size * size).any())
