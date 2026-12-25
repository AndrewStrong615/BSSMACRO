"""Reading speed buffs from the buff bar, to keep walking distances right.

Patterns are walked by time: hold a key for distance / walk speed seconds.
Haste stacks make you up to twice as fast, so without this a pattern walks
up to twice as far as planned and drifts off the field. Like Natro's
DetectMovespeed, we read the buff bar at the top left while walking and
scale the walk by the current speed.

Read here: the haste buff (a grey, see-through running man; its
stack count "x2".."x10" in the corner, none for one stack) and coconut haste (a second running man,
+10 base speed). Each haste stack adds 10%.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import cv2
import numpy as np

from .buff_glyphs import HASTE_EDGES, PRECISION, STACKS

log = logging.getLogger(__name__)

# Buff bar geometry measured at a 2560x1529 window.
REF_HEIGHT = 1529
TILE = 38  # one buff tile, px
TILE_TOP = 57  # top of the buff row, px from the window's top
BAR = 1200  # studied width of the buff row, px
# How well a tile's edges must match the icon's. The tile is see-through, so
# matching the runner's grey missed it over grey, blue or yellow ground: in 340
# of 1090 live pictures with haste. That sent us wrong in the field and on
# walks home. Its edges stay: 0.5 and up there, 0.43 at most with no runner.
MATCH = 0.46
# ... and its corner a stack count's: 0.67 and up live, 0.48 at most with none.
# Judging whole digits by how white they are read every "x10" as one stack.
COUNTED = 0.58

_LOOKED = np.array([[c != "." for c in r] for r in HASTE_EDGES], dtype=np.float32)
_EDGES = np.array([[max(0, ord(c) - 97) * 3.2 for c in r] for r in HASTE_EDGES], dtype=np.float32)
_STACKS = {n: np.array([[(ord(c) - 109) / 8 for c in r] for r in rows], dtype=np.float32)
           for n, rows in STACKS.items()}

_PICKED = np.array([[c != "." for c in r] for r in PRECISION], dtype=np.float32)
_PICK = np.array([[max(0, ord(c) - 97) * 7.0 for c in r] for r in PRECISION], dtype=np.float32)
# In 487 pictures of a film with ten stacks 0.8 missed 32, 0.7 missed 8.
PICK_MATCH = 0.7
PICK_ROWS = 13          # from the top, where the pick hides how far the purple has drained


# The other buffs that change our speed, as one row of pixels across each icon.
# From Natro Macro's lib/Walk.ahk (GPL-3.0, NatroTeam). It looks for them 25 to
# 27 rows below where it finds the bar, and that is the last rows of our tiles.
# Read at its bare numbers (73 to 75) no bear morph was ever seen, though one
# was on in a quarter of 1,772 saved pictures: every walk then ran 14% too far
# (bamboo and dandelion's walks home, lap 3, Dec 23).
BUFF_ROWS = slice(TILE_TOP + 37, TILE_TOP + 40)
# As Natro: a picture straight off the screen fits a morph exactly (0 off, in the
# five we have). We allowed 30 so that pictures saved as JPEG fit too, which are up
# to 36 off; but ground behind the see-through bar comes within 35 with no morph on.
BEAR_TOLERANCE = 8
BEAR_ROWS = (
    "a17d55a17d55d0bca4b3a596524c48302e2d302e2d524c48b3a596d0bca4a17d55a17d55",
    "656c73666d73797a75d0b982b9a171534c3f302e2d302e2d534c3fb9a171d0b982797a75"
    "666d73656c73",
    "c0bdb6bfbcb5cfcdc5e0ddd7eae8e5bdbbb9555351302e2d302e2d555351bdbbb9eae8e5"
    "e0ddd7cfcdc5bfbcb5c0bdb6",
    "dcdcdbdcdcdbd8d9d9b4bcc68e959c49494a302e2d302e2d49494a8e959cb4bcc6d8d9d9"
    "dcdcdbdcdcdb",
    "a2b1dfa1b2df9cb4db98a6b183aca545c89e31cf9b31cf9b45c89e83aca598a6b19cb4db"
    "a1b2dfa2b1df",
    "b38d4cb48e4cbc9755debe7cb9a171534c3f302e2d302e2d534c3fb9a171debe7cbc9755"
    "b48e4cb38d4c",
    "bdaf6dbdaf6dbeb06ed1c384e6d99eded0967c6f4643371b413519534627afa06ee4d79d"
    "d0c383beb06ebdaf6dbdaf6d",
)
OIL_ROW = ("fec650fec650fcc44fd6a745ad893d836b38735f3560543b4d46394a44394a44394a4439"
           "574d3a705e387964369e7e3bc69b42ecb84bfec650fec650")
SMOOTHIE_ROW = ("fec650fac34fe8b54aa4833c79633763563b4a45394a44394a44394a44394a44394a4439"
                "4a44394a44394a4439584e3a6f5e387560357661358d7239b08b3dcfa244f4be4dfec650")
HASTE_PLUS_ROW = "eddb4c" * 20


def _own_boost(walkspeed: float) -> float:
    """What Hasty Guard (x1.1) and a gifted Hasty Bee (x1.15) make of a base
    speed, told from the speed as Natro does: the base is a whole number."""
    for boost in (1.265, 1.1, 1.15):
        base = walkspeed / boost
        if abs(base - round(base)) * boost < 0.006:
            return boost
    return 1.0


@dataclass
class SpeedBuffs:
    haste: int = 0  # haste stacks, 0-10
    coconut: bool = False  # coconut haste (+10 to the speed before Hasty Guard and gifted Hasty)
    bear: bool = False  # a bear morph (+4, likewise)
    haste_plus: bool = False  # x2
    oil: bool = False  # x1.2
    smoothie: bool = False  # super smoothie, x1.25

    def factor(self, walkspeed: float) -> float:
        """Current speed as a multiple of ``walkspeed`` (speed without buffs)."""
        base = walkspeed + (10.0 * self.coconut + 4.0 * self.bear) * _own_boost(walkspeed)
        return (base / walkspeed * (1.0 + 0.1 * self.haste) * (2.0 if self.haste_plus else 1.0)
                * (1.2 if self.oil else 1.0) * (1.25 if self.smoothie else 1.0))


def _edges(light: np.ndarray) -> np.ndarray:
    """How sharply the picture changes at each pixel, whichever way."""
    return np.minimum(np.hypot(cv2.Sobel(light, cv2.CV_32F, 1, 0, ksize=3),
                               cv2.Sobel(light, cv2.CV_32F, 0, 1, ksize=3)), 80.0)


def buff_bar_rows(height: int) -> int:
    """How many rows from the top :func:`read_speed_buffs` looks at, in a window
    this high."""
    return max(BUFF_ROWS.stop, round((TILE_TOP + 2 * TILE) * height / REF_HEIGHT))


def find_haste_tiles(frame: np.ndarray) -> list[tuple[int, int, int]]:
    """Left edges (x, top, tile size) of tiles showing the haste icon, left to right."""
    h = frame.shape[0]
    scale = h / REF_HEIGHT
    tile = max(8, round(TILE * scale))
    top = round(TILE_TOP * scale)
    pad = max(2, tile // 10)
    band = frame[max(0, top - pad) : top + tile + pad, : round(BAR * scale)]
    if band.shape[0] < tile or band.shape[1] < tile:
        return []
    light = band.astype(np.float32).mean(axis=2)
    if tile != TILE:
        light = cv2.resize(light, None, fx=TILE / tile, fy=TILE / tile,
                           interpolation=cv2.INTER_AREA)
        if light.shape[0] < TILE or light.shape[1] < TILE:
            return []
    match = cv2.matchTemplate(_edges(light), _EDGES, cv2.TM_CCOEFF_NORMED, mask=_LOOKED)
    match[~np.isfinite(match)] = 0.0        # a plain wall
    # best row offset for each x, then peaks at least a tile apart
    best = match.max(axis=0)
    rows = match.argmax(axis=0)
    found = []
    for x in np.argsort(-best):
        if best[x] < MATCH:
            break
        if all(abs(int(x) - fx) >= TILE * 0.8 for fx, _ in found):
            found.append((int(x), int(rows[x])))
    k = tile / TILE
    return sorted((round(x * k), max(0, top - pad) + round(y * k), tile) for x, y in found)


def read_precision(frame: np.ndarray) -> tuple[int, float]:
    """Stacks of Precision (the Precise Bee's rings) the buff bar shows, and the
    seconds they last; (0, 0) if there are none.

    It has no place of its own: the row moves up when a buff before it ends.
    Its purple drains from the top in the 60 seconds since the last full set.
    The first third is behind the pick: until then the answer is 60."""
    k = frame.shape[0] / REF_HEIGHT
    tile, top = max(8, round(TILE * k)), round(TILE_TOP * k)
    pad = max(2, tile // 10)
    band = frame[max(0, top - pad) : top + tile + pad, : round(BAR * k)]
    if band.shape[0] < tile or band.shape[1] < tile:
        return 0, 0.0
    if tile != TILE:
        band = cv2.resize(band, None, fx=TILE / tile, fy=TILE / tile, interpolation=cv2.INTER_LINEAR)
        if band.shape[0] < TILE or band.shape[1] < TILE:
            return 0, 0.0
    light = band.astype(np.float32).mean(axis=2)
    match = cv2.matchTemplate(light, _PICK, cv2.TM_CCOEFF_NORMED, mask=_PICKED)
    match[~np.isfinite(match)] = 0.0
    for at in np.argsort(-match, axis=None)[:5]:
        y, x = divmod(int(at), match.shape[1])
        if match[y, x] < PICK_MATCH:
            break
        # The same dark shape on another colour is another buff.
        r, g, b = np.median(band[y : y + TILE, x + 3 : x + 9], axis=1).T
        # What shines through the drained part can be red: Pepper's big pepper.
        purple = (b > 1.3 * g) & (r > 1.15 * g) & (b > 0.95 * r)
        if purple[-6:-2].all():
            full = 6            # rows from the bottom that are still purple
            while full < TILE and purple[-full - 1]:
                full += 1
            left = 60.0 if full >= TILE - PICK_ROWS else 60.0 * full / TILE
            return read_stacks(frame, round(x / TILE * tile),
                               max(0, top - pad) + round(y / TILE * tile), tile, 0.45), left
    return 0, 0.0


def read_stacks(frame: np.ndarray, x: int, top: int, tile: int, sure: float = COUNTED) -> int:
    """The "xN" stack count in a buff tile's corner; 1 if none is shown.
    From ``sure`` to COUNTED it must match much better than any other."""
    k = tile / TILE
    y0, x0 = top + round(18 * k), x + round(6 * k)
    region = frame[y0 : y0 + round(24 * k), x0 : x0 + round(36 * k)]
    if region.shape[0] < 20 * k or region.shape[1] < 32 * k:
        return 1
    light = region.astype(np.float32).mean(axis=2)
    if tile != TILE:
        light = cv2.resize(light, (36, 24), interpolation=cv2.INTER_AREA)
    # The screen goes red or dark when we're hurt: only what's lighter than
    # its surroundings counts, not how light it is.
    light = light - cv2.GaussianBlur(light, (0, 0), 2.0)
    light /= np.percentile(np.abs(light), 95) + 2
    match = {n: float(np.nan_to_num(cv2.matchTemplate(light, t, cv2.TM_CCOEFF_NORMED)).max())
             for n, t in _STACKS.items()}
    second, best = sorted(match.values())[-2:]
    clear = best >= COUNTED or best >= sure and best > second + 0.2
    return max(match, key=match.get) if clear else 1


def _shows(frame: np.ndarray, row: str, tolerance: int) -> bool:
    """Is this row of pixels in the buff bar?"""
    want = np.frombuffer(bytes.fromhex(row), np.uint8).reshape(-1, 3).astype(np.int16)
    band = frame[BUFF_ROWS].astype(np.int16)
    wide = band.shape[1] - len(want) + 1
    if band.shape[0] == 0 or wide <= 0:
        return False
    fits = np.ones((band.shape[0], wide), dtype=bool)
    for i, colour in enumerate(want):
        fits &= (np.abs(band[:, i : i + wide] - colour) <= tolerance).all(axis=2)
        if not fits.any():
            return False
    return True


def read_speed_buffs(frame: np.ndarray, bear_tolerance: int = BEAR_TOLERANCE) -> SpeedBuffs:
    tiles = find_haste_tiles(frame)
    # Haste is the leftmost running man; a second one is coconut haste.
    return SpeedBuffs(haste=read_stacks(frame, *tiles[0]) if tiles else 0,
                      coconut=len(tiles) >= 2,
                      bear=any(_shows(frame, row, bear_tolerance) for row in BEAR_ROWS),
                      haste_plus=_shows(frame, HASTE_PLUS_ROW, 0),
                      oil=_shows(frame, OIL_ROW, 4), smoothie=_shows(frame, SMOOTHIE_ROW, 4))


WALK_GAP = 0.3  # s between speed asks that still counts as walking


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
        # Seconds a slower reading must last before it's believed. In the
        # field the bar shifts and is hidden so often that one round had 69
        # drops, like 8 stacks to none and back a second later (Dec 22). The
        # walk there can tell for itself (``doubt``, ``believe``); routes can't.
        self.patience = 0.0
        self.doubt: SpeedBuffs | None = None
        self._doubted = 0.0
        # While a route plays, a drop that's believed late is paid back: the
        # walk counted the doubted seconds at the old speed and would stop that
        # much short (Pine Tree and Strawberry's walks home began with old
        # haste and ended in the flower fields, Dec 23). ``owed`` is in
        # seconds of walking at x1; the mover adds it to what's left.
        self.repay = False
        self.owed = 0.0
        # Only seconds spent walking count: the mover asks for the speed
        # every 0.1 s while a key is down, so gaps longer than WALK_GAP are
        # pauses (a jump, a turn, a hook). Live (all19, pine tree) counting
        # the wall clock paid back 8.75 s, about 70 tiles.
        self._walked = 0.0
        self._last_call = None
        self._doubt_reads = 0
        # ``grab`` hands out the newest picture there is, perhaps the last
        # one again (core/glance.py), instead of taking one.
        self.newest_only = False
        self._seen = None
        # On Natro's routes: like its Walk, take every reading as it comes.
        self.at_face_value = False
        self._keys: frozenset = frozenset()     # of the leg we're on

    def start_route(self) -> None:
        """A route begins: read afresh, and count a doubt only from now."""
        self._at = None
        self.owed = 0.0
        self._walked = 0.0
        self._last_call = None
        self._doubted = self.control.now()

    def new_leg(self, keys) -> None:
        """A walk with these keys begins. What an earlier leg in another
        direction fell short can't be made up on this one: that only put us
        off in both."""
        keys = frozenset(keys)
        if keys != self._keys:
            self._keys, self._walked, self.owed = keys, 0.0, 0.0

    def take_owed(self) -> float:
        owed, self.owed = self.owed, 0.0
        return owed

    def _read_now(self, now: float) -> float:
        self.doubt, self.owed = None, 0.0
        try:
            frame = self.grab()
            if frame is not None and frame is not self._seen:
                self._at, self._seen, self._missed = now, frame, False
                self._take(read_speed_buffs(frame))
        except Exception as exc:  # noqa: BLE001 - never let a bad read stop the walk
            log.debug("Couldn't read the speed buffs: %s", exc)
        return self._factor

    def believe(self) -> None:
        """The slower reading in doubt is right after all."""
        if self.doubt is not None:
            self._take(self.doubt)

    def deny(self) -> None:
        """We still walk too fast for it: doubt it for as long again."""
        if self.repay:
            log.debug("Speed drop denied during a route")
        self._doubted = self.control.now()

    def _take(self, buffs: SpeedBuffs) -> None:
        if self.doubt is not None and self.repay:
            new = buffs.factor(self.walkspeed)
            # Never more than the doubt could have lasted on a route.
            walked = min(self._walked, self.patience + 2 * self.every)
            lost = (self._factor - new) * walked
            log.debug("Speed drop believed after %.1f s in doubt (%d reads, %.1f s walking)",
                      self.control.now() - self._doubted, self._doubt_reads, self._walked)
            if lost > 0:
                self.owed += lost
                log.debug("Haste drop believed late: walking %.2f s longer", lost)
        self.doubt = None
        if buffs != self.buffs:
            log.debug(
                "Speed buffs: haste %d%s, walking x%.2f",
                buffs.haste,
                "".join(f" + {name}" for name, on in (
                    ("coconut haste", buffs.coconut), ("bear morph", buffs.bear),
                    ("Haste+", buffs.haste_plus), ("oil", buffs.oil),
                    ("super smoothie", buffs.smoothie)) if on),
                buffs.factor(self.walkspeed),
            )
        self.buffs = buffs
        self._factor = buffs.factor(self.walkspeed)

    def __call__(self) -> float:
        now = self.control.now()
        if self.at_face_value:
            return self._read_now(now)
        if self.doubt is not None and self._last_call is not None \
                and now - self._last_call <= WALK_GAP:
            self._walked += now - self._last_call
        self._last_call = now
        if self._at is None or now - self._at >= self.every:
            try:
                frame = self.grab()
                if frame is None or self.newest_only and frame is self._seen:
                    return self._factor         # no newer picture yet: ask again
                self._at, self._seen = now, frame
                buffs = read_speed_buffs(frame)
                slower = buffs.factor(self.walkspeed) < self._factor - 0.15
                if self.patience and slower:
                    if self.doubt is None:
                        self._doubted = now
                        self._walked = 0.0
                        self._doubt_reads = 0
                        log.debug("Speed in doubt: read haste %d (x%.2f), keeping x%.2f "
                                  "for %.1f s", buffs.haste, buffs.factor(self.walkspeed),
                                  self._factor, self.patience)
                    self._doubt_reads += 1
                    self.doubt = buffs
                    if now - self._doubted < self.patience:
                        return self._factor
                elif buffs.haste == 0 and self.buffs.haste and not self._missed:
                    # The icon can drop out for one read (seen live while the
                    # bar shifts); believe it's gone on the second miss.
                    self._missed = True
                    buffs = self.buffs
                else:
                    self._missed = False
                self._take(buffs)
            except Exception as exc:  # noqa: BLE001 - never let a bad read stop the walk
                self._at = now
                log.debug("Couldn't read the speed buffs: %s", exc)
                self._factor = 1.0  # can't see the bar: walk as before
        return self._factor
