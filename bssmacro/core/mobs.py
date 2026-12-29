"""Mobs on the screen: their health bars, and what the game says about them.

Natro Macro (GPL-3.0) tells a mob by the exact green and dark red of its health
bar, and a kill by the words of the game's message at the bottom right. Both
hold on andrew's screen, with two things to mind there (pictures of Dec 21-22):

* a bloom's bar and a ripe planter's sign have the same green. A bloom's bar has
  round ends and grey for what's missing; a planter's doesn't say "HP:";
* the message's letters aren't Natro's to the pixel ("You died!" isn't found even
  at a variation of 70), so they are compared by shape.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from . import layout, pictures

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
# "bar_hp" was cut from a bar on andrew's screen of this many rows. Other mobs' bars
# score 0.83 or more, planters' signs 0.41 at most.
HP_ROWS, HP_MATCH = 36, 0.65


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


def is_mobs(frame: np.ndarray, bar: Bar) -> bool:
    """Whether a bar says "HP:". A ripe planter's sign is a full one that doesn't."""
    if cv2 is None:
        return True
    words = frame[bar.y:bar.y + bar.height, bar.x:bar.x + bar.width].min(axis=2) >= 170
    words = cv2.resize(words.astype(np.uint8) * 255, (round(bar.width * HP_ROWS / bar.height), HP_ROWS),
                       interpolation=cv2.INTER_AREA)
    hp = pictures.load("bar_hp")[0][..., 0]
    if words.shape[0] < hp.shape[0] or words.shape[1] < hp.shape[1]:
        return False                            # no room for it: half hidden, or no bar at all
    match = cv2.matchTemplate(words, hp, cv2.TM_CCOEFF_NORMED)
    return bool(np.nan_to_num(match).max() >= HP_MATCH)


def news_corner(frame: np.ndarray) -> np.ndarray:
    k = layout.scale(frame)
    return frame[-round(306 * k):, -round(768 * k):]


def news(frame: np.ndarray, word: str) -> bool:
    """Whether a message at the bottom right has this word (a ``news_`` picture)."""
    corner = news_corner(frame)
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
