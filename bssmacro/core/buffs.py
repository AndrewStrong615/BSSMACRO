"""Reading speed buffs from the buff bar, to keep walking distances right.

Patterns are walked by time: hold a key for distance / walk speed seconds.
Haste stacks make you up to twice as fast, so without this a pattern walks
up to twice as far as planned and drifts off the field. Like Natro's
DetectMovespeed, we read the buff bar at the top left while walking and
scale the walk by the current speed.

Read here: the haste buff (a grey running man; its stack count "x2".."x10"
in the corner, none for one stack) and coconut haste (a second running man,
+10 base speed). Each haste stack adds 10%.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import cv2
import numpy as np

from .buff_glyphs import DIGITS, HASTE_ICON

log = logging.getLogger(__name__)

# Buff bar geometry measured at a 2560x1529 window.
REF_HEIGHT = 1529
TILE = 38  # one buff tile, px
TILE_TOP = 57  # top of the buff row, px from the window's top
MATCH = 0.45  # icon overlap needed to call a tile haste (others <0.4 live)


def _mask(rows) -> np.ndarray:
    return np.array([[c == "#" for c in r] for r in rows], dtype=bool)


_ICON = _mask(HASTE_ICON)
_DIGITS = [(d, _mask(g)) for d, shapes in DIGITS.items() for g in shapes]


@dataclass
class SpeedBuffs:
    haste: int = 0  # haste stacks, 0-10
    coconut: bool = False  # coconut haste (+10 base speed)

    def factor(self, walkspeed: float) -> float:
        """Current speed as a multiple of ``walkspeed`` (speed without buffs)."""
        base = walkspeed + (10.0 if self.coconut else 0.0)
        return base / walkspeed * (1.0 + 0.1 * self.haste)


def _grey(region: np.ndarray) -> np.ndarray:
    r, g, b = (region[..., i].astype(np.int16) for i in range(3))
    lum = (r + g + b) / 3
    return (np.abs(r - g) < 14) & (np.abs(g - b) < 14) & (lum > 95) & (lum < 200)


def find_haste_tiles(frame: np.ndarray) -> list[tuple[int, int, int]]:
    """Left edges (x, top, tile size) of tiles showing the haste icon, left to right."""
    h = frame.shape[0]
    scale = h / REF_HEIGHT
    tile = max(8, round(TILE * scale))
    icon = (
        _ICON
        if tile == TILE
        else cv2.resize(
            _ICON.astype(np.uint8), (tile, tile), interpolation=cv2.INTER_NEAREST
        ).astype(bool)
    )
    top = round(TILE_TOP * scale)
    pad = max(2, tile // 10)
    band = frame[max(0, top - pad) : top + tile + pad]
    if band.shape[0] < tile or band.shape[1] < tile:
        return []
    m = _grey(band).astype(np.float32)
    k = icon.astype(np.float32)
    inter = cv2.matchTemplate(m, k, cv2.TM_CCORR)
    ones = np.ones_like(k)
    count = cv2.matchTemplate(m, ones, cv2.TM_CCORR)
    iou = inter / np.maximum(k.sum() + count - inter, 1.0)
    # best row offset for each x, then peaks at least a tile apart
    best = iou.max(axis=0)
    rows = iou.argmax(axis=0)
    found = []
    for x in np.argsort(-best):
        if best[x] < MATCH:
            break
        if all(abs(int(x) - fx) >= tile * 0.8 for fx, _, _ in found):
            found.append((int(x), max(0, top - pad) + int(rows[x]), tile))
    return sorted(found)


def read_stacks(frame: np.ndarray, x: int, top: int, tile: int) -> int:
    """The "xN" stack count in a buff tile's corner; 1 if none is shown."""
    scale = tile / TILE
    y0, y1 = top + round(17 * scale), min(frame.shape[0], top + tile + round(2 * scale))
    x0, x1 = x + round(6 * scale), min(frame.shape[1], x + tile + round(2 * scale))
    region = frame[y0:y1, x0:x1]
    if region.size == 0:
        return 1
    white = (region.min(axis=2) >= 225).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(white)
    digits = []
    for i in range(1, n):
        gx, gy, gw, gh, area = stats[i]
        if not (
            9 * scale <= gh <= 14 * scale
            and 2 * scale <= gw <= 10 * scale
            and area >= 6
        ):
            continue  # the "x" (shorter) and specks
        glyph = lab[gy : gy + gh, gx : gx + gw] == i
        best, best_d = 0.0, None
        for d, ref in _DIGITS:
            g = cv2.resize(
                glyph.astype(np.uint8),
                (ref.shape[1], ref.shape[0]),
                interpolation=cv2.INTER_NEAREST,
            ).astype(bool)
            score = (g & ref).sum() / max((g | ref).sum(), 1)
            if score > best:
                best, best_d = score, d
        if best_d is not None and best >= 0.5:
            digits.append((gx, best_d))
    if not digits:
        return 1
    value = int("".join(str(d) for _, d in sorted(digits)))
    return max(1, min(10, value))


def read_speed_buffs(frame: np.ndarray) -> SpeedBuffs:
    tiles = find_haste_tiles(frame)
    if not tiles:
        return SpeedBuffs()
    # Haste is the leftmost running man; a second one is coconut haste.
    return SpeedBuffs(haste=read_stacks(frame, *tiles[0]), coconut=len(tiles) >= 2)


class SpeedReader:
    """Current speed factor for the mover, read at most every ``every`` s."""

    def __init__(self, grab, control, walkspeed: float, every: float = 0.5):
        self.grab = grab
        self.control = control
        self.walkspeed = walkspeed
        self.every = every
        self._at = None
        self._factor = 1.0
        self._missed = False
        self.buffs = SpeedBuffs()
        # Seconds a new reading must hold before it's believed (0: the
        # two-miss rule only). Routes set it: live (Dec 22) the haste count
        # jumped 7 -> 0 -> 7 and 10 -> 0 for a read or two mid-route, the walk
        # went that much too far or too short, and the walk home was lost.
        self.steady = 0.0
        self._pending = None
        self._pending_at = 0.0

    def __call__(self) -> float:
        now = self.control.now()
        if self._at is None or now - self._at >= self.every:
            self._at = now
            try:
                buffs = read_speed_buffs(self.grab())
                if self.steady > 0:
                    buffs = self._held(buffs, now)
                elif buffs.haste == 0 and self.buffs.haste and not self._missed:
                    # The icon can drop out for one read (seen live while the
                    # bar shifts); believe it's gone on the second miss.
                    self._missed = True
                    buffs = self.buffs
                else:
                    self._missed = False
                if buffs != self.buffs:
                    log.debug(
                        "Speed buffs: haste %d%s, walking x%.2f",
                        buffs.haste,
                        " + coconut haste" if buffs.coconut else "",
                        buffs.factor(self.walkspeed),
                    )
                self.buffs = buffs
                self._factor = buffs.factor(self.walkspeed)
            except Exception:  # noqa: BLE001 - never let a bad read stop the walk
                self._factor = 1.0  # can't see the bar: walk as before
        return self._factor

    def _held(self, buffs: SpeedBuffs, now: float) -> SpeedBuffs:
        """Keep the old reading until a new one has held for ``steady`` s."""
        if buffs == self.buffs:
            self._pending = None
            return buffs
        if buffs != self._pending:
            self._pending, self._pending_at = buffs, now
            return self.buffs
        if now - self._pending_at >= self.steady:
            self._pending = None
            return buffs
        return self.buffs
