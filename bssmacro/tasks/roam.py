"""Smart AI gathering with the overview camera: one continuous walk.

The older step-by-step gathering looked, picked one token, walked there,
stopped, and looked again; off the edge it stopped and backed up. Here the
keys stay down while the macro looks. A small loop runs about 30 times a
second and only ever changes which keys are held:

* every tenth of a second it reads the screen: where we are, from the pattern
  of the flowers (:class:`~bssmacro.core.groundmosaic.GroundMosaic`) and the
  saturator, where the flowers end (:class:`~bssmacro.core.fieldmap.FieldMap`), and whether
  the ground still moves (a wall, or stuck);
* the token finder looks as often as it can, on its own thread, and its
  finds go into a list of tokens lying in the field;
* the walk is planned through several tokens at once, best ones first,
  inside the field and round obstacles; with no token about it heads for the
  flowers left longest.
"""

from __future__ import annotations

import logging
import math
import queue
import threading
from collections import deque
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

import numpy as np

from .. import constants, materials
from ..core import blooms, layout, vision
from ..core.buffs import read_precision
from ..core.fieldmap import CELL, FieldMap
from ..core.balloons import find_balloons
from ..core.groundmosaic import GroundMosaic
from ..core.lua import ScriptError
from ..core.rings import find_rings, purple_beam, studs_from_us
from ..core.tokens import LASTS, LASTS_ELSE, Token, priorities_for
from .choose import Buffs, Precision, Tours, beside, walk
from .fixed import broken
from .flying import CAMERA, Air, Flower, Flyer, Garden

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

# One side of these drops into another field, so stay farther in.
LEDGE_FIELDS = {"clover": 3, "stump": 3, "mountain top": 3, "cactus": 3}      # squares to stay inside the edge
RIMS = {"stump": 4.0}           # studs of solid ground past the flowers that we may step on for a ring
WHITER = {"cactus": False, "pumpkin": True}     # side by side: which has more white flowers


SHRINK = 1.5        # zoomed in more than this, tokens look too big to be found: below that the model
                    # found 94% as they are, and 91% in the picture shrunk (real pictures)


class Worker:
    """One thread for a whole trip that does one job at a time.

    It used to be a new thread per look. Each opened its own handle for the
    screenshots, and after half an hour Windows had none left (live, Dec 22).
    """

    def __init__(self) -> None:
        self._jobs: queue.SimpleQueue = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        self._busy = False
        self._done = None

    @property
    def idle(self) -> bool:
        return not self._busy

    def _begin(self, *job) -> None:
        self._busy, self._done = True, None
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name=type(self).__name__,
                                            daemon=True)
            self._thread.start()
        self._jobs.put(job)

    def _loop(self) -> None:
        while (job := self._jobs.get()) is not None:
            self._run(*job)
            del job         # it holds a picture

    def _run(self, *job) -> None:
        raise NotImplementedError

    def close(self) -> None:
        """End the thread; one hung in a screenshot ends when that does."""
        if self._thread is not None:
            self._jobs.put(None)
            self._thread.join(1.0)
            self._thread = None
        self._done = None


class Looker(Worker):
    """Runs the token finder on its own thread, one frame at a time."""

    def __init__(self, detector):
        super().__init__()
        self.detector = detector
        self._error: Exception | None = None

    def start(self, frame, tag) -> None:
        self._begin(frame, tag)

    def _run(self, frame, tag) -> None:
        try:
            zoom = tag[3]
            if zoom <= SHRINK:
                self._done = (self.detector.detect(frame), tag)
                return
            # Too close, tokens look too big to be found: look at them from the
            # usual height, and say where they are in the picture as it is.
            h, w = frame.shape[:2]
            ax, ay = vision.view()["player"]
            found = self.detector.detect(vision.shrink(frame, zoom))
            self._done = ([replace(t, x=int(ax * w + (t.x - ax * w) * zoom),
                                   y=int(ay * h + (t.y - ay * h) * zoom)) for t in found], tag)
        except Exception as exc:  # noqa: BLE001 - reported once by poll()
            self._error = exc
            self._done = ([], tag)

    def poll(self):
        """(tokens, tag) of a finished look, once; None while it's working."""
        if self._done is None:
            return None
        done, self._done, self._busy = self._done, None, False
        if self._error is not None:
            log.warning("Token finder failed: %s", self._error)
            self._error = None
        return done


@dataclass
class View:
    """What one look at the screen shows, before we know where it was taken."""

    at: float                   # when the picture was taken
    full: np.ndarray
    card: tuple | None
    health: float | None
    zoom: float                 # how much too close the camera was, as far as we can tell
    others: list                # what else it may be: (zoom, half size as if from above)
    # From here on as it looks from the usual height, half size and flattened.
    flat: np.ndarray
    picture: tuple | None       # as the mosaic compares it
    ground: tuple               # vision.ground_grid
    brown: np.ndarray | None
    saturators: list
    red: float | None
    off: float
    middle: tuple | None = None # studs from us to the middle of stump's round field
    crab: tuple | None = None   # between the Coconut Crab's eyes
    rings: list = field(default_factory=list)   # the Precise Bee's targets, in ``flat``
    beam: tuple | None = None   # (right, up, way, cut off) of the purple ring's beam, if only that shows
    stacks: tuple | None = None # of Precision, and the seconds they last; None if not looked at
    # (right, up, seconds left or None, filled, hues, leaves) of each; None if not looked for
    blooms: list | None = None
    petals: list = field(default_factory=list)  # (right, up, length, plain to tell, hue) of those flying
    balloons: list | None = None    # (right, up) of each; None if not looked for
    told: bool = True           # False: it doesn't show how close the camera was
    copying: float = 0.0        # seconds it took to copy the picture off the screen
    raw: np.ndarray | None = None   # the whole window, where ``full`` isn't (layout.ground)


class Eyes(Worker):
    """Looks at the screen on its own thread, one look at a time.

    While the walk waited for a look, we ran 13 studs blind with the keys
    down: past tokens, and over edges (live, Dec 21).
    """

    def __init__(self) -> None:
        super().__init__()
        self._failing = False

    def start(self, see) -> None:
        self._begin(see)

    def _run(self, see) -> None:
        try:
            self._done = see()
            self._failing = False
        except Exception:  # noqa: BLE001 - the next look may work
            if not self._failing:       # they come eight a second
                log.warning("Couldn't read the screen", exc_info=True)
            self._failing = True
            self._busy = False

    def poll(self) -> View | None:
        if self._done is None:
            return None
        done, self._done, self._busy = self._done, None, False
        return done


@dataclass
class Spot:
    """A token we believe is lying in the field (studs from the saturator)."""

    x: float
    z: float
    kind: str
    conf: float
    first: float
    last: float
    hits: int = 1
    misses: int = 0
    counted: bool = False
    tries: int = 0
    due: bool = False           # we're just running over it
    entry: "Tally | None" = None


@dataclass
class Tally:
    """One token in the trip's count, however often it went out of sight."""

    x: float
    z: float
    last: float
    taken: bool = False


@dataclass
class Trodden:
    """A spot where we picked up a token, or walked over what turned out to be none."""

    x: float
    z: float
    when: float                 # when we picked it up; for a dud, until when it's one
    misses: int = 0             # looks in a row that should have shown something there and didn't

    def near(self, x: float, z: float) -> bool:
        return math.hypot(x - self.x, z - self.z) <= TokenMemory.SAME


def fades_in(s, now: float) -> float:
    """Seconds until a token is gone, by its kind and since when we've known it."""
    left = s.first + LASTS.get(s.kind, LASTS_ELSE) - now
    # Some last longer (a duped one twice as long): what we still see is still there.
    return left if left > 0 else s.last + FADED - now


NOT_LINKED = ("honey", "treat", "token link", "item", *materials.FACES)       # what a Token Link leaves lying (wiki, Dec 2026)
ABILITIES = frozenset(("blue boost", "red boost", "focus", "haste", "bomb", "token link", "inspire",
                       "baby love", "melody", "bear morph", "inflate balloons", "target practice",
                       "generic"))
# Of 180, white is -1. Blue leaves are 113 to 116 in every live picture. Cyan ones (92 to
# 95) and violet ones (131) are petals of their own, with another buff, and passed for blue.
HUES = {"red": (-15, 14), "blue": (104, 124), "white": (-1, -1)}


LEAF = {"red": 0, "blue": 114, "white": -1}       # ... and where a flying petal is looked for


def is_hue(hue: int, colour: str) -> bool:
    """Whether a leaf of this hue (core/blooms.py) is of this colour."""
    low, high = HUES[colour]
    if hue < 0 or colour == "white":
        return hue < 0 and colour == "white"
    return low <= hue <= high or low <= hue - 180 <= high


FOR_QUEST = 150     # priority of what a quest counts, as a Token Link's, which takes those too
FADED = 1.0         # seconds one past its time is still believed in after we last saw it


class TokenMemory:
    """Matches one look's tokens with the last ones', so each counts once."""

    SAME = 3.0          # studs apart that still counts as the same token
    TOUCH = 2.0         # this close to it, we've picked it up
    FORGET_LOOKS = 6    # looks without it, though it should be in view. Nobody else can take our tokens, and
                        # on film one in four that two looks had missed showed again (Dec 22-23)
    SURE = 0.6          # how much of our trust in a token is left after each look in a row without it: on
                        # film one we just saw showed again in 2 of 3 cases, after one look without it in
                        # 1 of 3, after three in 1 of 7. Half of all we went for was long gone
    WORTH_A_LOOK = frozenset(("token link", "target practice"))     # except in these: they come first (andrew),
                        # and one that's there after all brings more than the walk costs
    PLAIN = 0.75        # confidence from which one look is enough to go for a link, which is gone after 4 s:
                        # of 23 such finds in 1024 pictures (Dec 21-22) 16 were links, 5 other tokens and 2
                        # bees; below it 2 in 3 were bees and signs
    DUD_SECONDS = 45.0  # walked over it and it's still there: not a token
    GONE = 2            # looks in a row without the one we picked up, and we have it: what shows there
                        # later has just fallen there. It passed for the old one, and then for a dud, and
                        # all that fell round it was left lying for 45 s: 3% of our pickups (simulator)
    LIFE = 12.0         # seconds out of sight after which it's another token

    def __init__(self):
        self.spots: list[Spot] = []
        self.walked: list[Trodden] = []         # what we picked up
        self.duds: list[Trodden] = []
        self.tally: list[Tally] = []                            # every token of the trip, once

    def count(self, s: Spot) -> bool:
        """Put a token seen in two looks in the trip's count. False if it was
        there already: one lost from sight for a moment is still the same."""
        s.counted = True
        same = [t for t in self.tally if not t.taken and s.first - t.last < self.LIFE
                and math.hypot(t.x - s.x, t.z - s.z) <= self.SAME]
        s.entry = min(same, key=lambda t: math.hypot(t.x - s.x, t.z - s.z), default=None)
        if s.entry is None:
            s.entry = Tally(s.x, s.z, s.last)
            self.tally.append(s.entry)
            return True
        s.entry.last = s.last
        return False

    @property
    def apart(self) -> tuple[int, int]:
        """Separate tokens seen this trip, and how many of them we took."""
        return len(self.tally), sum(t.taken for t in self.tally)

    def look(self, found: list[tuple[float, float, Token]], now: float, in_view,
             taken: float | None = None) -> None:
        """``found`` was on screen at ``taken`` (default: ``now``)."""
        taken = now if taken is None else taken
        self.duds = [d for d in self.duds if d.when > now]
        # Tokens hang in the air a moment after we touch them, so only one that
        # is still there a second later is something else: a sign, a glow.
        self.walked = [w for w in self.walked if now - w.when < 6.0]
        for t in (*[w for w in self.walked if w.misses < self.GONE], *self.duds):
            if any(t.near(x, z) for x, z, _tok in found):
                t.misses = 0
            elif in_view(t.x, t.z):
                t.misses += 1
        self.duds = [d for d in self.duds if d.misses < self.FORGET_LOOKS]      # a sign would still be there
        free = list(self.spots)
        for x, z, tok in sorted(found, key=lambda f: -f[2].confidence):
            if any(d.near(x, z) for d in self.duds):
                continue
            mine = [w for w in self.walked if w.misses < self.GONE and w.near(x, z)]
            if mine:
                if any(taken - w.when > 1.0 for w in mine):
                    self.duds.append(Trodden(x, z, now + self.DUD_SECONDS))
                    self.tally = [t for t in self.tally if not t.taken or now - t.last > 6.0
                                  or math.hypot(x - t.x, z - t.z) > self.SAME]
                continue
            near = min(free, key=lambda s: math.hypot(s.x - x, s.z - z), default=None)
            if near is not None and math.hypot(near.x - x, near.z - z) <= self.SAME:
                free.remove(near)
                near.x, near.z = (near.x + x) / 2, (near.z + z) / 2
                near.last, near.misses, near.hits = now, 0, near.hits + 1
                if near.entry is not None:
                    near.entry.x, near.entry.z, near.entry.last = near.x, near.z, now
                if tok.confidence >= near.conf:
                    near.kind, near.conf = tok.kind, tok.confidence
            else:
                self.spots.append(Spot(x, z, tok.kind, tok.confidence, now, now))
        for s in free:
            if in_view(s.x, s.z):
                s.misses += 1
        self.spots = [s for s in self.spots
                      if s.misses < self.FORGET_LOOKS and fades_in(s, now) > 0]

    def sure(self, s) -> float:
        """How sure we are that it still lies there, next to one we see right now."""
        if not isinstance(s, Spot) or s.kind in self.WORTH_A_LOOK:      # what flies counts its own looks
            return 1.0
        return self.SURE ** s.misses

    def enough(self, s: Spot) -> bool:
        """Have we seen it often enough to go for it? A third of what the finder
        reports isn't in the same spot a look later, however sure it was: a bee
        flying by (stump film, Dec 21). Turning for those cost us real tokens."""
        return s.hits >= 2 or s.kind == "token link" and s.conf >= self.PLAIN

    def touched(self, x: float, z: float, now: float,
                was: tuple[float, float] | None = None) -> list[Spot]:
        """Tokens picked up on the way from ``was`` (default: right here) to
        (x, z). With haste we run 3 studs and more between two checks."""
        got = [s for s in self.spots if beside((s.x, s.z), was or (x, z), (x, z)) <= self.TOUCH]
        if got:
            self.spots = [s for s in self.spots if s not in got]
            self.walked += [Trodden(s.x, s.z, now) for s in got]
            for s in got:
                if s.entry is not None:
                    s.entry.taken, s.entry.last = True, now
        return got


def way_out(came: list[tuple[float, float]], is_safe) -> list[tuple[float, float]]:
    """The corners of the way we ``came`` into the field, backwards: from the
    first safe spot in it to where we landed. Empty if we landed on a safe
    spot, or if our place jumped on the way, so we can't say how we came.

    Straight back from the nearest edge, a rock or a plant beside the field
    held us and the way home began up to 50 studs off (simulator)."""
    into = next((i for i, p in enumerate(came) if is_safe(*p)), 0)
    way = came[into::-1] if into else []
    if any(math.dist(a, b) > 12.5 for a, b in zip(way, way[1:])):
        return []
    i, points = 0, way[:1]
    while i < len(way) - 1:         # leave out where we went round in a ring
        i = max((j for j in range(i + 1, len(way)) if math.dist(way[i], way[j]) < 2.5),
                default=i + 1)
        points.append(way[i])
    return _corners(points)


def _corners(points: list[tuple[float, float]], off: float = 1.5) -> list[tuple[float, float]]:
    """``points`` without those that lie within ``off`` of the line between others."""
    if len(points) < 3:
        return points
    (ax, az), (bx, bz) = points[0], points[-1]
    long = math.hypot(bx - ax, bz - az) or 1.0
    away = [abs((x - ax) * (bz - az) - (z - az) * (bx - ax)) / long for x, z in points]
    k = max(range(1, len(points) - 1), key=away.__getitem__)
    if away[k] <= off:
        return [points[0], points[-1]]
    return _corners(points[:k + 1], off)[:-1] + _corners(points[k:], off)


class Roamer:
    """One field visit's continuous walk (see the module notes)."""

    TICK = 0.03
    LOOK_EVERY = 0.1
    LOST_PLACE = 7.0        # seconds without knowing our place before giving up (longer with flowers)
    LATE = 0.15             # seconds from a key press until the picture shows it, to begin with: too long
                            # costs a step, too short an edge (3 trips of 85 lost at 0.06, 1 at 0.15)
    PICTURE = 0.04          # ... of which this much is the picture's own way to us
    LATES = tuple(n * 0.02 for n in range(11))      # ... and what it may turn out to be
    FIRST = 1.0             # seconds to wait for the first look before walking all the same
    STOPPED = 0.2           # seconds after letting go of the keys by which we surely stand still
    CLIMBS = 3              # jumps at the edge of the field before it counts as a wall
    STALE = 0.15            # seconds over 0.3 that a picture may be old before we mind the edge for it
    OLD = 0.3               # share of the way walked since the last picture we may be off by
    LOST_WAY = 1.5          # ... and before we stop going for tokens and make for the middle
    CLOSE = 1.25            # zoomed in more than this, something stands over the camera
    PLAINER = 0.1           # how much better a look must fit for us to change our mind on that
    FIND = 1.7              # ... and more than this, too little is in sight to look for tokens
    RINGS = 1.5             # ... and more than this for the precise rings: seen well at 1.45
    NOT_OUT = 1.05          # the camera isn't zoomed out all the way if every look is this close
    ZOOM_LOOKS = 6          # ... for this many in a row, all alike (a plant pushes it in and out)
    ZOOM_SECONDS = 1.0      # then zoom out for so long
    BLIND = 0.7             # seconds without a look before we stop and wait for one
    BLIND_OUT = 12.0        # ... and before giving up on the trip
    STUCK = 0.5             # seconds the walk may hang with keys down before they're let go for it
    LOST_SECONDS = 5.0      # no flowers anywhere for this long: we died or were moved
    LEANING = 2.0           # flowers whose middle is nearer than this many studs lie all round us
    CLOSED_IN = 2.0         # zoomed in this far there may be no flowers to see (a giant mushroom's cap)
    DIM = 6.0               # studs round where the camera closed in and we lost our place to keep off
    WAIT = 1.5              # seconds we stand waiting for a look that tells our place
    WRONG = 0.45            # red share this far from a red or blue field's own: we never got there
    DAY = 170               # how bright the brightest tenth of the ground is, or it's night
    ARRIVALS = 20           # clear looks by day that settle that
    SURE_WAY = 15.0         # studs to where the field's middle should be that tell which way it is
    ELSEWHERE_SECONDS = 4.0 # other flowers round us for this long: we fell off a ledge
    SNAIL_REACH = 32.0      # studs to keep from the middle of the stump snail; its hits kill
    CRAB_REACH = 34.0       # studs to keep from the Coconut Crab: one hit takes 9/10 of our health
    CRAB_CLAWS = 12.0       # studs from its eyes to the middle of what it reaches
    SHELL = 25              # brown blocks on the flowers that make a snail
    ELSEWHERE = 0.55         # a look that fits the map less than this wasn't taken there
    LOST_FIT = 0.8          # ... nor less than this, once we've been lost for a second
    STRANGE = 0.35          # how much redder or bluer than ours flowers are that aren't ours
    FALLEN = 0.45           # ... and by this much for seconds on end, we're in another field
    BARE = 0.04             # share of flowers under which a look can't tell our place
    LOPSIDED = 12.0         # studs from the middle of the flowers in sight that mean we're near an edge
    BY_EDGES = 0.5          # seconds lost before the field's edges will do to tell our place
    HIVES = 0.1             # honey-gold in the upper screen when we stand by the hives
    LITTLE = 2.5            # seconds lost before a map of a few looks is thrown away
    UNMOVED = 0.9           # how alike two looks in a row are when nothing moved
    NO_USE = 4              # goes at walking out from under a leaf before another way is tried
    GOOD_LOOKS = 5          # clear looks after which the map is worth keeping
    BEARINGS = 20.0         # seconds without that many: this isn't the field (at most 11, simulator)
    ROOM = 60               # squares of field we must know to walk about on it
    ASIDE = 2.0             # studs beside a corner or token that still count as on the way
    BAR_EVERY = 1.0         # seconds between looks at the stacks in the buff bar
    BALLOONS_EVERY = 1.0    # seconds between looks for balloons over the field
    BALLOON_STAYS = 8.0     # seconds one is remembered for: light and leaves cover their bars
    SHADE = 20.0            # studs from its middle within which a balloon takes in pollen (five flowers)
    UNDER = 1.5             # what a token is worth more for each balloon it lies by: on a blue hive the
                            # balloons made 85% of the honey, tokens and flowers the rest (live, Dec 25)
    LEAN = 0.4              # ... and flowers, whose worth is 1 at most, when no token is about
    BY_BALLOONS = {"blue": 1.0, "mixed": 0.5}   # share of that by the hive's colour: a mixed one has
                            # fewer bees for them (a guess), and red and white ones don't live on them
    IN_THE_MIDDLE = frozenset(("red",))     # hives that keep to the middle of the field when no token
                            # is about: flames only pay near us, and red boosters hardly leave it
                            # (data/pro_footage); Revolution's red setup is in the centre too
    MANY = 3                # balloons that count
    BLOOMS_EVERY = 0.5      # seconds between looks for blooms
    BLOOM_EVERY = 0.2       # ... while we're popping one
    HOLD = 0.3              # seconds a heading is kept before a mere correction
    COVERED = 2.0           # seconds to stand at a bloom without knowing our place
    BY_RING = 8.0           # studs from the last ring of a set within which to take tokens before going on
    RIM_SECONDS = 1.5       # a step onto the rim takes less
    BRAKING = 6.0           # studs we run on after a key comes up, with haste
    STEP_IN = 2.0           # studs from its middle to walk to on such a ring
    BEYOND = 8.0            # studs past where a ring's beam goes out of sight at which to look for it
    ON_IT = 5.0             # this near its middle is on it, when we stand there
    RUN_OVER = 1.8          # studs beside our way that a token may lie and still be picked up for sure
    SWITCH = 1.2            # how much better another token must be to turn off for it
    FIRST_RATE = 100        # tokens with a priority over this are worth turning off for at once
    FADE_SLACK = 0.3        # seconds a token may last longer than we think
    ARRIVE = 1.2            # studs from a corner that counts as there
    SWEEP = 18.0, 45.0      # studs to walk to fresh flowers when no token is about
    PART = 12.0             # studs from us that count as having been in a part of the field
    LEFT = 25.0             # seconds after which a part we haven't been in begins to pull,
    PART_EVERY = 1.0        # seconds between looks for the part that pulls most
    PULL = 1.0              # ... and what it's worth after as many again (a token of 100 is 1),
    MOST = 3.0              # ... growing on up to this: there's always one more token here first
    WAY = 60.0              # seconds of our way that are kept to tell
    OFF_SECONDS = 8.0       # this long off the field without finding back: give up
    CAME = 15.0             # seconds from the first step that the way into the field is remembered
    OUT_SECONDS = 6.0       # ... and this long at most walking it back out
    NEAR = 4.0              # studs from the start of the way home that will do to begin it
    HOME_SECONDS = 12.0     # at most this long walking back to where the route home starts
    STAND_SECONDS = 10.0    # ... and then this long standing still until a look shows our place
    BACK = 45.0             # studs from there that are still walked when we know our place: cactus'
                            # route ends beside the field, and we stop inside its edge
    SURE = 0.7              # ... and be there only if we knew our place this short ago
    DASH_SECONDS = 4.0      # ... the last of them past the snail or the crab if need be
    PATIENCE = 8.0          # seconds a drop in haste is doubted, unless the walking shows it
    FAST = 40.0             # studs a second from which we keep another square off the edge
    STUCK_SECONDS = 4.0     # keys down this long without getting anywhere: do something else

    def __init__(self, game: "Game", trip, field: str, coverage, looker=None, detector=None,
                 rng=None, counters=None, eyes=None, pattern=None):
        self.game, self.trip, self.rng = game, trip, rng
        self.pattern = pattern                      # a fixed one to walk (tasks/fixed.py), or None
        trip.idle = 0.0
        self.ai = game.cfg.ai
        self.mover, self.inp = game.mover, game.inp
        self.paused = 0.0                           # s we stood in a menu: they don't count
        self.now = lambda: game.control.now() - self.paused
        w, d = constants.FIELDS[field]["size"] if field in constants.FIELDS else (24, 24)
        k = constants.STUDS_PER_FLOWER
        self.field = field
        self.crabby = field == "coconut" and self.ai.dodge_crab
        # Squares to stay inside the edge: a step of 2 studs was too little
        # for how well we know our place (pumpkin and cactus, Dec 22).
        self.margin = LEDGE_FIELDS.get(field, 2)
        self.rim = RIMS.get(field, 0.0)
        self.rimmed = -math.inf                     # when we last meant to step on it
        self.map = FieldMap((w * k, d * k), self.margin, WHITER.get(field),
                            constants.FIELDS[field]["color"] if field in constants.FIELDS else None,
                            ledge=field == "clover")
        self.coverage = coverage
        self.looker = looker or Looker(detector)
        self.eyes = eyes or Eyes()
        self.memory = TokenMemory()
        self.precision = getattr(game, "precision", None) or Precision()    # stacks outlast a trip
        self.precision.new_trip()
        game.precision = self.precision
        self.air, self.garden = Air(), Garden()     # what flies, and the blooms
        self.popped = 0                             # blooms that did, as far as the log has it
        self.sought = -math.inf                     # when we last looked for those
        self.balloons: list[tuple[float, float, float]] = []    # (x, z, when seen) over the field
        self.floated = -math.inf                    # when we last looked for them
        self.by_balloons = self.BY_BALLOONS.get(self.ai.hive_color, 0.0) if self.ai.balloons else 0.0
        self.central = self.ai.hive_color in self.IN_THE_MIDDLE
        self.shaded: list[float] = []               # how many we were by, look by look
        self.hues: tuple = ()                       # colours of petals that may be flying
        self.tours = Tours()
        self.targets: list = []                     # rings we're walking to
        self.barred = -math.inf                     # when we last read the buff bar's stacks
        self.prio = priorities_for(self.ai) | materials.priorities(game.cfg, field)
        self.buffs = Buffs(constants.FIELDS.get(field, {}).get("color"))
        self.passed: set[int] = set()               # tokens passed over as they add little
        self.lately: deque = deque()                # (when, x, z) of our way of late
        self.part = -math.inf                       # when we last looked which part to go to
        self.away: Spot | None = None               # fresh flowers in another part of the field
        self.bound = False                          # ... and whether we mean to get there
        self.roamed: list[float] = []               # shares of the field we were in within a minute
        self.counters = counters
        self.path: list[tuple[float, float]] = []
        self.goal: Spot | None = None
        self.held: set[str] = set()
        self.key_lock = threading.Lock()
        self.dropped: float | None = None           # when the keys were let go because we hung
        self.heading = (0, 0)                       # right/left, up/down: -1, 0 or 1
        self.turned = float("-inf")                 # when it last changed
        now = self.now()
        self.last_step = self.begun = now
        self.last_look = float("-inf")
        self.mosaic = GroundMosaic()                # the field's pattern, to tell where we are
        self.middles: deque = deque(maxlen=25)      # where stump's middle was seen
        self.says: tuple | None = None              # how far off the saturator says we are
        self.tracked = False                        # whether the last look showed our place
        self.tracked_at = now
        self.settled: tuple[float, float] | None = None     # where we stood still and saw our place
        self.start: tuple[float, float] | None = None   # where the saturator stands
        # Where we landed, if that's not where it stands: a pattern puts it elsewhere.
        self.landed: tuple[float, float] | None = (0.0, 0.0) if pattern and pattern.sprinklers else None
        self.arrive = constants.FIELDS.get(field, {}).get("arrive")
        self.usual: tuple[float, float] | None = None   # where the route usually leaves us
        self.home = constants.FIELDS.get(field, {}).get("home", (0.0, 0.0))    # the way home, from there
        self.gone = (0.0, 0.0)                      # all our steps added up, never corrected
        self.trail: deque = deque([(now, 0.0, 0.0)], maxlen=80)     # ... and when
        self.gone_then = (0.0, 0.0)                 # as of the last look
        self.since = (0.0, 0.0)                     # how far we've come since the last look
        self.late = self.LATE
        self.behind = 0.0, 0.0          # what the last look didn't show yet of our steps
        self.lates = np.array([5.0 * abs(t - self.LATE) / 0.02 for t in self.LATES])
        self.fix: tuple | None = None               # when and where a look last showed our place
        self.slid: dict[int, tuple] = {}            # where the last look puts us if held left/right (0), up/down (1)
        self.keys_at = now                          # when the held keys last changed
        self.slow = 0                               # looks that say a drop in speed is real
        self.unread = 1.0, 1.0, 0.0                 # haste shown, how much more our steps show, and the last did
        self.pace = 1.0                             # how fast we really walk, to how fast we should
        self.newest: np.ndarray | None = None       # the last look's picture
        self.closed_at = float("-inf")              # when the camera was last pushed in close
        self.lost_from: tuple | None = None         # where we were when we last lost our place
        self.dim: list[tuple[float, float]] = []    # where that's down to the camera
        self.began_under = False                    # did the first look have a leaf over it?
        self.drifted = False                        # is where we landed no longer where we think?
        self.good_looks = 0                         # clear ones that showed our place
        self.placed_looks = 0                       # ... those with the camera a step too close as well
        self.by_edges: tuple[float, float] | None = None    # how far off its edges put us, last look
        self.been_in = False                        # on the field, whether or not we landed on it
        self.no_bearings = now                      # when we last had enough of those
        self.fitting = 0.0                          # how well they usually fit the mosaic
        self.golds: deque = deque(maxlen=12)            # honey-gold in each look without our place
        self.under: tuple[float, float] | None = None   # where we walk to from under a leaf
        self.under_legs = 0                             # how often that has changed nothing in sight
        self.under_view: np.ndarray | None = None       # the flowers in sight when we set out
        self.under_way = 0.0, 0.0                       # which way it was
        self.lost_way = 0                           # spots walked to, not knowing our place
        self.clear: list[tuple[float, float]] = []  # places we knew, with nothing over the camera
        self.odd = 0                                # looks in a row that fit the flowers but not the map
        self.strange = 0                            # looks in a row the saturator disagreed
        self.snail_at = float("-inf")
        self.looked_before = now
        self.look_done = now                        # when the last look was finished
        self.blind = False                          # standing still for want of one
        self.pictured: tuple | None = None          # the last look's picture and zoom
        self.step_seen: tuple | None = None         # (walked, should have walked) since then
        self.still = self.sliding = 0               # looks in a row held up; or held one way and sliding
        self.hopped = False                         # did we jump the last time something held us?
        self.climbs = 0                             # jumps in a row to get back up onto the field
        self.flowerless: float | None = None
        self.had_flowers = False
        self.signs: deque = deque(maxlen=9)         # red share of the flowers, newest looks
        self.first_signs: list = []
        self.zoomed = 1.0, 0                        # how close the camera is, and for how many looks
        self.zooming: float | None = None           # since when we zoom out
        self.zoom_outs = 0
        self.wrong_size = False                     # was the map drawn from too close by?
        self.arrivals: list[float | None] = []      # red share of the flowers in the first clear looks
        self.fallen: tuple | None = None            # since when they are another field's, looks, places known
        self.card_at = float("-inf")
        self.off_since: float | None = None
        self.off_looks = 0
        self.fixes: deque = deque(maxlen=11)         # where the saturator was seen
        self.edge: float | None = None              # studs to the edge we're walking at
        self.replan = True
        self.homing = False                         # the trip is over: back to the start
        self.came: list[tuple[float, float]] = []   # the way we walked in from where we landed
        self.way_back: list[tuple[float, float]] = []   # ... out again, if that's beside the field
        self.out: list[tuple[float, float]] | None = None   # ... what's left of it, walking it
        self.dash = False                           # ... whatever stands there
        self.elsewhere: float | None = None         # since when nothing fits our map
        self.anchor = (now, *self.mover.offset)     # where we were when we last got anywhere

    # ------------------------------------------------------------- walking
    def _keys(self, want: set[str]) -> None:
        """Hold exactly ``want``: new keys go down before old ones come up."""
        if self._count():
            return              # that was decided before the walk hung
        with self.key_lock:
            down, up = sorted(want - self.held), sorted(self.held - want)
            if down:
                self.inp.keys_down(down)
            if up:
                self.inp.keys_up(up)
            if down or up:
                self.keys_at = self.now()
            self.held = set(want)
            self.mover.held = tuple(sorted(want))

    def _let_go_if_stuck(self, done: threading.Event) -> None:
        """Until ``done``, on a thread of its own: let go of the keys when the
        walk hangs. Live (lap 24, Dec 24) it hung for up to 4 seconds with the
        keys down, which is 100 studs: off the field, with our place lost."""
        while not done.wait(0.05):
            with self.key_lock:
                if self.held and self.dropped is None and self.now() - self.last_step > self.STUCK:
                    self.inp.keys_up(sorted(self.held))
                    self.dropped = self.now()       # the walk counts it when it goes on

    def _count(self) -> bool:
        """Add the walking since the last count to our position. True if it
        hung meanwhile: then we stand still now."""
        with self.key_lock:
            now, dropped, self.dropped = self.now(), self.dropped, None
            dt = min(0.6, (dropped or now) - self.last_step)        # a pause isn't walking
            self.last_step = now
        self._add(now, dt)
        if dropped is not None:
            log.info("The walk hung with keys down; they were let go after %.1f s.", dt)
            self._keys(set())       # a pause may have put them down again
            self.replan = True
        return dropped is not None

    def _add(self, now: float, dt: float) -> None:
        if not self.held and self.ai.precise and self.precision.staying(now):
            self.trip.stayed += dt      # we mean to: that isn't being stuck
        elif not self.held:
            self.trip.idle += dt
        elif (self.goal is None or self.goal is self.away) and not self.targets and not self.homing \
                and self.pattern is None:
            self.trip.aimless += dt
        if self.held and dt > 0:
            x, z = self.mover.offset
            self.mover.moved(self.held, dt * self._factor() * self.pace)
            self.gone = (self.gone[0] + self.mover.x - x, self.gone[1] + self.mover.z - z)
        self.trail.append((now, *self.gone))

    def _gone_at(self, when: float) -> tuple[float, float]:
        """``gone`` as it was a moment ago."""
        later = self.trail[-1]
        for t, x, z in reversed(self.trail):
            if t <= when:
                k = (when - t) / (later[0] - t) if later[0] > t else 0.0
                return x + (later[1] - x) * k, z + (later[2] - z) * k
            later = (t, x, z)
        return later[1], later[2]

    def _been(self, when: float) -> tuple[float, float]:
        """Where the game had us at ``when``, which is where we pick things up.

        The mover puts us right by each picture as if the game had followed
        every key at once. The picture shows us ``late`` of our keys, though,
        most of it the game's own delay: at 50 studs a second and four turns
        a second, the two are 5 studs apart as often as not."""
        x, z = self._gone_at(when - max(0.0, self.late - self.PICTURE))
        at = self.mover.offset
        return at[0] + self.behind[0] + x - self.gone[0], at[1] + self.behind[1] + z - self.gone[1]

    def _go(self) -> None:
        if self.pattern is not None and not self.homing and self.pattern.waiting(self.now()):
            self._keys(set())
            self.replan = True      # until it goes on
        elif not self.path and self.out is None and not self.homing and self.ai.precise \
                and self.pattern is None and self.precision.staying(self.now()):
            self._keys(set())
            self.replan = True      # until the second is over
        else:
            self._steer()

    def _steer(self) -> None:
        """Hold one of the eight headings until it has taken us where it can.

        Live, Dec 21, aiming anew at every tick meant 6-7 key changes a
        second. A heading now stays until its leg is walked, and being a stud
        or so to the side of a corner is close enough: tokens are picked up
        from 2.5 studs away.
        """
        x, z = self._run_on()
        while self.path:
            dx, dz = self.path[0][0] - x, self.path[0][1] - z
            hx, hz = self.heading
            n = math.hypot(hx, hz)
            ahead = (dx * hx + dz * hz) / n if n else math.inf
            aside = abs(dx * hz - dz * hx) / n if n else math.inf
            # Just past it is there too, but a spot farther behind is a reason
            # to turn round: taking it for done ran us straight on over the edge.
            past = -6.0 if len(self.path) > 1 else -3.0
            if math.hypot(dx, dz) <= self.ARRIVE \
                    or (past <= ahead <= 0.3 and aside <= self.ASIDE):
                self.path.pop(0)
                continue
            if n and ahead > 0 and aside <= self.ASIDE:
                break                                   # this heading gets us there
            if n and hx and hz and dx * hx > self.ASIDE and dz * hz > self.ASIDE:
                break                                   # the diagonal still helps both ways
            want = (0 if abs(dx) <= self.ASIDE else int(math.copysign(1, dx)),
                    0 if abs(dz) <= self.ASIDE else int(math.copysign(1, dz)))
            if want == (0, 0):
                want = (int(math.copysign(1, dx)), 0) if abs(dx) > abs(dz) \
                    else (0, int(math.copysign(1, dz)))
            if want != self.heading:
                # A correction can wait a moment; leaving the field can't.
                # So can't turning off where this leg ends: holding on ran us 15
                # studs past a token in haste, and back, and past it again, 50
                # times a minute live (Dec 22) and for 4 seconds round one token.
                over = hx and dx * hx <= self.ASIDE or hz and dz * hz <= self.ASIDE
                if n and not over and self.now() - self.turned < self.HOLD and self._clear_ahead():
                    break
                self.heading, self.turned = want, self.now()
            break
        if not self.path:
            self.replan = True
            if self.goal is not None:
                # As near as the edge lets us and still not picked up: without
                # this we stood there until the token went away.
                # At a bloom a quest wants we're meant to stay till it pops.
                self.goal.tries += self.goal is not self.garden.one
                self.goal = None
            if self.held and not self._clear_ahead(6.0):
                self._keys(set())       # better a short stop than over the edge
            return
        # The older the last picture, the less we know where we are: with looks
        # a second apart we ran off clover's edge (Dec 22).
        # Three to four a second is as fast as they come, and none of those is late:
        # stopping for them, we stood still 7 seconds a minute on sunflower (simulator).
        old = self.now() - self.looked_before - 0.3
        if old > self.STALE and self.map.is_safe(x, z) \
                and not self._clear_ahead(self.OLD * max(self.mover.walkspeed, self._speed()) * old):
            self._keys(set())
            return
        # The last look didn't tell our place, but shows an edge that way: held up
        # by a rock we thought ourselves 26 studs on, turned round, and walked off
        # spider (simulator). Wait for a look that tells, or make for the flowers.
        if self.out is None and not self.tracked and self.good_looks >= self.GOOD_LOOKS \
                and self.map.flower_share >= self.BARE \
                and self.map.edge_ahead(self.heading, 7.0 + 0.3 * self._speed()) is not None:
            way = self._flowers_way() if self.now() - self.tracked_at > self.LOST_WAY else None
            far = 0.0
            if way is not None:
                self.goal, self.path = None, [self._on_from_look(way)]
                far = (self.path[0][0] - x) * way[0] + (self.path[0][1] - z) * way[1]
            if far <= 0.0 or self.now() - self.closed_at > 1.0 \
                    and self.now() - self.tracked_at < self.LOST_WAY + self.WAIT:
                self._keys(set())
                return
            # Right under a cap no look will tell our place, and the "edge" was a
            # few gathered flowers: we stood there until the trip was given up
            # (mushroom, simulator). All that's in sight is near, so go to it.
            # Nor does waiting on help: under a palm in coconut the camera didn't
            # read as closed in, and we stood there for five seconds (simulator).
            self.heading = tuple(int(math.copysign(1, w)) if abs(w) > 0.38 else 0 for w in way)
            self.turned = self.now()
        hx, hz = self.heading
        self._keys({k for k, on in (("d", hx > 0), ("a", hx < 0), ("w", hz > 0), ("s", hz < 0))
                    if on})

    def _run_on(self) -> tuple[float, float]:
        """Where a key pressed now takes over. With haste that is 4 studs and
        more past where the last picture has us, and turning only once we were
        there took us over spider's edge (simulator, Dec 22) and 6 studs past
        the last safe square on cactus (live)."""
        # We count our steps from the moment a key goes down. The last picture
        # showed us without the steps the game still owed us then.
        x, z = self.mover.offset
        # That's the last one that told our place: by a later one that didn't, a
        # turn just before it counted twice, and we took ourselves for 8 studs
        # short of where we were and ran over spider's edge (simulator).
        seen = self.looked_before if self.fix is None else self.fix[0]
        if self.fix is not None and self.trail[0][0] > seen - self.late:
            # Too long ago to look it up, but owed all the same: with no picture
            # for 2 s we stood by strawberry's walk home and took ourselves for
            # 5 studs off it, and bamboo's began 7 off (simulator).
            return x + self.behind[0], z + self.behind[1]
        now, then = self._gone_at(seen), self._gone_at(seen - self.late)
        return x + now[0] - then[0], z + now[1] - then[1]

    def _how_late(self, now: float, at: tuple[float, float]) -> None:
        """Learn how long the game takes to act on a key and show it: which
        delay makes our steps fit the way the last two looks say we went. It
        is different on every PC, and 0.04 s wrong costs a tenth of the tokens."""
        was, self.fix = self.fix, (now, *at)
        if was is None or not 0.0 < now - was[0] < 0.6 or now - self.keys_at > 1.0:
            return
        off = []
        for late in self.LATES:
            a, b = self._gone_at(was[0] - late), self._gone_at(now - late)
            off.append(math.hypot(at[0] - was[1] - b[0] + a[0], at[1] - was[2] - b[1] + a[1]))
        if max(off) - min(off) > 1.0:           # we turned: it shows
            self.lates = self.lates * 0.97 + np.minimum(off, 8.0)
            self.late = self.LATES[int(np.argmin(self.lates))]

    def _clear_ahead(self, studs: float = 9.0) -> bool:
        """Whether the way we're heading stays inside the field that far."""
        x, z = self.mover.offset
        n = math.hypot(*self.heading) or 1.0
        return all(self.map.is_safe(x + self.heading[0] / n * d, z + self.heading[1] / n * d)
                   for d in (studs / 3, studs * 2 / 3, studs))

    def _way_is_safe(self) -> bool:
        """Whether the next part of the path is still inside the field."""
        at, left = self.mover.offset, 16.0
        for p in self.path:
            d = math.hypot(p[0] - at[0], p[1] - at[1])
            part = min(1.0, left / d) if d else 1.0
            if not self.map.clear(at, (at[0] + (p[0] - at[0]) * part, at[1] + (p[1] - at[1]) * part)):
                return False
            left -= d
            at = p
            if left <= 0:
                break
        return True

    # ------------------------------------------------------------- looking
    def _see(self) -> View:
        """Take a picture and read all that doesn't need our position. This
        runs on the eyes' thread, so it only reads what never changes."""
        begun = self.now()
        raw = self.game.grab()
        copying = self.now() - begun
        full = layout.ground(raw)
        at = begun + copying / 2
        # Half the pixels each way is plenty for everything but the tokens,
        # and four times as quick.
        frame = full[::2, ::2] if full.shape[1] >= 1600 else full
        whole = vision.clear_haze(vision.flatten(frame, whole=True))
        flat = vision.above_hotbar(whole)
        (zoom, *others), told = vision.zooms_told(flat)
        view = View(at, full, vision.info_card(frame),
                    vision.health(raw) if self.field == "stump" else None,
                    zoom, [(z, flat) for z in others], *self._read(flat, zoom), told=told,
                    copying=copying, raw=raw)
        if self.ai.precise and zoom < self.RINGS:
            if self.precision.ours(begun):
                rings = find_rings(whole, zoom)
                view.rings = [(*studs_from_us(r, whole.shape[:2], zoom), r.colour) for r in rings]
                if not any(r.colour == "purple" for r in rings):
                    beam = purple_beam(whole, rings)
                    if beam is not None:
                        view.beam = (*studs_from_us(beam, whole.shape[:2], zoom), beam.way, beam.cut)
            if begun - self.barred >= self.BAR_EVERY:
                self.barred = begun
                view.stacks = read_precision(raw)
        if self.ai.blooms and zoom < self.RINGS:
            self._see_blooms(view, whole, begun)
        if self._makes_balloons() and self._petal_wanted() is None and zoom < self.RINGS \
                and begun - self.floated >= self.BALLOONS_EVERY:
            self.floated = begun
            view.balloons = [studs_from_us(b, whole.shape[:2], zoom) for b in find_balloons(whole)]
        return view

    def _makes_balloons(self) -> bool:
        """Does our own hive? A blue one does. Of a mixed one we know it once an Inflate
        Balloons token showed: only our own bees' tokens do. Else they're others'."""
        return self.by_balloons > 0 and (self.ai.hive_color == "blue"
                                         or self.game.makes_balloons)

    def _balloons(self, look: View, pose: tuple[float, float]) -> None:
        """Note where balloons float. They stay where they came up."""
        if look.balloons is None:
            return
        new = [(pose[0] + dx, pose[1] + dz, look.at) for dx, dz in look.balloons]
        self.balloons = new + [b for b in self.balloons if look.at - b[2] < self.BALLOON_STAYS
                               and all(math.dist(b[:2], n[:2]) > 8.0 for n in new)]
        self.shaded.append(self._by_balloons(*pose))

    def _by_balloons(self, x: float, z: float) -> int:
        """How many balloons take in pollen from the flowers there, as far as it matters."""
        return min(self.MANY, sum(math.dist((x, z), b[:2]) <= self.SHADE for b in self.balloons))

    def _shade(self, x: float, z: float) -> float:
        """How many times more it's worth to be there for the balloons."""
        return 1 + self.UNDER * self.by_balloons * self._by_balloons(x, z)

    def _see_blooms(self, view: View, whole: np.ndarray, begun: float) -> None:
        """Blooms by their signs, now and then, and in every look the petals of
        one that popped or is about to."""
        size, zoom, hues = whole.shape[:2], view.zoom, self.hues
        if begun - self.sought >= (self.BLOOM_EVERY if hues else self.BLOOMS_EVERY):
            self.sought, view.blooms = begun, []
            k = whole.shape[1] / view.full.shape[1]
            for b in blooms.find_blooms(view.full):
                b.x, b.y = vision.flat_point(b.x * k, b.y * k, size)
                view.blooms.append((*studs_from_us(b, size, zoom), b.seconds if b.match else None, b.filled,
                                    tuple(dict.fromkeys(c[0] for c in b.colours)),
                                    tuple((c[0], c[3]) for c in b.colours)))
        if hues:
            view.petals = [(*studs_from_us(p, size, zoom), p.length / zoom, p.hue >= 0, p.hue)
                           for p in blooms.find_petals(whole, hues)]

    def _read(self, flat: np.ndarray, zoom: float) -> tuple:
        """The rest of a View, for a camera that was ``zoom`` times too close."""
        if zoom != 1.0:
            flat = vision.shrink(flat, zoom)
        ground = vision.ground_grid(flat)
        snail = self.field == "stump" and vision.cv2 is not None
        return (flat, self.mosaic.picture(flat) if vision.cv2 is not None else None,
                ground, vision.brown_blocks(flat, *ground[1:]) if snail else None,
                vision.saturator_spots(flat) if self.game.cfg.gather.sprinkler == "supreme" else [],
                vision.red_share(flat, ground),
                vision.off_field_score(flat, close=zoom >= self.CLOSE),
                vision.stump_middle(flat) if snail else None,
                vision.crab_eyes(flat) if self.field == "coconut" else None)

    def _track(self, look: View) -> None:
        """Find where the look was taken, by the pattern of the flowers in it
        and the saturator, and correct our position by as much."""
        self.step_seen, self.tracked = None, False
        if look.picture is None:
            return
        now = look.at
        then = self._gone_at(now)
        self.since = self.gone[0] - then[0], self.gone[1] - then[1]
        x, z = self.mover.x - self.since[0], self.mover.z - self.since[1]
        should = then[0] - self.gone_then[0], then[1] - self.gone_then[1]
        self.gone_then = then
        far = math.hypot(*should)
        before, self.pictured = self.pictured, (look.picture, look.zoom)
        same_way = bool(self.held) and self.keys_at <= self.looked_before
        # Keys down don't always move us, and haste comes and goes. The longer
        # we haven't known our place, the wider we look.
        lost = now - self.tracked_at
        reach = min(80.0, 5.0 + 0.8 * far + 12.0 * max(0.0, lost - 0.6))
        if self.homing and not self.held:
            # Stopped at the start of the way home, we aren't 14 studs off all of
            # a sudden: a bit of bamboo under a leaf fitted there (simulator).
            reach = min(reach, 5.0 + 0.8 * far)
        guess = (x - should[0] / 3, z - should[1] / 3) if same_way else (x, z)
        if not look.told and now - self.closed_at < 1.0:
            # Still up close, most likely. Drawn as if from the usual height, a
            # few flowers under coconut's palm made a map that had nothing to do
            # with the field, and we ran over its top (simulator).
            return
        # A leaf right over us goes nowhere when we do, so it isn't a place.
        at = self.mosaic.find(look.picture, guess, reach, look.zoom) \
            if self._flowers_in(look) >= self.BARE else None
        fit = self.mosaic.fit
        if look.zoom < self.CLOSE and fit < self.fitting - 0.25 \
                and self._flowers_in(look) >= self.BARE:
            # Every look fits by 0.9 and this one by 0.5: we're somewhere else.
            # On mountain top two tiles off was past where we looked, and the
            # walk home began there (simulator).
            wide = self.mosaic.find(look.picture, guess, reach + 8.0, look.zoom)
            if wide is not None and self.mosaic.fit >= self.fitting - 0.1 \
                    and self._fits(look, wide):
                at, fit = wide, self.mosaic.fit
        odd = None              # where the flowers put us, but not the edges
        if at is not None and not self._fits(look, at):
            at, odd = None, at
        for zoom, flat in look.others if at is None and self.mosaic.looks else ():
            picture = self.mosaic.picture(vision.shrink(flat, zoom) if zoom != 1.0 else flat)
            at = self.mosaic.find(picture, guess, reach, zoom)
            if at is not None:
                look.zoom = zoom
                (look.flat, look.picture, look.ground, look.brown, look.saturators,
                 look.red, look.off, look.middle, look.crab) = self._read(flat, zoom)
                if self._fits(look, at):
                    break
                at, odd = None, at
        if at is not None and look.zoom >= self.CLOSE:
            at = self._not_so_close(look, at, guess, reach)
        if at is not None:
            self.slid = {}
        elif self._flowers_in(look) >= self.BARE:
            at = self._held_back(look, (x, z), 5.0 + 0.4 * far)
        rim = self._by_the_rim(look)
        guessed = False         # known to a few studs only
        if rim is not None and (at is None or math.hypot(at[0] - rim[0], at[1] - rim[1]) > 7.0):
            at = self.mosaic.find(look.picture, rim, 6.0, look.zoom)
            if at is None:
                at, guessed = rim, True
        spot = self._saturator(look, at or (x, z), anywhere=lost > self.LOST_WAY and rim is None)
        if rim is not None and spot is not None \
                and math.hypot(spot[0] - rim[0], spot[1] - rim[1]) > 8.0:
            spot = None         # some other glow: a ring, a bubble
        if spot is not None and not self._fits(look, spot):
            spot = None
        if at is None and spot is not None and lost > self.LOST_WAY:
            at = self.mosaic.find(look.picture, spot, 8.0, look.zoom)      # the flowers there agree
        if at is not None and spot is not None \
                and math.hypot(at[0] - spot[0], at[1] - spot[1]) > self._slack(at):
            # Tiles look much alike on stump, and a wrong match a few tiles
            # off then fits its own mistakes. The saturator settles it, if it
            # says the same again: rings and bubbles don't.
            self.strange += 1
            if self.strange >= 3 and self._by_the_edges(look, at, spot):
                self.start = self.start[0] + at[0] - spot[0], self.start[1] + at[1] - spot[1]
                log.debug("The saturator stands at (%.1f, %.1f) on the map", *self.start)
                self.strange = 0
            elif self.strange >= 3:
                log.debug("The saturator puts us at (%.1f, %.1f), not (%.1f, %.1f)", *spot, *at)
                at, self.strange = spot, 0
            else:
                at = None
        elif at is not None:
            self.strange = 0
        elif spot is not None and (lost > 0.8 or math.hypot(spot[0] - x, spot[1] - z) < 6.0):
            self.strange += 1
            if self.strange >= 2:
                at, self.strange = spot, 0
        if at is None and rim is None and lost > self.BY_EDGES and look.ground is not None \
                and self.good_looks >= self.GOOD_LOOKS and look.zoom < self.CLOSE:
            by = self.map.place(look.ground, look.flat.shape, guess, 60.0)
            if by is not None:
                at = self.mosaic.find(look.picture, by, 6.0, look.zoom)
                # Far off and with other flowers than there, one look won't do: a
                # bee's star lay over pumpkin's, we took ourselves for 40 studs up
                # the field, and walked off its lower edge (live, Dec 23).
                off = by[0] - x, by[1] - z
                before, self.by_edges = self.by_edges, off
                if at is None and (math.hypot(*off) < 12.0 or before is not None
                                   and math.dist(before, off) < 6.0):
                    at, guessed = by, True
            else:
                self.by_edges = None
        else:
            self.by_edges = None
        self.odd = 0 if odd is None or at is not None else self.odd + 1
        if self.odd >= self.map.ODD_LOOKS:
            # Again and again: then it's the map that is wrong.
            self.map.restart(odd)
            at, self.odd = odd, 0
        if at is None:
            if self.good_looks < self.GOOD_LOOKS and look.zoom < self.CLOSE and self.mosaic.looks \
                    and self._flowers_in(look) >= (self.BARE if self.began_under else 0.2) \
                    and lost > (0.2 if self.began_under else self.LITTLE):
                # All we had seen was the underside of a plant we landed
                # beneath, or the field from a ledge high above it, which fits
                # nothing out here in the open. Or we lost our place in the first
                # looks: those few didn't show it again, and we walked round
                # spider until the trip was given up (simulator).
                log.debug("A clear view at last; starting the map afresh.")
                if not self.began_under:
                    self.drifted, self.came = True, []      # nor do we know how we came
                self.mosaic.clear()
                self.map.restart((x, z))
            if not self.mosaic.looks:
                # Under a leaf, or on a ledge high above the field, or with the
                # camera perhaps pushed in, and nothing yet to tell how far.
                self.began_under = look.zoom >= self.CLOSE or self._flowers_in(look) < self.BARE \
                    or any(zoom < 0.8 or zoom >= self.CLOSE for zoom, _ in look.others)
                self.mosaic.add(look.picture, (x, z))       # where the route left us
                self.tracked, self.tracked_at = True, now
            elif far >= 3.0 and before is not None and abs(before[1] - look.zoom) < 0.02 \
                    and self._flowers_in(look) >= self.BARE \
                    and self.mosaic.alike(before[0], look.picture) > self.UNMOVED:
                # The same picture as before: something holds us. Counting the
                # steps all the same, we pushed against spider's side for 12
                # seconds and took ourselves for 700 studs on (simulator).
                self.mover.x -= should[0]
                self.mover.z -= should[1]
                self.step_seen = (0.0, 0.0), should
            return
        self.mover.x, self.mover.z = at[0] + self.since[0], at[1] + self.since[1]
        shown = self._gone_at(now - self.late)
        self.behind = then[0] - shown[0], then[1] - shown[1]
        fresh = lost < 1.0
        was = self.fix
        self._how_late(now, at)
        self.tracked, self.tracked_at = True, now
        if guessed:
            return
        self.mosaic.add(look.picture, at)
        if look.zoom < self.CLOSE and fit >= self.mosaic.MATCH:
            self.fitting += 0.2 * (fit - self.fitting)
        flowers = self._flowers_in(look) >= 0.2
        self.good_looks += look.zoom < self.CLOSE and flowers
        self.placed_looks += look.zoom < self.CLOSED_IN and flowers
        if look.middle is not None and len(self.middles) < 25:
            self.middles.append((at[0] + look.middle[0], at[1] + look.middle[1]))
        if far >= 1.5 and fresh and (same_way or far >= 5.0):
            moved = should[0] + at[0] - x, should[1] + at[1] - z
            self.step_seen = moved, should
            if math.hypot(*moved) < 0.25 * far:
                self.trip.idle += now - self.looked_before     # pressed against something
                return
            k = self._how_fast(was, now, at)
            if k is not None and not self._slowed(k) and not self._hasty(k) and k > 0.6:
                self.pace = max(0.7, min(1.5, self.pace * (1 + 0.2 * (k - 1))))

    def _how_fast(self, was: tuple | None, now: float, at: tuple[float, float]) -> float | None:
        """How far we came since the look before, to how far we should have. The
        game follows a key a moment late: without counting that, a look after
        a turn showed less than we walked, and the pace crept down to 0.7 of
        the truth. None if we hardly walked, or slid along something."""
        if was is None or not 0.0 < now - was[0] < 0.6:
            return None
        a, b = self._gone_at(was[0] - self.late), self._gone_at(now - self.late)
        sx, sz = b[0] - a[0], b[1] - a[1]
        far = math.hypot(sx, sz)
        if far < 4.0:
            return None
        mx, mz = at[0] - was[1], at[1] - was[2]
        k = (mx * sx + mz * sz) / far ** 2
        return k if math.hypot(mx - k * sx, mz - k * sz) < 0.2 * far else None

    @staticmethod
    def _flowers_in(look: View) -> float:
        """The share of what a look shows that is flowers."""
        if look.ground is None:
            return 1.0
        return min(1.0, float((look.ground[0] > 0).mean()) * max(1.0, look.zoom) ** 2)

    def _slowed(self, k: float) -> bool:
        """Is a drop in speed in doubt? Believe it once we've twice walked
        ``k`` of the way we should have, and that suits the lower speed; as
        long as we walk faster than that, it's a misread."""
        speed = self.mover.speed
        doubt = getattr(speed, "doubt", None)
        if doubt is None:
            self.slow = 0
            return False
        lower = doubt.factor(speed.walkspeed) / max(speed.buffs.factor(speed.walkspeed), 1e-6)
        self.slow = self.slow + 1 if k < (1 + lower) / 2 else 0
        if self.slow >= 2:
            self.slow = 0
            speed.believe()
        elif self.slow == 0:
            speed.deny()
        return True

    def _speed(self) -> float:
        """Studs a second we walk with a key down, haste and all."""
        return self.mover.walkspeed * self._factor() * self.pace

    def _factor(self) -> float:
        """Haste, by the buff bar, and by our steps when it doesn't show there."""
        speed = self.mover.speed
        factor = 1.0 if speed is None else max(0.25, min(4.0, float(speed())))
        if factor != self.unread[0]:
            self.unread = factor, 1.0, 0.0      # it shows now
        return factor * self.unread[1]

    def _hasty(self, k: float) -> bool:
        """Two steps in a row ``k`` times as long as they should be: we have
        haste the buff bar doesn't show. Passing those over, we took ourselves
        for half as fast as we were and ran over pine tree's top (simulator)."""
        factor, more, before = self.unread
        if k < 1.3 or before and abs(k - before) > 0.25 * before:
            self.unread = factor, more, 0.0
        elif not before:
            self.unread = factor, more, k
        else:
            self.unread = factor, min(2.5, more * min(k, before)), 0.0
        return k >= 1.3

    def _held_back(self, look: View, at: tuple[float, float],
                   reach: float) -> tuple[float, float] | None:
        """Where the look was taken if, since we last knew our place, something
        held us one way while we slid along it the other. Pressed against
        spider's side we took ourselves for 100 studs on, and never looked for
        the flowers where we stood (simulator)."""
        before, self.slid = self.slid, {}
        if self.fix is None or look.zoom >= self.CLOSE:
            return None
        for i, (x, z) in enumerate(((self.fix[1], at[1]), (at[0], self.fix[2]))):
            if math.hypot(x - at[0], z - at[1]) < reach:
                continue                    # already looked there
            place = self.mosaic.find(look.picture, (x, z), reach, look.zoom)
            if place is not None and self._fits(look, place):
                self.slid[i] = place
        # One look may fit by chance, 20 studs off on cactus (live); a wall is
        # still there in the next.
        found = [p for i, p in self.slid.items() if i in before and abs(p[i] - before[i][i]) < 2.0]
        return found[0] if len(found) == 1 else None

    def _fits(self, look: View, at: tuple[float, float]) -> bool:
        """Do the field's edges in the look lie where the map has them? The
        longer we're lost the wider we look, and on spider, where all flowers
        look alike, a place 26 studs off fitted by 0.72 (simulator)."""
        least = self.ELSEWHERE if look.at - self.tracked_at < 1.0 else self.LOST_FIT
        return look.ground is None or self.map.agrees(look.ground, look.flat.shape, at) >= least

    def _by_the_edges(self, look: View, at: tuple[float, float], spot: tuple[float, float]) -> bool:
        """Do the field's edges fit better with us at ``at`` than at ``spot``,
        where the saturator says? Beside clover we lost 8 studs right after
        noting where it stood, and the whole map was drawn that far off. From
        then on it kept pulling us out of the map again, and the walk home
        began 8 studs from its start (simulator)."""
        if look.ground is None:
            return False
        there, here = (self.map.agrees(look.ground, look.flat.shape, p, 1) for p in (spot, at))
        return here >= there + self.PLAINER

    def _not_so_close(self, look: View, at: tuple[float, float],
                      guess: tuple[float, float], reach: float) -> tuple[float, float]:
        """``at``, unless the look fits the mosaic better if the camera wasn't
        close at all. On a used-up blue flower field by night every second
        flower lined up better than every one. Taking the camera for twice as
        close, we counted half our steps, and the walk home began 15 studs off
        (simulator)."""
        fit = self.mosaic.fit
        flat = next((flat for zoom, flat in look.others if zoom == 1.0), None)
        if flat is None:
            return at
        usual = self.mosaic.find(self.mosaic.picture(flat), guess, reach)
        if usual is None or self.mosaic.fit < fit + self.PLAINER:
            return at
        look.zoom = 1.0
        (look.flat, look.picture, look.ground, look.brown, look.saturators,
         look.red, look.off, look.middle, look.crab) = self._read(flat, 1.0)
        return usual

    def _by_the_rim(self, look: View) -> tuple[float, float] | None:
        """Where the look was taken, to a few studs, from the round rim of
        stump's field. Flowers and glows there fooled us into a place 45
        studs off, and the walk home then missed the hive (Dec 22)."""
        if look.middle is None or len(self.middles) < 10:
            return None
        mx, mz = np.median(self.middles, axis=0)
        return float(mx - look.middle[0]), float(mz - look.middle[1])

    def _slack(self, at: tuple[float, float]) -> float:
        """Studs the saturator and the flowers may differ on where we are.
        They differ by 4 to 5 studs when it stands 30-70 studs off (live,
        Dec 22), and going back and forth between them lost us our place."""
        far = math.hypot(at[0] - self.start[0], at[1] - self.start[1]) if self.start else 0.0
        return 4.0 + 0.05 * far

    def _saturator(self, look: View, near: tuple[float, float],
                   anywhere: bool = False) -> tuple[float, float] | None:
        """Where the saturator says the look was taken (None: can't tell), and
        note where it stands: that's where the way home starts. ``anywhere``:
        however far that is from ``near``, which is only a guess by now."""
        if not look.saturators:
            return None
        h, w = look.flat.shape[:2]
        v = vision.view()
        per_px = v["studs_per_pixel"] * 2560 / w
        ax, ay = v["player"]
        spots = [((sx - ax * w) * per_px, (ay * h - sy) * per_px / v["vscale"])
                 for sx, sy in look.saturators]
        if self.start is None:
            # Ability rings and bubbles glow the same blue and circle the
            # saturator a few studs out (stump, Dec 21). Only what stays put
            # as we walk is it.
            self.fixes.append((near[0] + spots[0][0], near[1] + spots[0][1]))
            mid = np.median(self.fixes, axis=0)
            close = [f for f in self.fixes if math.hypot(f[0] - mid[0], f[1] - mid[1]) < 2.0]
            if len(close) >= 5 and len(close) > len(self.fixes) / 2:
                self.start = float(np.mean([f[0] for f in close])), \
                    float(np.mean([f[1] for f in close]))
            return None
        said = [(self.start[0] - dx, self.start[1] - dz) for dx, dz in spots]
        best = min(said, key=lambda p: math.hypot(p[0] - near[0], p[1] - near[1]))
        off = best[0] - near[0], best[1] - near[1]
        before, self.says = self.says, off
        if math.hypot(*off) <= self._slack(near):
            return best
        # Far from where we think we are: only if it was as far off last time.
        if before is None or math.hypot(off[0] - before[0], off[1] - before[1]) > 3.0:
            self.strange = 0
        return best if anywhere or math.hypot(*off) < 45.0 else None

    def _seen(self, look: View) -> None:
        """Act on a finished look."""
        self._count()
        now = self.now()
        if self.blind:
            log.info("The screen can be read again after %.1f s (this picture took %.1f s to copy "
                     "and %.1f s to read).", now - self.look_done, look.copying,
                     now - look.at - look.copying / 2)
            # We stood still, so we know our place as well as before.
            self.tracked_at += now - self.look_done
        self.look_done, self.blind = now, False
        read = look.zoom                # by the flowers; the map may say otherwise
        self._track(look)
        self.looked_before, self.newest = look.at, look.full if look.raw is None else look.raw
        pose = self.mover.x - self.since[0], self.mover.z - self.since[1]
        restarts = self.map.restarts
        fits = self.map.observe(look.flat, pose, now, learn=self.tracked, ground=look.ground,
                                zoom=look.zoom)
        self._brake()
        log.debug("Roam at (%.1f, %.1f) heading %s, %s%s, %.0f ms old, pace %.2f", *pose,
                  self.heading, "tracked" if self.tracked else "keys only",
                  ("" if look.zoom == 1.0 else f", zoomed {look.zoom:.2f}")
                  + ("" if self.edge is None else f", edge in {self.edge:.0f}"),
                  (now - look.at) * 1000, self.pace)
        if self.map.restarts > restarts:
            log.info("The ground doesn't fit the map any more; reading the field again.")
        self._dims(look.zoom, pose, now)
        if self.tracked and look.zoom < self.CLOSE:
            self.clear = [c for c in self.clear if math.dist(c, pose) >= 8.0][-7:] + [pose]
        if look.stacks is not None:
            self.precision.bar(*look.stacks, look.at)
        # Not knowing our place, we'd put them 10 studs off and run after nothing.
        rings = [(pose[0] + dx, pose[1] + dz, c) for dx, dz, c in look.rings] if self.tracked else []
        wide, high = self._sight(look)

        def in_view(x: float, z: float) -> bool:
            return abs(x - pose[0]) < wide and abs(z - pose[1]) < high

        if self.precision.look([r for r in rings if self._in_reach(*r[:2])], look.at,
                               in_view if self.tracked and look.zoom < self.RINGS else None) \
                or self.precision.throws:
            self.replan = True
        if look.beam is not None and self.tracked:
            self._along_beam(look, pose)
        if self.tracked and look.zoom < self.RINGS:
            self._blooms(look, pose, in_view)
            self._balloons(look, pose)
        if self.tracked:
            self.golds.clear()
        else:
            self.golds.append(vision.honey_gold(look.full))
        if self.out is None:            # else we're off the field because we mean to be
            self._arrived(look)
            # Up close a few flowers fill the look, and on a white field one red one
            # among them made it another field: we left coconut for it (simulator).
            sign = None if self.map.colour == "white" and look.zoom >= self.CLOSE else look.red
            self._lost(sign, self.tracked, now)
            self._get_bearings(now)
            self._feet(look.off, now)
        self._walls(now)
        self._dangers(look, pose, now)
        if self.path and not self._way_is_safe():
            self.replan = True
        self._zoom_out(look.zoom, now, read)
        # Tokens aren't even looked for while a quest wants petals, see _for_petals.
        if self._petal_wanted() is None and self.looker.idle and fits and 1 / self.CLOSE < look.zoom < self.FIND:
            self.looker.start(look.full, (pose, look.full.shape[:2], look.at, look.zoom))

    def _blooms(self, look: View, pose: tuple[float, float], in_view) -> None:
        """Note where the blooms stand, and where petals fly."""
        colour = self._petal_wanted()
        self.garden.dwell = Garden.DWELL if colour is None else Garden.FOR_QUEST
        if look.blooms is not None:
            self.garden.look([(pose[0] + dx, pose[1] + dz, *more) for dx, dz, *more in look.blooms],
                             look.at, in_view)
        self.hues = self.garden.hues()
        if colour:
            # Only those the quest counts, and also when the bloom's own colours couldn't be
            # read: of 3058 that popped in the night of Dec 28, 434 had none, and so no petal
            # of theirs was looked for.
            self.hues = (LEAF[colour],) if self.garden.throwing() else ()
        if self.garden.pops > self.popped and self.garden.covered:
            bloom = self.garden.covered[-1]
            log.debug("Bloom %d of %d popped, hues %s, %.1f s after we got there; %d petals caught so far",
                      self.garden.pops, self.garden.seen, bloom.hues, bloom.last - (bloom.came or bloom.last),
                      self.air.caught["petal"])
        self.popped = self.garden.pops
        petals = [(pose[0] + dx, pose[1] + dz, *more) for dx, dz, *more in look.petals]
        petals = [p for p in petals if self.garden.threw(*p[:2])]
        if colour is not None and self.garden.popped:
            eye = pose[0], pose[1] - CAMERA * vision.OVERVIEW_TILT / look.zoom
            self.air.falling(petals, look.at, in_view, eye, self.garden.popped[-1][:3])
        else:
            self.air.petals(petals, look.at, in_view)
        if colour is not None:
            self.garden.burst([f for f in self.air.flyers if f.kind == "petal"], look.at)
        if self.garden.flowers or self.garden.popped or self.air.flyers:
            self.replan = True

    def _zoom_out(self, zoom: float, now: float, read: float) -> None:
        """Finish zooming out if the setup before the trip didn't: on cactus
        the camera stood 1.29 times too close all trip, so no token was looked
        for, and we took none (live, Dec 23)."""
        if self.zooming is not None:
            if now - self.zooming >= self.ZOOM_SECONDS:
                self.inp.key_up("o")
                self.zooming = None
                if self.wrong_size:
                    log.debug("The map was drawn from too close by; starting it afresh.")
                    self.wrong_size, self.drifted, self.came = False, True, []
                    self.good_looks = 0
                    self.mosaic.clear()
                    self.map.restart(self.mover.offset)
            return
        # Beside clover, blue flower in the same first looks hid that we were 1.2
        # times too close. Drawn like that, the map fitted no other size all trip,
        # and the way home began 16 studs off (simulator).
        wrong = self.tracked and self.NOT_OUT < read < self.CLOSED_IN and abs(zoom - 1.0) < 0.03
        if wrong:
            zoom = read
        # Landing under a plant with the camera like that, we never found our place:
        # only a look from the usual height starts the map afresh (bamboo, simulator).
        known = self.tracked or now - self.tracked_at > self.LITTLE
        same = known and self.NOT_OUT < zoom < self.CLOSED_IN and abs(zoom - self.zoomed[0]) < 0.04
        self.zoomed = zoom, self.zoomed[1] + 1 if same else 0
        if self.zoomed[1] >= self.ZOOM_LOOKS and self.zoom_outs < 3:
            log.info("The camera is %.2f times too close; zooming out.", zoom)
            self.zoomed, self.zooming = (zoom, 0), now
            self.zoom_outs += 1
            self.wrong_size = wrong
            self.inp.key_down("o")

    @staticmethod
    def _sight(look) -> tuple[float, float]:
        """How far to the sides and up and down of us a look surely shows a ring, in studs."""
        v, (h, w) = vision.view(), look.full.shape[:2]
        per_px = v["studs_per_pixel"] * 2560 / w / look.zoom
        return 0.46 * w * per_px, layout.half() * h * per_px / v["vscale"]

    def _in_reach(self, x: float, z: float) -> bool:
        """Can a ring be stepped on from inside the field? Those thrown past its
        edge can't, and the yellow peppers beside pepper pass for orange ones."""
        near = self.map.nearest_safe(x, z)
        return math.hypot(near[0] - x, near[1] - z) <= self.precision.TOUCH or self._from_rim(x, z) is not None

    def _from_rim(self, x: float, z: float) -> tuple[float, float] | None:
        """Where on the ground past the flowers to step on a ring out there.
        Stump's purple ones land on its brown rim: leaving those out, we saw
        3 in 87 throws there, and one in three before (live, Dec 23)."""
        if not self.rim or not self.tracked:
            return None
        fx, fz = self.map.nearest_flower(x, z)
        d = math.hypot(x - fx, z - fz)
        past = max(0.0, d - self.STEP_IN)
        if past > self.rim:
            return None
        return (fx + (x - fx) * past / d, fz + (z - fz) * past / d) if d else (x, z)

    def _on_rim(self) -> bool:
        """Are we past the flowers because we went for a ring there?"""
        x, z = self.mover.offset
        return self.tracked and self.now() - self.rimmed < self.RIM_SECONDS \
            and math.dist(self.map.nearest_flower(x, z), (x, z)) <= self.rim + self.BRAKING

    def _along_beam(self, look: View, pose: tuple[float, float]) -> None:
        """Only its beam tells where the purple ring lies. In 91 of 297 throws
        we were on every ring we saw and never saw the third (live, Dec 23)."""
        dx, dz, way, cut = look.beam
        x, z = pose[0] + dx, pose[1] + dz
        for on in (self.BEYOND, self.BEYOND / 2, 0.0) if cut else (0.0,):
            to = x + way[0] * on, z - way[1] * on
            if self._in_reach(*to):
                self.precision.beam(*to, cut, look.at)
                return

    def _dims(self, zoom: float, pose: tuple[float, float], now: float) -> None:
        """Remember where tall plants pushed the camera so close that we lost
        our place: nearly every loss on mushroom and cactus (cmbb, Dec 22)."""
        if zoom > self.CLOSED_IN:
            self.closed_at = now
        if self.tracked:
            self.lost_from = None
        elif self.lost_from is None:
            self.lost_from = (*pose, now)
        elif now - self.lost_from[2] > self.LOST_WAY > now - self.closed_at:
            x, z, _at = self.lost_from
            self.lost_from = (x, z, float("inf"))       # once for each time
            if not self._is_dim(x, z):
                self.dim.append((x, z))
                log.debug("Can't see our place at (%.0f, %.0f); keeping off it.", x, z)

    def _is_dim(self, x: float, z: float) -> bool:
        return any(math.hypot(x - a, z - b) < self.DIM for a, b in self.dim)

    def _arrived(self, look: View) -> None:
        """Did the way here end in another field? Blocked on its way to mushroom,
        it gathered somewhere else for 80 seconds: _lost only compares the
        flowers with the first ones it saw (live, Dec 23). On pictures of some
        40 trips at least 0.72 of the colour was red on red fields and at most
        0.04 on blue ones, and 5 looks in 6 showed some, except by night."""
        usual = {"red": 1.0, "blue": 0.0}.get(self.map.colour)
        if usual is None or len(self.arrivals) >= self.ARRIVALS or look.zoom >= self.CLOSE \
                or self._flowers_in(look) < 0.3 \
                or np.percentile(look.flat[::4, ::4].max(-1), 90) < self.DAY:
            return
        self.arrivals.append(look.red)
        if len(self.arrivals) < self.ARRIVALS:
            return
        shown = [s for s in self.arrivals if s is not None]
        if len(shown) < self.ARRIVALS / 4 or abs(np.median(shown) - usual) > self.WRONG:
            from .gather import OFF_FIELD_REASON, LeaveField
            log.info("These aren't %s's flowers: the way here ended in another field.", self.field)
            raise LeaveField(OFF_FIELD_REASON)

    def _get_bearings(self, now: float) -> None:
        """Killed as we landed on coconut, we walked about between the hives for
        three minutes: the pads and leaves there passed for flowers, and a look
        now and then for a place we knew (live, Dec 23)."""
        if self.placed_looks >= self.GOOD_LOOKS or not self.had_flowers:   # none read at all: no telling
            self.no_bearings = now
        elif now - self.no_bearings > self.BEARINGS:
            from .gather import OFF_FIELD_REASON, LeaveField
            log.info("Never found our place here: we died or were moved. Starting over from the hive.")
            raise LeaveField(OFF_FIELD_REASON)

    def _earning(self, now: float) -> bool:
        """Whether honey came in just now, which it doesn't after we died."""
        return bool(getattr(self.game, "honey_text_seen", False)
                    and now - getattr(self.trip, "_honey_at", -math.inf) < 2.0
                    and not self.trip._no_honey)

    def _lost(self, sign: float | None, located: bool, now: float) -> None:
        """Dead and back at the hive, or fallen into the field below (clover
        sits above blue flower): nothing to gather here, so end the trip."""
        from .gather import OFF_FIELD_REASON, LeaveField
        # Under a cap there's nothing but the cap: mushroom's trips ended there
        # while we stood on the field. The middle, where we're heading, is clear.
        close = now - self.closed_at < 2.0
        if self.map.flower_share >= 0.2:
            self.flowerless = None
            self.had_flowers = True
        elif not self.had_flowers:
            pass                        # can't read this field's flowers: no telling
        elif self.flowerless is None:
            self.flowerless = now
        # Few flowers aren't none: where we used them up, by night, a trip ended in
        # the middle of blue flower with our place known all along (simulator).
        # Live, Dec 26: three of 13 trips ended with balloons, bombs and goo all over
        # the flowers, our place known a moment before and honey still coming in.
        elif self._earning(now):
            pass
        elif now - self.flowerless > self.LOST_SECONDS * (
                1 + close + 2 * (located or now - self.tracked_at < 2.0)):
            log.info("No flowers in sight: we died or were moved. Starting over from the hive.")
            raise LeaveField(OFF_FIELD_REASON)
        # One look without flowers says little: go by the last few seconds.
        flowers = self.flowerless is None or now - self.flowerless < 3.0
        patience = self.LOST_PLACE * (1 + close + flowers)
        if self.had_flowers and now - self.tracked_at > patience:
            if len(self.golds) >= 5 and np.median(self.golds) > self.HIVES:
                # The Coconut Crab killed us on arrival, and the round's board
                # said we had walked off the field (live, Dec 22).
                log.info("Died: the hives are in sight, not the field.")
                self.game.notify("Died in a field", self.game.current_field or "", "warn",
                                 ping="death")
            else:
                log.info("Lost sight of the flowers we know: we fell, died or were moved.")
            raise LeaveField(OFF_FIELD_REASON)
        if sign is not None:
            self.signs.append(sign)
            if len(self.first_signs) < 25:
                self.first_signs.append(sign)
        if len(self.first_signs) < 25:
            return
        apart = abs(np.median(self.first_signs) - np.median(self.signs))
        # Where we take ourselves for says nothing once we're lost, and among
        # strawberry's flowers a look now and then fits cactus' map by chance: we
        # walked about there for a minute, and home from there (live, Dec 23).
        if apart <= self.FALLEN or self.map.colour == "white":
            self.fallen = None
        else:
            since, looks, known = self.fallen or (now, 0, 0)
            self.fallen = since, looks + 1, known + (now - self.tracked_at < 0.5)
            if now - since > self.ELSEWHERE_SECONDS and known < 0.3 * looks:
                log.info("These aren't %s's flowers: we fell into another field.", self.field)
                raise LeaveField(OFF_FIELD_REASON)
        other = sign is not None and not located and apart > 0.25 \
            and (self.map.restarts > 0 or not self.map.on_field(*self.mover.offset))
        if not other:
            self.elsewhere = None
        elif self.elsewhere is None:
            self.elsewhere = now
        elif now - self.elsewhere > self.ELSEWHERE_SECONDS:
            log.info("These aren't %s's flowers: we're in another field.", self.field)
            raise LeaveField(OFF_FIELD_REASON)

    def _dangers(self, look: View, pose: tuple[float, float], now: float) -> None:
        """Keep away from the stump snail, and close a bee's info card."""
        if self.dash:
            pass                # the last few studs to the start of the way home
        # Beside the field the tree's own bark passed for the snail and sent us
        # down off the rim (simulator).
        elif look.brown is not None and self.tracked and self.map.is_safe(*pose):
            self._snail(look, pose, now)
        elif look.crab is not None and self.tracked:
            self._crab(look, pose, now)
        if look.card is not None and now - self.card_at > 3.0:
            self.card_at = now
            r = self.game.screen.rect
            k = r.height / look.flat.shape[0]
            self.game.click_in_window(layout.from_ground(look.card[0] * k, (r.width, r.height)),
                                      look.card[1] * k)

    def _snail(self, look: View, pose, now: float) -> None:
        """Its shell is a big brown patch where the map knows flowers. It
        follows us and hits from more than 15 studs (live, Dec 21: it killed
        us in 20 seconds), so give it room, and more once we're hurt."""
        h, w = look.flat.shape[:2]
        v = vision.view()
        per_px = v["studs_per_pixel"] * 2560 / w
        _ground, xs, ys = look.ground
        rows, cols = np.nonzero(look.brown)
        px = pose[0] + (xs[cols] - v["player"][0] * w) * per_px
        pz = pose[1] + (v["player"][1] * h - ys[rows]) * per_px / v["vscale"]
        on = [(x, z) for x, z in zip(px, pz) if self.map.on_field(x, z)]
        if len(on) < self.SHELL:
            return
        mid = np.median(on, axis=0)
        reach = self.SNAIL_REACH * (1.5 if look.health is not None and look.health < 0.6 else 1.0)
        if now - self.snail_at > 5.0:
            log.info("The stump snail is at (%.0f, %.0f); keeping away.", *mid)
        self.snail_at = now
        self.map.unavoid()
        self.map.avoid(float(mid[0]), float(mid[1]), reach, 6.0)
        self.replan = True

    def _crab(self, look: View, pose, now: float) -> None:
        """Stay out of reach of its claws. It stands at the top of the field
        and sidles along it; under it we went from 90% to 2% health in a
        second, and the next hit killed us (live, Dec 22)."""
        h, w = look.flat.shape[:2]
        v = vision.view()
        per_px = v["studs_per_pixel"] * 2560 / w
        x = pose[0] + (look.crab[0] - v["player"][0] * w) * per_px
        z = pose[1] + (v["player"][1] * h - look.crab[1]) * per_px / v["vscale"]
        if now - self.snail_at > 5.0:
            log.info("The Coconut Crab is at (%.0f, %.0f)%s.", x, z,
                     "; keeping away" if self.crabby else "")
        self.snail_at = now
        if not self.crabby:
            return              # nobody should gather here with it about (andrew, Dec 22)
        self.map.unavoid()
        self.map.avoid(x, z - self.CRAB_CLAWS, self.CRAB_REACH, 8.0)
        self.replan = True

    def _brake(self) -> None:
        """Flowers end right ahead in this very picture: don't walk on,
        whatever the map says."""
        fast = self._speed()
        # A step farther still while the last look didn't tell our place: at 3 to 4
        # looks a second we were 3 studs off then, and over spider's edge (simulator).
        # And two while our first steps haven't shown how fast we are: with haste
        # we didn't know of, they were twice as long and took us over pine tree's.
        self.map.keep_off(self.margin + (fast > self.FAST) + (not self.tracked)
                          + 2 * (self.good_looks < self.GOOD_LOOKS))
        if self.map.flower_share < self.BARE and not self.tracked:
            # A leaf over us looks like bare ground all round: we stood still
            # under a pine tree until the trip was given up (simulator).
            self.edge = None
            return
        reach = 7.0 + 0.3 * max(self.mover.walkspeed, fast)
        self.edge = self.map.edge_ahead(self.heading, reach, self.since) if self.held else None
        if self.edge is None or self.off_since is not None:
            return
        n = math.hypot(*self.heading)
        x, z = self.mover.offset
        d = max(0.0, self.edge - CELL)
        self.map.block(x + self.heading[0] / n * d, z + self.heading[1] / n * d,
                       self.held, seconds=6.0)
        if not self._clear_ahead(min(9.0, self.edge)):
            self.replan = True

    def _tokens(self, found, tag) -> None:
        (px, pz), (h, w), taken, zoom = tag
        v = vision.view()
        per_px = v["studs_per_pixel"] * 2560 / w / zoom
        ax, ay = v["player"][0] * w, v["player"][1] * h
        self.trip.looks = getattr(self.trip, "looks", 0) + 1
        placed = []
        for t in found:
            if t.y < layout.top() * h or t.y > layout.end() * h or (t.x > 0.94 * w and t.y < 1.55 * layout.top() * h):
                continue        # the game's own buttons and bars
            if math.hypot((t.x - ax) * per_px, (t.y - ay) * per_px) < 2.5:
                continue        # the buff disc over our head goes wherever we go
            if t.kind == "precise mark" and self.ai.precise:
                continue        # the rings are looked for apart, see _go_for_rings
            tx, ty = vision.flat_point(t.x, t.y, (h, w))
            x, z = px + (tx - ax) * per_px, pz + (ay - ty) * per_px / v["vscale"]
            sx, sz = self.map.nearest_safe(x, z)
            if math.hypot(sx - x, sz - z) > 3.5 and not self.map.unseen(x, z):
                self.trip.skipped["off the field"] += 1
                continue
            placed.append((x, z, t))
        half = 0.46 * w * per_px, layout.half() * h * per_px / v["vscale"]

        def in_view(x: float, z: float) -> bool:
            return abs(x - px) < half[0] and abs(z - pz) < half[1]

        if self.ai.lobs:
            placed = self.air.tokens(placed, self.memory.spots, taken, in_view,
                                     [(w.x, w.z, w.when) for w in self.memory.walked])
            for f in self.air.flyers:       # its first looks made tokens of it
                if f.kind == "lob":
                    self.memory.spots = [s for s in self.memory.spots if s.counted
                                         or all(math.dist((s.x, s.z), p[1:]) > self.memory.SAME for p in f.seen)]
        self.memory.look(placed, self.now(), in_view, taken)
        for s in self.memory.spots:
            if not s.counted and self.memory.enough(s):
                if self.memory.count(s):
                    self.trip.seen[s.kind] += 1
                if s.kind == "inflate balloons":
                    self.game.makes_balloons = True
        self.replan = True

    def _feet(self, score: float, now: float) -> None:
        """Are we off the field? The path back is just the next path."""
        # Where the map has us counts only if we know our place: on pineapple
        # we walked about on the grass, sure to be in the field (Dec 22).
        grass = score >= vision.OFF_FIELD_SCORE
        on = self.tracked and self.map.on_field(*self.mover.offset)
        off = grass and not on and not self._on_rim()
        self.been_in |= on and not grass
        self.off_looks = self.off_looks + 1 if off else 0
        if self.off_looks < 2:
            if not off:
                self.off_since = None
            return
        if self.off_since is None:
            self.off_since = now
            self.replan = True
            if not self.been_in:
                # The way to cactus ends just below it, and going in from there
                # was put down as a step off its edge (live, Dec 23).
                log.info("Landed beside the field; walking in from (%.0f, %.0f).", *self.mover.offset)
                return
            if self.counters is not None:
                self.counters.trips += 1
            self.game.stats.add("off-field returns")
            log.info("Off the field at (%.0f, %.0f); walking back in.", *self.mover.offset)
        elif now - self.off_since > self.OFF_SECONDS:
            from .gather import OFF_FIELD_REASON, LeaveField
            raise LeaveField(OFF_FIELD_REASON)

    def _walls(self, now: float) -> None:
        """Keys down but the ground stands still: go round what's there."""
        keys = tuple(sorted(self.held))
        if self.step_seen is not None:
            (mx, mz), (sx, sz) = self.step_seen
            far = math.hypot(sx, sz)
            if far >= 1.5:
                self.still = self.still + 1 if mx * sx + mz * sz < 0.25 * far * far else 0
                # Walking at an angle we slide along the field's side: held all the same.
                aside = abs(sx) >= 1.5 and mx * sx < 0.25 * sx * sx \
                    or abs(sz) >= 1.5 and mz * sz < 0.25 * sz * sz
                self.sliding = self.sliding + 1 if aside else 0
        elif not keys:
            self.still = self.sliding = 0
        x, z = self.mover.offset
        # Judged from where the look saw us: our steps ran on into the field while
        # its side held us, and jumping onto strawberry took 7 seconds (simulator).
        if self.out is not None:
            if max(self.still, self.sliding) >= 2:
                self.still = self.sliding = 0
                self.mover.jump()       # we came down here: up it again
            return
        if max(self.still, self.sliding) >= 2 and self._climb(x - self.since[0], z - self.since[1]):
            self.still = self.sliding = 0
        elif self.still >= 2 and not self.tracked and not self.hopped and self._flowers_ahead():
            # Not knowing our place we can't tell the field's own side from a
            # wall in it, and we went round spider's to the end (simulator).
            self.still, self.hopped = 0, True
            log.info("Held up with flowers right ahead; jumping.")
            self.mover.jump()
        elif self.still >= 2:
            self.still, self.hopped = 0, False
            log.info("Blocked at (%.0f, %.0f) walking %s; going round.", x, z, "+".join(keys))
            self.map.block(x, z, keys)
            self.game.stats.add("wall bumps")
            if self.counters is not None:
                self.counters.blocked += 1
            if self.goal is not None:
                self.goal.tries += 1
            self.replan = True
        if not keys or math.hypot(x - self.anchor[1], z - self.anchor[2]) > 3.0:
            self.anchor = (now, x, z)
        elif now - self.anchor[0] > self.STUCK_SECONDS:
            # Jump and head for the middle: a ledge, a hole or a corner.
            log.info("Stuck at (%.0f, %.0f); jumping free.", x, z)
            self.game.stats.add("unstuck")
            self.mover.jump()
            self.anchor = (now, x, z)
            self.map.block(x, z, keys)
            self.replan = True

    def _climb(self, x: float, z: float) -> bool:
        """Jump if what stops us is the side of the field itself. Some fields
        stand 3 studs above the ground round them, too high to walk up, and
        going round a "wall" there kept us beside spider to the end.
        Not in the middle of it: what had just stopped us there passed for an edge, and
        in pine tree we jumped twice a trip for nothing (andrew, Dec 31; 413 in the logs)."""
        if not self.map.by_edge(x, z):
            self.climbs = 0
            return False
        sx, sz = self.map.nearest_safe(x, z)
        if self.climbs >= self.CLIMBS \
                or (sx - x) * self.heading[0] + (sz - z) * self.heading[1] <= 0:
            return False
        self.climbs += 1
        log.info("Stopped at the edge at (%.0f, %.0f); jumping back up.", x, z)
        self.mover.jump()
        return True

    # ------------------------------------------------------------ planning
    def _took(self, kind: str) -> None:
        """Remember what a token gives; a link also takes every other ability token."""
        for k in (kind, *(s.kind for s in self.memory.spots if s.counted)) if kind == "token link" else (kind,):
            self.buffs.took(k, self.now())
        if kind == "token link":        # and they're gone with it
            self.memory.spots = [s for s in self.memory.spots if s.kind in NOT_LINKED]

    def _priority(self, kind: str) -> int:
        prio = self.prio.get(kind, self.prio.get("generic", 10))
        # Live, Dec 26: a quest for 740 blue boost tokens, and 4 of 5 were passed over
        # because we had all the stacks they give.
        wanted = getattr(self.game, "quest_tokens", ())
        # The token finder has no name of its own for rage: it's one of the "generic" ones.
        if kind in wanted or "ability" in wanted and kind in ABILITIES \
                or "rage" in wanted and kind == "generic":
            return max(prio, FOR_QUEST)
        return min(prio, Buffs.LITTLE) if self.buffs.enough(kind, self.now()) else prio

    def _petal_wanted(self) -> str | None:
        """The colour of the petals a quest counts in this field, "" if any will do, None
        without one."""
        from .quests import in_order
        quests = getattr(self.game, "quests", None)
        have = in_order(self.game, quests) if quests else []
        if any(ask.tokens and ask.do == "collect" for quest in have for ask in quest.left_in(self.field)):
            return None         # other tokens for a quest: petals come after those (field_wanted)
        asks = [ask for quest in have for ask in quest.left("petals")]
        if asks:
            return next((ask.tokens.removesuffix("petal").strip() for ask in asks
                         if ask.what == self.field or ask.what not in constants.FIELDS), None)
        return next((token.removesuffix("petal").strip() for token
                     in getattr(self.game, "quest_tokens", ()) if token.endswith("petal")), None)

    def _worth(self, s) -> float:
        prio, conf = self._priority(s.kind), s.conf
        if prio < self.prio.get(s.kind, 0) and s.entry is not None and id(s.entry) not in self.passed:
            self.passed.add(id(s.entry))
            self.trip.skipped[f"{s.kind} adds little"] += 1
        # A link takes what lies all over the field, so it's worth as much away from the
        # balloons. Counted like the rest, a bloom by three of them came before it, and by
        # the time we'd had that the link was gone (three in ten of those missed, simulator).
        shade = 1 + self.UNDER * self.by_balloons * self.MANY if s.kind in self.memory.WORTH_A_LOOK \
            else self._shade(s.x, s.z)
        return self.tours.worth(prio) * conf / (1 + s.tries) * shade * self.memory.sure(s)

    def put_sprinkler(self) -> None:
        """Put one down here. A saturator from before is gone from its place then, so
        that no longer tells us where we are; this one will, once we've seen it a few times."""
        self.game.put_sprinkler()
        self.start = self.says = None
        self.strange = 0
        self.fixes.clear()

    def _way_lost(self) -> bool:
        return self.start is not None and self.now() - self.tracked_at > self.LOST_WAY

    def _plan(self) -> None:
        """Pick the next tokens to walk through, or a patch of flowers."""
        self.replan, self.targets = False, []
        if self.out is not None:
            self.goal, self.path = None, self.out       # the one list: _steer takes corners off it
            return
        here = self.mover.offset
        out = self._from_under(here)
        if out:
            self.goal, self.path = None, out
            return
        if self._by_bloom(here):
            return
        lost = not self.tracked and self.now() - self.tracked_at > self.LOST_WAY \
            and self.now() - self.closed_at > 1.0
        if not self.tracked and self.off_since is not None or lost:
            # Lost in plain sight of the field: by keys only, spider's walk went
            # on along the grass beside it and then away (simulator).
            way = self._flowers_way(0.0 if self.off_since is not None else self.LOPSIDED)
            if way is not None:         # go by the picture, not by a place we aren't at
                if lost and not self._on_flowers():
                    self.mover.jump()   # still beside it: perhaps its side is too high to walk up
                self.goal, self.path = None, [self._on_from_look(way)]
                return
        if not self.map.is_safe(*here) and not self.map.on_field(*here):
            if self._on_rim() and self._go_for_rings(here):
                return
            self.goal = None
            self.path = [self.map.nearest_safe(*here), self.map.middle]
            if self.ai.precise and self.precision.staying(self.now()):
                self.path.pop()         # its second by the last ring, back on the flowers
            return
        if self.homing and not self._way_lost():
            start = self._home_start()
            self.goal, self.path = None, self.map.route(here, start, self.heading) or [start]
            return
        if self._way_lost():
            # Going on for tokens on a guess took us farther and farther off
            # (sunflower, Dec 22). The middle is the best place to be found.
            # Round it, not on it: under a giant mushroom the camera stays close.
            # Better still is where we last knew our place with nothing in the
            # way of the camera; mushroom's middle is all caps (live, Dec 22).
            mx, mz = self.map.middle
            spots = [c for c in reversed(self.clear) if not self._is_dim(*c)][:4]
            spots += [(mx, mz + 12), (mx + 12, mz), (mx, mz - 12), (mx - 12, mz)]
            if self.goal is None and self.path and self.lost_way and self._way_is_safe():
                return
            for _ in range(len(spots)):
                to = self.map.nearest_safe(*spots[self.lost_way % len(spots)])
                self.lost_way += 1
                if math.hypot(to[0] - here[0], to[1] - here[1]) > 4.0:
                    break
            self.goal, self.path = None, self.map.route(here, to, self.heading) or [to]
            return
        self.lost_way = 0
        if self.pattern is not None:
            try:
                self.pattern.plan(self)
                return
            except ScriptError as exc:
                broken(self.pattern.name, exc)
                self.pattern = None
        speed = self._speed()
        if self._for_petals(speed):
            return
        # The rings make honey; what a quest counts comes before them.
        if not getattr(self.game, "quest_tokens", ()) and (
                self._go_for_rings(here) or self._stay(here) or self._await_rings(here)):
            return
        reach = self.ai.full_bag_detour if self.trip.backpack >= 90 else float("inf")
        near, until, now = [], {}, self.now()
        # From where a key pressed now takes hold, some 5 studs on: what lies on the way
        # there is as good as taken. Planned from where we are, half of the times we turned
        # right round it was for a token we were just running over (simulator, and the
        # "Blocked" lines of Dec 27: to and fro at every look, with nothing in the way).
        been, here = self._been(now), self._run_on()
        for s in self.memory.spots:
            if beside((s.x, s.z), been, here) <= self.RUN_OVER:
                s.due = True
                continue
            if s.due:                   # we were on it, and it's still there
                s.due, s.tries = False, s.tries + 1
            # Every token counts (andrew, Dec 21), so min_priority doesn't
            # apply here: cheap ones just come last.
            d = math.hypot(s.x - here[0], s.z - here[1])
            if d > reach or s.tries >= 3 or not self.memory.enough(s) or self._is_dim(s.x, s.z):
                continue
            # By the edge we get no nearer than this: we went to and fro before it.
            if math.dist(self.map.nearest_safe(s.x, s.z), (s.x, s.z)) > self.memory.TOUCH \
                    and not self.map.unseen(s.x, s.z):
                continue
            left = fades_in(s, now) + self.FADE_SLACK
            if walk(here, (s.x, s.z)) - self.memory.TOUCH > speed * left:
                continue                # gone before we'd get there
            until[id(s)] = left
            near.append((s, s.x, s.z, self._worth(s)))
        # What flies or stands for seconds only: where we'd get it, and until when.
        passing = [(s, left) for s, left in self._passing(here, speed) if math.dist(here, s.meet) <= reach]
        flying = {id(s): s.ready for s, _left in passing}
        until.update((id(s), left) for s, left in passing)
        near += [(s, *s.meet, self._worth(s)) for s, _left in passing]
        pull = self._pull(here)
        if pull:
            near.append((self.away, self.away.x, self.away.z, pull))
        going_on = 0.0
        if self.goal is not None and self.goal.tries < 3 \
                and any(t[0] is self.goal for t in near):
            going_on = self.tours.plan(near, here, self.heading, speed, first=self.goal, until=until,
                                       ready=flying).worth
        tour = self.tours.plan(near, here, self.heading, speed, until=until, ready=flying)
        order = tour.order
        self.bound = any(s is self.away for s in order)
        # For Target Practice or a link we turn off at once, whatever we were after.
        better = bool(order) and self.goal is not None \
            and self._priority(order[0].kind) > max(self.FIRST_RATE, self._priority(self.goal.kind))
        # On the way to another part of the field every token beside it counts.
        same = not better and self.goal is not self.away and tour.worth < self.SWITCH * going_on
        if same and isinstance(self.goal, (Flyer, Flower)):     # keep after it, where it is by now
            order = self.tours.plan(near, here, self.heading, speed, first=self.goal, until=until,
                                    ready=flying).order
        elif self.goal is not None and self.path and same \
                and any(math.hypot(p[0] - self.goal.x, p[1] - self.goal.z) < 4.5
                        for p in self.path) and self._way_is_safe():
            return                      # what we're doing is about as good: keep to it
        for i, s in enumerate(order):
            path = self.map.route(here if i == 0 else self.path[-1],
                                  self.map.nearest_safe(*(s.meet if id(s) in flying else (s.x, s.z))),
                                  self.heading if i == 0 else (0, 0))
            if path is None:
                if i == 0:
                    s.tries += 1
                    self.trip.skipped["no way there"] += 1
                    self.replan = True
                break
            if i == 0:
                self.goal, self.path = s, path
            else:
                self.path += path
        if order and self.path:
            return
        had_goal, self.goal = self.goal, None
        if had_goal is None and self.path and self._way_is_safe():
            return                      # keep on to the flowers we were walking to
        self.path = self._flowers(here)

    def _for_petals(self, speed: float) -> bool:
        """While a quest wants petals there's nothing but blooms (andrew, Dec 29: "it should
        not see or notice any tokens besides blooms ... stick to a bloom, collect all of it,
        move to the next one"). In the night before, Bucko's petals took 8.7 of 13.6 hours: 5
        blooms a minute popped as we ran by, and each gave 2 petals of the 3 to 11 it throws."""
        colour = self._petal_wanted()
        if colour is None:
            return False
        now, here = self.now(), self._run_on()
        if self.off_since is None:      # little honey without tokens: that ends other trips as lost
            self.trip.at_blooms = self.tracked_at
        stops = self.garden.lap(here, self.heading, speed, now,
                                [f for f in self.air.flyers if f.kind == "petal" and f.sure],
                                lambda f: max(0.0, self.air.height(f, now) - self.air.LOW) / self.air.FALLS,
                                self._stand) if self.garden.popped and self._counts(self.garden.popped[-1][3]) else []
        flower = None if stops else self.garden.pick(self.mover.offset, speed, now, self._stand, self._petals_of)
        if flower is not None:
            if self._by_bloom(here):
                return True
            # Not by how near we are: that turned us to and fro at every step (simulator).
            still = now - (flower.came or now) <= self.garden.PATIENT and now - self.tracked_at <= self.COVERED
            stops = [still and self._stand(flower.x, flower.z) or flower.meet]
            if not still and math.dist(here, stops[0]) <= self.ARRIVE + self.ASIDE \
                    and math.dist(stops[0], (flower.x, flower.z)) < self.garden.ROUND - 1.0:
                flower.tries, stops = 3, []     # all dim round it, so no way to go round: leave it
        path: list | None = None
        for to in stops:
            leg = self.map.route(path[-1] if path else here, to, (0, 0) if path else self.heading)
            if leg is None:
                break
            path = (path or []) + leg
        if path is not None:            # empty if we're there
            self.goal, self.path = flower, path
            return True
        if flower is not None:
            flower.tries += 1
            self.replan = True
        # None in sight that counts: on over the field until there is one. From its inner
        # part we see nearly all of it, are soon at the next one, and don't risk the edges.
        self.goal = None
        if not self.path or not self._way_is_safe():
            self.path = self._flowers(here, inner=True)
        return True

    def _by_bloom(self, here) -> bool:
        """Stand right at the bloom we stick to, amid what it will throw. Balloons may cover
        all we know our place by: we've not moved, so that's no reason to walk off."""
        flower, now = self.garden.one, self.now()
        if self.homing or self.off_since is not None or flower is None \
                or flower not in self.garden.flowers or now > flower.until or flower.tries >= 3 \
                or self._petal_wanted() is None or now - (flower.came or now) > self.garden.PATIENT \
                or math.dist(here, (flower.x, flower.z)) > self.garden.STAND \
                or now - self.tracked_at > self.COVERED:
            return False
        if self.flowerless is not None:
            self.flowerless = now       # nor to think we died
        self.goal, self.path = None, []
        self._keys(set())
        return True

    def _petals_of(self, flower: Flower) -> float:
        """What a bloom is worth to a quest, 0 if it doesn't count its petals: in Clover
        four in five are green, and of 198 of those not one petal counted (Dec 28)."""
        colour = self._petal_wanted()
        if not self._counts(flower.hues):
            return 0.0
        # It throws a petal for each leaf: one blue among green ones is just one.
        return min(1.0, 0.4 + sum(part for hue, part in flower.leaves if is_hue(hue, colour))) \
            if colour and flower.leaves else 1.0

    def _counts(self, hues) -> bool:
        """Whether a quest counts the petals of a bloom with leaves of these hues, or may:
        those of some couldn't be read."""
        colour = self._petal_wanted()
        return not colour or not hues or any(is_hue(hue, colour) for hue in hues)

    def _pull(self, here) -> float:
        """What it's worth to go on to another part of the field, ``self.away``.

        Bees drop their tokens round us, so going for tokens alone keeps us
        where we are: there's always one more right here (andrew, Dec 25: it
        "gets focused in one specific area of the field and stays put")."""
        now, away = self.now(), self.away
        if away is not None and (away.tries or math.dist(here, (away.x, away.z)) < self.PART
                                 or not self.map.is_safe(away.x, away.z)):
            self.away, self.bound = None, False
        # Bound for it we stick to it, or we'd turn round for the next one halfway.
        if now - self.part >= self.PART_EVERY and not self.bound:
            self.part, self.away = now, self._left_long(here, now)
        if self.away is None:
            return 0.0
        # Balloons choose which part it is (_left_long), but don't make it worth more than the
        # tokens: at up to 5 times as much it walked past those it saw (simulator, Dec 28).
        return self._pulls(now - self.away.last)

    def _pulls(self, left):
        """What a part of the field is worth that we were in ``left`` seconds ago."""
        return np.clip(self.PULL * (left / self.LEFT - 1), 0.0, self.MOST)

    def _left_long(self, here, now: float) -> Spot | None:
        """The part of the field that pulls most, if any does yet."""
        rows, cols = self._safe_spots(self.central)
        if now - self.begun < self.LEFT or not self.lately or not len(rows):
            return None
        spots = np.array([self.map.centre(r, c) for r, c in zip(rows[::3], cols[::3])])
        when, x, z = np.array(self.lately).T
        near = np.hypot(spots[:, :1] - x, spots[:, 1:] - z) < self.PART
        left = now - np.where(near, when, self.begun).max(axis=1)
        if now - self.begun >= self.WAY:
            self.roamed.append(float((left < self.WAY).mean()))
        pull = self._pulls(left)
        if self.balloons:
            pull = pull * [self._shade(*p) for p in spots]
        far = np.array([walk(here, p) for p in spots]) / max(self._speed(), 1.0)
        best = int(np.argmax(pull * np.exp(-far / self.tours.HURRY)))
        since = now - float(left[best])
        return Spot(*spots[best].tolist(), "flowers", 1.0, since, since) if pull[best] > 0 else None

    def _passing(self, here, speed: float) -> list[tuple]:
        """Lobs, petals and blooms we can still get to, each with the seconds
        it has left."""
        now = self.now()
        return self.air.reachable(here, speed, now, self._stand) \
            + self.garden.reachable(here, speed, now, self._stand)

    def _stand(self, x: float, z: float) -> tuple[float, float] | None:
        """Where to stand for something in the air at (x, z)."""
        to = self.map.nearest_safe(x, z)
        return to if math.dist(to, (x, z)) <= 3.0 and not self._is_dim(*to) else None

    def _go_for_rings(self, here) -> bool:
        """Walk over the Precise Bee's targets while they last."""
        # From where a key pressed now takes hold: planned from where we are, the
        # first corner lay behind us by then, and we zigzagged to every ring.
        here = self._run_on()
        self.targets = self.precision.plan(here, self.heading, self._speed(), self.now())
        path: list = []
        for r in self.targets:
            if not self._in_reach(r.x, r.z):
                continue                        # past the edge
            to = self.map.nearest_safe(r.x, r.z)
            leg = self.map.route(path[-1] if path else here, to, (0, 0) if path else self.heading)
            if leg is None:
                break
            path += leg
            if math.dist(to, (r.x, r.z)) > self.precision.TOUCH:
                path.append(self._from_rim(r.x, r.z) or to)
                self.rimmed = self.now()
        if not path:
            self.targets = []
            return False
        self.goal, self.path = None, path
        return True

    def _stay(self, here) -> bool:
        """A second at the last ring of a set (andrew, Dec 23): take the tokens
        that lie right there, or else stand on it."""
        ring = self.precision.staying(self.now()) if self.ai.precise else None
        if ring is None:
            return False
        near = [s for s in self.memory.spots if s.hits >= 2 and s.tries < 3
                and math.dist((s.x, s.z), ring) <= self.BY_RING]
        to = min(near, key=lambda s: math.dist((s.x, s.z), here), default=None)
        spot = self.map.nearest_safe(*(ring if to is None else (to.x, to.z)))
        self.goal = to
        # We run on a few studs after letting go, and that's still by the ring.
        self.path = [] if to is None and math.dist(self._run_on(), spot) <= self.ON_IT \
            else self.map.route(here, spot, self.heading) or [spot]
        return True

    def _await_rings(self, here) -> bool:
        """Make for the middle while the rings we've just set off are landing:
        they come down up to 45 studs away, and running on to the next token
        took us away from half of them."""
        if not self.ai.precise or not (self.precision.landing(self.now())
                                       or self.precision.missing(self.now())):
            return False
        to = self.map.nearest_safe(*self.map.middle)
        if math.dist(here, to) < 6.0:
            return False
        self.goal, self.path = None, self.map.route(here, to, self.heading) or [to]
        return True

    def _from_under(self, here) -> list[tuple[float, float]]:
        """The way out from under a leaf or a cap, when we landed there and
        know nothing of the field yet: towards the flowers in sight. Bamboo's
        trips ended there, going to and fro on two squares (simulator)."""
        # With nothing but leaves in sight there's no telling how close the camera is.
        close = self.now() - self.closed_at <= 1.0 or self.map.flower_share < self.BARE
        if not close or self.map.safe.sum() >= self.ROOM:
            self.under = None
            return []
        if self.under is None or math.dist(here, self.under) < 3.0:
            # On our way out we turn only for flowers that plainly lie to one side.
            way = self._flowers_way(self.LEANING if self.under_way != (0.0, 0.0) else 0.0)
            before, self.under_view = self.under_view, (self.map.view[0] > 0).copy()
            same = before is not None and before.shape == self.under_view.shape \
                and float((before != self.under_view).mean()) < 0.01
            self.under_legs = self.under_legs + 1 if same else 0
            if self.under_legs >= self.NO_USE:
                # A leaf isn't this wide: we push against a wall. Beside rose
                # that went on for the whole trip (simulator).
                self.under_legs = 0
                a = math.atan2(self.under_way[1], self.under_way[0]) + self.rng.uniform(0.5, 1.5) * math.pi
                way = math.cos(a), math.sin(a)
            elif same and self.under_way != (0.0, 0.0):
                way = self.under_way
            elif self._off_course(way, here):
                # From under a leaf beside clover only blue flower was in sight.
                # We went there, off the ledge, and stayed all trip (simulator).
                way = self._to_middle(here)
            elif way is None and self.under_way != (0.0, 0.0):
                # Flowers all round now: straight on gets us out soonest. Any way
                # at all led back, and off coconut's edge (simulator).
                way = self.under_way
            elif way is None:   # nothing in sight, or all round: any way will do
                a = self.rng.uniform(0.0, math.tau)
                way = math.cos(a), math.sin(a)
            self.under_way = way
            self.under = here[0] + way[0] * 14.0, here[1] + way[1] * 14.0
        return [self.under]

    def _to_middle(self, here) -> tuple[float, float] | None:
        """Which way the field's middle should be, going by where the route
        usually ends; None if it's so near that we may as well be past it.
        Coconut's route ends by the middle, and landings differ by more than
        that: the guess led off its edge with its flowers in sight (simulator)."""
        if self.arrive is None or math.hypot(*self.arrive) < self.SURE_WAY:
            return None
        dx, dz = -self.arrive[0] - here[0], -self.arrive[1] - here[1]
        n = math.hypot(dx, dz)
        return (dx / n, dz / n) if n >= self.SURE_WAY else None

    def _off_course(self, way: tuple[float, float] | None, here) -> bool:
        """Does ``way`` lead off from where the field should be, or nowhere?"""
        to = self._to_middle(here)
        return to is not None and (way is None or way[0] * to[0] + way[1] * to[1] < 0.0)

    def _on_flowers(self, dx: float = 0.0, dz: float = 0.0) -> bool:
        """Any flowers within some 4 studs of us in the last look, or of a spot
        that far right and up of us?"""
        ground, xs, ys, (h, w) = (*self.map.view[:3], self.map.view[3][:2])
        v = vision.view()
        k = v["studs_per_pixel"] * 2560 / w
        j = int(np.argmin(np.abs(xs - v["player"][0] * w - dx / k)))
        i = int(np.argmin(np.abs(ys - v["player"][1] * h + dz / k)))
        n = max(1, round(4.0 / (k * (xs[1] - xs[0]))))
        return bool((ground[max(0, i - n):i + n + 1, max(0, j - n):j + n + 1] > 0).any())

    def _strangers(self) -> bool:
        """Do the last two looks that tell show flowers of another field's
        colours? In cactus' corner the camera was pushed in and saw little but
        strawberry's, far below, and we walked to them over the edge (live,
        Dec 23)."""
        # White fields have too little of either colour to go by (pineapple, live).
        if self.map.colour == "white" or len(self.first_signs) < 10 or len(self.signs) < 2:
            return False
        usual = float(np.median(self.first_signs))
        return min(abs(s - usual) for s in list(self.signs)[-2:]) > self.STRANGE

    def _flowers_ahead(self) -> bool:
        """Any flowers within some 4 studs of a spot 6 studs ahead of us?"""
        n = math.hypot(*self.heading) or 1.0
        return self._on_flowers(self.heading[0] / n * 6.0, self.heading[1] / n * 6.0)

    def _flowers_way(self, least: float = 0.0) -> tuple[float, float] | None:
        """Which way most of the flowers in the last look lie, if there is one;
        only if their middle is more than ``least`` studs away, and only if they
        are ours."""
        if self._strangers():
            return None
        ground, xs, ys, (h, w) = (*self.map.view[:3], self.map.view[3][:2])
        v = vision.view()
        i, j = np.nonzero(ground > 0)
        if not len(i):
            return None
        dx, dz = (xs[j] - v["player"][0] * w).mean(), (v["player"][1] * h - ys[i]).mean()
        n = math.hypot(dx, dz)
        if n < 1.0 or n * v["studs_per_pixel"] * 2560 / w < least:
            return None
        return float(dx / n), float(dz / n)

    def _on_from_look(self, way: tuple[float, float]) -> tuple[float, float]:
        """14 studs ``way`` from where the last look was taken. Planned anew at
        each step from where we were by then, one look took us 30 studs, over
        coconut's top (simulator)."""
        x, z = self.mover.offset
        then = self._gone_at(self.looked_before)
        return x + then[0] - self.gone[0] + way[0] * 14.0, z + then[1] - self.gone[1] + way[1] * 14.0

    def _safe_spots(self, inner: bool) -> tuple[np.ndarray, np.ndarray]:
        """Rows and columns of the map's safe squares; ``inner``: only of the field's middle half."""
        rows, cols = self.map.safe.nonzero()
        if inner and len(rows):
            (top, low), (left, right) = np.percentile(rows, (25, 75)), np.percentile(cols, (25, 75))
            mid = (rows >= top) & (rows <= low) & (cols >= left) & (cols <= right)
            if mid.sum() >= 5:
                rows, cols = rows[mid], cols[mid]
        return rows, cols

    def _flowers(self, here, inner: bool = False) -> list[tuple[float, float]]:
        """A long sweep over the flowers left longest, on from the way we're
        already going: boosters cross the field and pick tokens up on the way,
        they don't wait for them or fidget in one spot (andrew, Dec 21)."""
        now, best, best_score = self.now(), None, -math.inf
        c, (hx, hz) = self.coverage, here
        going = self.heading
        near, far = self.SWEEP
        rows, cols = self._safe_spots(inner or self.central)
        pick = self.rng.randrange(5)
        for r, q in zip(rows[pick::5], cols[pick::5]):
            x, z = self.map.centre(r, q)
            dx, dz = x - hx, z - hz
            d = math.hypot(dx, dz)
            if d > far:
                continue
            # The keys walk a diagonal first and then straight on.
            diag = min(abs(dx), abs(dz))
            ux, uz = math.copysign(diag, dx), math.copysign(diag, dz)
            spots = [(hx + ux / 2, hz + uz / 2), (hx + ux, hz + uz),
                     (hx + (ux + dx) / 2, hz + (uz + dz) / 2), (x, z)]
            score = sum(c.grown(*c.cell(*s), now) for s in spots) / 4 + 0.03 * self.rng.random()
            score -= 0.03 * max(0.0, near - d)      # short hops only if there's nothing else
            score -= 0.3 * sum(self._is_dim(*s) for s in spots)
            score += self.LEAN * self.by_balloons * self._by_balloons(x, z)
            if any(going) and diag + abs(dx) + abs(dz) > 0:
                first = (dx, dz) if diag < 1.0 else (ux, uz)
                n = math.hypot(*first) * math.hypot(*going)
                score += 0.12 * (first[0] * going[0] + first[1] * going[1]) / max(n, 1e-6)
            if score > best_score:
                best, best_score = (x, z), score
        path = self.map.route(here, best, self.heading) if best is not None else None
        return path or [self.map.middle]

    # ---------------------------------------------------------------- loop
    def _blind(self) -> bool:
        """Stand still while the screen can't be read. Live, Dec 22, one
        screenshot hung for 80 seconds on strawberry with the keys down."""
        waited = self.now() - self.look_done
        if waited < self.BLIND:
            return False
        if not self.blind:
            self.blind = True
            log.info("No look at the screen for %.1f s; standing still.", waited)
            self._keys(set())
        if waited > self.BLIND_OUT:
            from .gather import OFF_FIELD_REASON, LeaveField
            log.info("Can't read the screen; ending the trip.")
            raise LeaveField(OFF_FIELD_REASON)
        return True

    def _look_at_quests(self) -> None:
        """See in the pinned quest how far we are. Without it, or once a part of it is
        gone from there, stand still and open the quest log, once we know our place and no look at
        the field is under way: it would show the menu."""
        watch = getattr(self.trip, "quests", None)
        if watch is None or not watch.due() or not self.tracked \
                or self.trip.look_at_quests(walking=True):
            return
        self._settle()
        until = self.now() + self.STOPPED + 1.0
        while not (self.eyes.idle and self.looker.idle):
            if self.now() > until:
                return                  # try again at the next step
            look, done = self.eyes.poll(), self.looker.poll()
            if look is not None:
                self._seen(look)
            if done is not None:
                self._tokens(*done)
            self.game.control.sleep(self.TICK)
        began = self.game.control.now()
        try:
            self.trip.look_at_quests()
        finally:
            self.paused += self.game.control.now() - began
            self.replan = True

    def step(self) -> None:
        if self.game.away():
            self._keys(set())
            self.game.wait_for_front()
            self.last_step = self.now()
            self.replan = True
        if not self.homing:
            # On the last look's picture: a screenshot of its own could hang
            # here with the keys down.
            self.trip.check(frame=self.newest)
            self._look_at_quests()
        look = self.eyes.poll()
        if look is not None:
            self._seen(look)
        done = self.looker.poll()
        if done is not None:
            self._tokens(*done)
        if self.eyes.idle and self.now() - self.last_look >= self.LOOK_EVERY:
            self.last_look = self.now()
            self.eyes.start(self._see)
        before = self.last_step
        self._count()
        # Not a step before the first look: we may have landed on a rim or beside
        # an edge, and a step the wrong way is one we can't take back.
        first = self.newest is None and self.now() - self.begun < self.FIRST
        if self._blind() or first:
            self.game.control.sleep(self.TICK)
            return
        was, here = self._been(before), self._been(self.last_step)
        for s in self.memory.touched(*here, self.now(), was):
            if s.counted:
                self.trip.tokens[s.kind] += 1
                self._took(s.kind)
                self.game.stats.add(f"tokens: {s.kind}")
            if s is self.goal:
                self.goal = None
            if s.kind == "target practice":
                self.precision.due = self.now()
            self.replan = True
        now = self.now()
        self.garden.step(here, now)
        for f in self.air.step(was, here, now):
            self.trip.tokens[f.kind] += 1
            self.game.stats.add(f"tokens: {f.kind}")
            self.replan = True
        if self.goal is not None and isinstance(self.goal, (Flyer, Flower)) \
                and self.goal not in self.air.flyers and self.goal not in self.garden.flowers:
            self.goal, self.replan = None, True     # caught, landed, or popped
        for r in self.precision.walked(was, *here, now):
            self.trip.rings[r.colour] += 1
            self.replan = True
            if self.precision.full_at == now:
                self._took("token link")        # a full set takes them all, as a link does
        self.coverage.visit(*self.mover.offset, now)
        if not self.lately or now - self.lately[-1][0] >= 0.25:
            self.lately.append((now, *self.mover.offset))
            while now - self.lately[0][0] > self.WAY:
                self.lately.popleft()
        if not self.homing and self.now() - self.begun < self.CAME and \
                (not self.came or math.dist(self.came[-1], here) >= 1.0):
            self.came.append(here)
        if self.pattern is not None and not self.homing and self.pattern.wants_more(self):
            self.replan = True
        if self.replan:
            self._plan()
        self._go()
        if self.replan and not self.path:       # got there: straight on to the next thing
            self._plan()
            self._go()
        self.game.control.sleep(self.TICK)

    def _home_start(self) -> tuple[float, float]:
        """Where in the field to go for the way home: the start of it, or, if
        that's beside the field, where we first came in from there."""
        return self.map.nearest_safe(*(self.way_back[0] if self.way_back else self._home_spot()))

    def _home_spot(self) -> tuple[float, float]:
        """Where the way home starts: where the route into the field ends, or
        a set way from there."""
        x, z = self.usual or self.landed or self.start or (0.0, 0.0)
        return x + self.home[0], z + self.home[1]

    def _usual(self) -> tuple[float, float] | None:
        """Where the route into this field usually leaves us. The way home is
        made for that spot, but live we landed up to 30 studs apart from trip
        to trip, and walked home from wherever that was (Dec 22-23)."""
        if self.arrive is None:
            return None
        landed = self.landed or self.start or (0.0, 0.0)
        lies = self.map.lies()
        spot = tuple(at if m is None else m + a for m, a, at in zip(lies, self.arrive, landed))
        x, z = landed[0] - spot[0], landed[1] - spot[1]
        log.info("Landed (%s, %s) from the usual spot.", *(
            "?" if m is None else f"{off:.0f}" for m, off in zip(lies, (x, z))))
        # An edge we didn't see leaves that way as it is, but not if we landed
        # beside the field: then only the way we came leads back there.
        if None in lies and (self.way_back or lies == (None, None)
                             or self.drifted and (self.start is None or self.landed is not None)):
            return None
        self.way_back = []
        return spot

    def _go_home(self) -> None:
        """Walk back to where the route into the field ended, still watching
        the map and the edges. Walking there blind took us off clover's edge
        and the route home then started a level too low (Dec 21)."""
        self.homing = self.replan = True
        self.way_back = way_out(self.came, self.map.is_safe)
        self.usual = self._usual()
        if self.home != (0.0, 0.0):
            self.way_back = []      # it starts on the flowers then, wherever we came in
        until = self.now() + self.HOME_SECONDS
        short: tuple[float, float] | None = None        # where we stood short of it before
        while self.now() < until:
            # Where we'd stand if we let go now: going by where we are, we rocked
            # to and fro over the spot at 45 studs a second until the time was
            # up (mountain top, simulator).
            x, z = self._run_on()
            # Worked out anew each time, as _plan does: on cactus the map
            # changed, and we stood at the new spot waiting to be at the old.
            start = self._home_start()
            # Once we've let go, a stud farther off will do: having walked just
            # past the spot is there too for _steer, and with 3 studs between
            # them we stood waiting until the time was up (mushroom, simulator).
            there = math.hypot(x - start[0], z - start[1]) <= (2.5 if self.held else self.NEAR)
            sure = self.start is None or self.now() - self.tracked_at < self.SURE
            if there and sure and not self._way_lost() and not self.map.avoiding:
                self._settle()
                x, z = self._run_on()
                # The look from here may show more of the field: on blue flower
                # the usual spot lay past what we'd seen, and we stopped 32 studs
                # short, where the map had ended (simulator).
                start = self._home_start()
                if math.hypot(x - start[0], z - start[1]) <= self.NEAR:
                    return
                if short is not None and self.tracked and math.dist(short, (x, z)) < 2.0:
                    # We go there and don't get on: the field's side holds us.
                    # Under spider's we pushed until the time was up (simulator).
                    log.info("Held up on the way back at (%.0f, %.0f); jumping.", x, z)
                    self.mover.jump()
                short = x, z
                self.replan = True
                continue
            if self.map.avoiding and (there or until - self.now() < self.DASH_SECONDS):
                # A mob stands by the start. The way home is worked out from
                # that very spot, so run there past it as the last thing.
                self.dash = self.replan = True
                self.map.unavoid()
            self.step()
        # Live (clover, laps 14 and 22, Dec 24) a look took up to 4 seconds: the time
        # was up before we got there, with our place long unseen, and the walk home
        # set off 30 studs from its start. Standing still, one look will do.
        log.info("Couldn't get back to the start of the walk home in time.")
        self._settle(self.STAND_SECONDS)

    def _walk_out(self) -> None:
        """Out of the field to where we landed beside it, by the way we came
        in. The map has nothing there, so go by our place alone, and not by
        keys only: over 60 studs that took us 10 too far, off pepper's cliff
        (simulator)."""
        if not self.way_back or math.dist(self.way_back[0], self.mover.offset) > 2 * self.NEAR:
            return
        self.out, self.trip.walking_out = list(self.way_back[1:]), True
        self.replan, until = True, self.now() + self.OUT_SECONDS
        while self.out and self.now() < until:
            self.step()
        self._settle()
        self.out = None

    def _settle(self, seconds: float = 2.5) -> None:
        """Stand still and see where we are. With haste we run on 4 to 6 studs
        after the keys come up, and the way home is walked blind from here
        (simulator, Dec 22)."""
        self._keys(set())
        still, until = self.now() + self.STOPPED, self.now() + seconds
        # With the screen stalled there's nothing to go by yet: spider's walk home
        # began 8 studs off as it stalled right then (simulator). Nor is one look
        # enough that doesn't fit: the next one looks wider, and without our place
        # the last 13 studs out of cactus aren't walked (simulator).
        while self.now() < until:
            look = self.eyes.poll()
            if look is not None:
                self._seen(look)
                if self.tracked and look.at >= still:
                    self.settled = self.mover.offset
                    return
            if self.eyes.idle:
                self.eyes.start(self._see)
            self._count()
            self.game.control.sleep(self.TICK)

    def run(self) -> None:
        """Walk until the trip ends (LeaveField, or a stop)."""
        from .gather import DISCONNECTED_REASON, NO_HONEY_REASON, OFF_FIELD_REASON, LeaveField
        # The haste reader takes a picture of its own twice a second, and the
        # keys wait for it. The last look's will do.
        speed = self.mover.speed
        own = getattr(speed, "grab", None)
        if hasattr(speed, "patience"):
            speed.patience = self.PATIENCE
        if own is not None:
            speed.grab = lambda: own() if self.newest is None else self.newest
        done = threading.Event()
        if self.game.control.real_time:
            threading.Thread(target=self._let_go_if_stuck, args=(done,), name="let-go",
                             daemon=True).start()
        try:
            while True:
                self.step()
        except LeaveField as leave:
            if self.trip.walks_home \
                    and leave.reason not in (OFF_FIELD_REASON, NO_HONEY_REASON, DISCONNECTED_REASON):
                self._go_home()
                self._walk_out()
            x, z = self._run_on()
            sx, sz = self._home_spot()
            # Stood still since a look showed our place: that stays good.
            known = self.now() - self.tracked_at < 1.0 or self.settled == self.mover.offset
            log.info("End of trip at (%.1f, %.1f), %.1f studs from the start of the way home "
                     "(%s), place %s", x, z, math.hypot(x - sx, z - sz),
                     "the usual spot" if self.usual else "the saturator" if self.start and not self.landed
                     else "where we landed",
                     "known" if known else "guessed")
            self.trip.place_known = leave.reason != OFF_FIELD_REASON \
                and (self.usual is not None or self.start is not None and self.landed is None
                     or not self.drifted) \
                and known and math.hypot(x - sx, z - sz) <= self.BACK
            self.trip.start_outside = not self.map.is_safe(sx, sz)
            at = self.start or (None if self.landed else (0.0, 0.0))
            self.trip.saturator = at and (at[0] - sx, at[1] - sz)
            self.trip.apart = self.memory.apart
            self.trip.roamed = float(np.mean(self.roamed)) if self.roamed else None
            if self.shaded:
                log.info("Balloons: beside %.1f of them on average, beside none %.0f%% of the time",
                         float(np.mean(self.shaded)), 100 * float(np.mean([n == 0 for n in self.shaded])))
            if self.garden.seen or any(self.air.seen.values()):
                log.info("Blooms: %d seen, %d popped, %d of %d petals caught; %d of %d lobs caught",
                         self.garden.seen, self.garden.pops, self.air.caught["petal"], self.air.seen["petal"],
                         self.air.caught["lob"], self.air.seen["lob"])
            self.mover.x, self.mover.z = x - sx, z - sz     # from here on that's (0, 0)
            raise
        finally:
            done.set()
            if own is not None:
                speed.grab = own
            if hasattr(speed, "patience"):
                speed.patience = 0.0
            for worker in (self.eyes, self.looker):
                worker.close()
            self.newest = None
            self._count()
            if self.zooming is not None:
                self.inp.key_up("o")
            if self.held:
                self.inp.keys_up(sorted(self.held))
            self.held = set()
            self.mover.held = ()
