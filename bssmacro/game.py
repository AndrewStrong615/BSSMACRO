"""The game context: shared helpers every task uses.

``Game`` bundles settings, input, screen, timers and routes, and offers the
building blocks the tasks are made of: reset to the hive, travel a route,
read the backpack, convert honey, place sprinklers and reconnect.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import constants
from .album import Album
from .config import DATA_DIR, Config, private_link_code, shared_link
from .core import honey, layout, messages, priority, vision
from .core.blocked import BlockWatch
from .core.buffs import BAR_ROWS, SpeedReader
from .core.control import Control
from .core.glance import Glance
from .core.input import InputBackend
from .core.mobs import news_corner
from .core.movement import Mover
from .core.routes import (
    HIVE_SPACING_TILES,
    Route,
    RouteBlocked,
    RouteBook,
    RouteError,
    walk_to_ramp,
)
from .core.screen import Rect, Screen
from .core.trail import Launch, Trail
from .installed import plain_dlls
from .menus import prompt_shows
from .questdata import Quest
from .state import State
from .stats import Stats
from .tasks.fielditems import FieldItems
from .tasks.fieldboost import FieldBoost
from .tasks.system import use_due_items
from .team import Team, same_link
from .webhook import Webhook

log = logging.getLogger(__name__)

# Natro resets and walks to the red cannon again this often before it gives up.
CANNON_TRIES = 10
SLOT_DOUBT = 3          # misses in a row until we look again which hive is ours

TRAIL_SIZE = 960, 600          # of the window's middle, in a picture of the way
HIVE_LOOK_GAP = 0.1             # s between looks along the hives kept without a prompt in them
HIVE_COUNT = 6
FLOWERS_REQUIRED = {"cactus"}  # mixed fields whose flower mix we check on arrival
HIVE_PAD_TILES = 2.0          # from the hive wall out onto its pad
# From the ramp end to where hive 1's prompt would come up: live (Dec 24) hive 5's
# came up at 40.7 in one go (lap 18), hive 3's at 22 in short steps (lap 17).
HIVE_PROMPT_TILES = 3.8
HIVE_ROW_TILES = HIVE_SPACING_TILES * HIVE_COUNT      # from the ramp end to past hive 6
FIND_TRIES = 3                # walks along the row to see which hive is ours
# Further than this share of a hive from the middle of any, a reading is walked again.
# Live (Dec 25) 45.7 tiles, half a tile past the line from hive 5 to 6, was taken for 6;
# the start before had read 39.0 for the same hive. Hive 2 read 12 to 15 in earlier laps.
HIVE_DOUBT = 0.3
# What a gifted Hasty Bee, Hasty Guard or both make of the walk speed.
HASTY_BOOSTS = 1.15, 1.1, 1.265
# What can be missed: how often in a row until we say so, and how. A cannon that's missed
# was tried ten times already.
MISSES = {
    "cannon": (1, "Can't reach the cannon", " Or set Travel by to Walk, under Fields > Getting around."),
    "field": (3, "Keeps missing the field", " Without a parachute, set Travel by to Walk, under Fields > "
                                            "Getting around."),
    "hive": (3, "Keeps missing your hive", ""),
}
HIVE_WALL_TILES = 10.0       # from a hive's pad into the hive wall, with some to spare
# From the spawn pad to each hive's pad, facing the hives: keys and tiles (Natro's slotMove).
SPAWN_TO_HIVE = (
    (("d", 4), ("dw", 20)),
    (("wd", 13), ("w", 6)),
    (("w", 20), ("s", 4)),
    (("aw", 13), ("w", 6)),
    (("a", 4), ("aw", 20)),
    (("aw", 12), ("a", 13), ("aw", 10)),
)
AWAY_SECONDS = 3.0          # s that another window may be in front before we take Roblox back
ROUTE_LOOK_GAP = 0.01       # s between looks at our speed on a route; Natro never pauses
CLAIM_TRIES = 4             # walks along the row for a free hive, as Natro does
FIELD_CHECK_SECONDS = 1.5
FIELD_CHECK_MIN_TEXT = 40     # bright pixels in the pollen counter crop
SPRINKLER_RETRY_SECONDS = 2.0
SPRINKLER_READ_SECONDS = 6.0      # a read takes about 2.5 s
# The hive score of the better side after a reset: 0.12 or more in 419 of 421
# resets (laps 1-23, Dec 23-24), and 0.10 in the two that showed no hive. At
# 0.15 it reset eight times in a row in front of our own hive (lap 23, 0.14).
HIVE_SEEN_SCORE = 0.115
HIVE_BEHIND_SCORE = 0.15    # more than the side without our hive has shown (0.12, Dec 27)
FIRST_RESETS = 3            # for the hive to show, while it never has or may not be ours
# Resets in a row with no sign of our hive until we look for a hive again.
LOST_RESETS = 4
HIVE_PROMPT_SECONDS = 0.6   # for our prompt to come up where the walk home ends
GONE_SECONDS = 2.0          # without Roblox's window until it counts as closed
FLOWERS_MIN_PERCENT = 1.0   # each of red and blue, on a mixed or white field
# Or red flowers, blue ones and leaves by how the colours compare: cactus from
# the cannon 3-5, 2.5-4 and 74-79; hive pads 3, 1 and 45; the red cannon 10% leaves.
AMONG_LEAVES_PERCENT = (1.5, 2.0, 40.0)


class GameGone(Exception):
    """Roblox closed, or lost its connection: whatever we were at, only rejoining helps."""


@dataclass
class Game:
    cfg: Config
    inp: InputBackend
    screen: Screen
    control: Control
    state: State
    routes: RouteBook
    stats: Stats = field(default_factory=Stats)
    webhook: Webhook = field(default_factory=Webhook)
    # Set by the Discord bot's !field command: gather only here until cleared.
    field_override: str | None = None
    # A field booster's announcement named this field: gather there until
    # boost_until (control time). See BoosterTask.
    boosted_field: str | None = None
    boost_until: float = 0.0
    # What the quest log says (QuestLogTask): our quests by giver, or None if it
    # wasn't read; the field to gather in next; and the timers of what else they need.
    quests: dict[str, Quest] | None = None
    quest_field: str | None = None
    quest_tokens: frozenset = frozenset()       # kinds of tokens that quests count
    quest_timers: set[str] = field(default_factory=set)
    quest_log: object = None            # what reads the log (LogReader), once it has
    quest_waits: str = ""               # what holds the quests up, if anything (see quests.held_up)
    unfed: set[str] = field(default_factory=set)    # fruit that we couldn't feed when last tried
    no_ant_pass: bool = False           # the Ant Challenge said so when last asked
    quest_pace: dict[str, str] = field(default_factory=dict)    # finished since we started, by giver
    # When a giver is worth another visit, by state.clock: the last one went wrong.
    quest_later: dict[str, float] = field(default_factory=dict)
    wall_clock: object = time.time   # real time, for hourly events like Mondo
    mover: Mover = None  # type: ignore[assignment]
    reset_wait: float | None = None
    reset_tries: int = 10      # resets until we see our hive, as Natro
    debug_dir: Path = DATA_DIR / "debug"   # frames saved for diagnosis
    album: Album | None = None      # the player's own pictures of the fields; only for a real game
    told_to_wait: int | None = None     # seconds a stop still needs, if it said so
    only_look: set[str] = field(default_factory=set)    # stops to open, picture and close again
    check_arrival: bool = False            # test rounds: look whether we landed in the field
    watch_blocks: bool = True              # routes notice a wall in the way (core/blocked.py)

    def __post_init__(self):
        if self.reset_wait is None:
            self.reset_wait = self.cfg.character.reset_wait
        if self.mover is None:
            speed = None
            if self.cfg.character.haste_compensation:
                speed = SpeedReader(self.grab, self.control, self.cfg.character.walkspeed)
            self.mover = Mover(self.inp, self.control, self.cfg.character.walkspeed, speed)
        self._glance = Glance(self.grab, self.control.now)
        self._bar = Glance(self.grab_buff_bar, self.control.now)    # for the speed reader
        self._glancing = False
        self._trail = Trail(self.grab_middle, self.control.now)     # of the last route played
        self._launch: Launch | None = None      # and how its cannon fired
        self._way = ""                  # how that went, in words
        self._cant_front = False        # Windows doesn't let us bring Roblox to the front
        self._hive_looks: list[tuple[float, np.ndarray]] = []   # of the last walk along the hives
        # How often to reset for the hive to show: a few times until it has shown
        # once, so a hive that doesn't look like one to us costs little.
        self._resets = FIRST_RESETS
        self._dim = False               # whether a picture of a hive with little gold is saved
        self._promptless: int | None = None     # resets in a row with no sign of our hive, once
        #                                         we've looked for our hive
        self._claiming = False          # looking for our hive, or for a free one
        self.can_rejoin = False         # somebody rejoins for us once we raise GameGone
        self.gone = False               # we did, and nobody has looked since
        self._private_misses = 0        # failed joins in a row, with the one we're at
        self._switches = True        # whether a running Roblox takes a link to another server
        self._reset_moves: int | None = None    # inp.moves after the last reset that showed our hive
        self.newest: tuple[float, np.ndarray | None] = 0.0, None    # last picture, and when
        self.at_hive = False
        self.current_field: str | None = None
        self.last_convert = self.last_balloon = self.control.now()
        self.makes_balloons = False         # an Inflate Balloons token showed: see tasks/roam.py
        self._honey: tuple[int, float] | None = None   # honey at the last visit, and when
        self._honey_seen: list[int] = []    # honey read while the balloon converted
        # Set by the scheduler: returns True when a higher-priority task
        # wants to cut the current gather trip short.
        self.interrupt_check = lambda: False
        self.field_boost = FieldBoost(self)
        self.field_items = FieldItems(self)
        self.team = Team(self.cfg)      # the player's other accounts (the engine has the real one)
        self.team.game = self
        self._instance: str | None = None       # the public server we joined by its id
        self._public = False                    # we asked for any public one
        self._roblox_log = RobloxLog()
        self.walkspeed_doubt: str | None = None     # why the setting may be wrong; see _doubt_walkspeed
        # What the player should know and can do something about, by its name: when it
        # was first seen, and what to do. The window shows it.
        self.troubles: dict[str, tuple[float, str]] = {}
        self._missed: dict[str, int] = {}           # misses in a row; see missed
        self.honey_text_seen = False    # the "(+N/sec)" by the honey has shown on this screen

    # ------------------------------------------------------------ status
    def status(self, text: str) -> None:
        self.stats.current_task = text
        log.info(text)

    def notify(self, title: str, text: str = "", level: str = "info",
               screenshot: bool = False, ping: str = "", kind: str = "") -> None:
        """``ping``: which of ``discord.pings`` this is. ``kind``: see webhook.py."""
        image = None
        if screenshot and self.webhook.enabled:
            # With the game closed there'd be the desktop in its place, and what's open there.
            try:
                image = self.grab() if self.screen.locate() else None
            except Exception as exc:    # noqa: BLE001 - the words still help
                log.debug("No picture for “%s”: %s", title, exc)
            image = image if image is not None and image.size else None
        self.webhook.send(title, text, level, image, self.cfg.discord.pings.get(ping, False), kind)

    def trouble(self, title: str, text: str) -> None:
        """Something's wrong that only the player can put right. Said once in a run, in the log,
        on Discord and in the window: without Discord nobody would hear of it otherwise."""
        if title not in self.troubles:
            self.troubles[title] = time.time(), text
            log.warning("%s. %s", title, text)
            self.notify(title, text, "warn")

    def missed(self, what: str) -> None:
        """We didn't get to ``what`` (a key of MISSES). In a row it's seldom bad luck."""
        self._missed[what] = self._missed.get(what, 0) + 1
        most, title, more = MISSES[what]
        if self._missed[what] >= most:
            self.trouble(title, f"Is your walk speed {self.cfg.character.walkspeed:g}? The game's settings show "
                         f"it while you have no haste, and it's set under Your hive.{more} Shift Lock has to be off.")

    def reached(self, what: str) -> None:
        self._missed.pop(what, None)

    def read_text(self, image: np.ndarray, timeout: float = 20.0, scale: int = 3) -> str:
        """Windows OCR of part of a frame ("" where it isn't available)."""
        from .core import ocr
        return ocr.read_text(image, scale=scale, timeout=timeout)

    def grab(self) -> np.ndarray:
        frame = self.screen.grab()
        self.newest = time.time(), frame    # for the hourly report and the web page
        return frame

    def grab_prompt(self) -> np.ndarray:
        """Like :meth:`grab`, but only where the "E" prompts show; the rest is
        black. Natro takes just that box while a key is held, so it stops soon
        after the prompt comes up. A whole window is about 40 times the pixels,
        and on a busy PC (live, lap 5, Dec 23) we ran on past our hive.
        """
        width, half = self.screen.rect.width, vision.PROMPT_BOX_HALF_WIDTH
        return self._grab_top(vision.PROMPT_BOX_ROWS[1], max(0, width // 2 - half),
                              min(width, width // 2 + half))

    def grab_hive_signs(self) -> np.ndarray:
        """Like :meth:`grab_prompt`, with the "View Hive" sign next to it."""
        width, half = self.screen.rect.width, vision.PROMPT_BOX_HALF_WIDTH
        return self._grab_top(vision.PROMPT_BOX_ROWS[1], max(0, width // 2 - half),
                              min(width, width // 2 + vision.VIEW_HIVE_RIGHT))

    def grab_buff_bar(self) -> np.ndarray:
        """Like :meth:`grab_prompt`, for the row of buffs our speed is read from.

        Natro's Walk copies a strip of 30 rows for it, over and over. We copied
        the whole window as often, 14 times as much as this, and on andrew's PC
        single pictures then took 0.5 to 1.6 s while walking (lap 13, Dec 24).
        """
        r = self.screen.rect
        return self._grab_top(BAR_ROWS, 0, r.width)

    def _grab_top(self, rows: int, x0: int, x1: int) -> np.ndarray:
        """The window's top ``rows`` from ``x0`` to ``x1``, in a black window."""
        r = self.screen.rect
        rows = min(r.height, rows)
        frame = np.zeros((r.height, r.width, 3), np.uint8)
        frame[:rows, x0:x1] = self.screen.grab(Rect(r.left + x0, r.top, x1 - x0, rows))
        return frame

    def grab_middle(self) -> np.ndarray:
        """Us and what's around us, a third the size: to look back at a walk.
        Less than twice as much to copy as one look at the buff bar."""
        r = self.screen.rect
        w, h = min(r.width, TRAIL_SIZE[0]), min(r.height, TRAIL_SIZE[1])
        return self.screen.grab(Rect(r.left + (r.width - w) // 2, r.top + (r.height - h) // 2,
                                     w, h))[::3, ::3].copy()

    def look(self) -> np.ndarray | None:
        """A picture for a check made with a key held down: the newest one
        there is while :meth:`_walking` (None before the first), else a
        screenshot taken now."""
        return self._glance.newest() if self._glancing else self.grab()

    @contextmanager
    def _walking(self):
        """Routes and the search for our hive: no walk waits for a screenshot.

        Enter with no key held. Off when a test or the simulator drives the
        clock: a thread of its own has no part in pretend time.
        """
        if self._glancing or not self.control.real_time:
            yield
            return
        reader = self.mover.speed if isinstance(self.mover.speed, SpeedReader) else None
        own, every = reader.grab if reader else None, self.mover.every
        self._cant_front, self.mover.attend = False, self.wait_for_front
        self._bar.fresh()
        self._glancing, self.mover.every = True, ROUTE_LOOK_GAP
        if reader:
            reader.grab, reader.newest_only = self._bar.newest, True
        try:
            with priority.above_normal():
                yield
        finally:
            self._glancing, self.mover.every, self.mover.attend = False, every, None
            if reader:
                reader.grab, reader.newest_only = own, False

    # -------------------------------------------------------- reading UI
    def backpack(self) -> int | None:
        """Backpack fill 0-100, or None if the pollen meter can't be read."""
        pct = vision.backpack_percent(self.grab(), self.cfg.capture.backpack_offset)
        if pct is not None:
            self.stats.backpack = pct
        return pct

    def disconnected(self) -> bool:
        return vision.is_disconnected(self.grab())

    def night(self) -> bool:
        """Whether it's night here. A light picture is day at once; else look down
        at the ground around us (Natro's nm_confirmNight), and once more in case
        the game isn't all there yet. The next reset puts the camera back."""
        light = vision.brightness(self.grab())
        log.debug("Brightness %.2f", light)
        if light >= DAYLIGHT:
            return False
        self.focus_roblox()
        self.inp.tap("pageup", 10)
        self.inp.tap("o", 7)
        for _ in range(3):
            self.control.sleep(0.7)
            if vision.night_ground(self.grab()):
                return True
        return False

    # ------------------------------------------------------------- focus
    def focus_roblox(self) -> bool:
        """Make sure key presses go to Roblox and not another window.

        Finds the window, brings it to the front and clicks once inside it
        (near the top left, away from buttons, the spot Natro uses) so the
        game has keyboard focus.
        """
        if self.screen.is_foreground():
            self.screen.locate()        # it may have been moved or made another size
            return True
        if not self.screen.locate():
            log.error("Roblox window not found. Open Bee Swarm Simulator first.")
            return False
        ok = self.screen.activate()
        self.control.sleep(0.3)
        self.screen.locate()        # it had no size while it was minimized
        self.park_mouse()
        self.inp.click()
        self.control.sleep(0.2)
        if not ok and not self.screen.is_foreground():
            log.error("Could not bring Roblox to the front. Click on the Roblox "
                      "window, then press %s.", self.cfg.hotkeys.start.upper())
            return False
        return True

    def away(self) -> bool:
        """Whether another window gets our keys (one that Windows lets us put behind Roblox)."""
        return not self._cant_front and not self.screen.is_foreground()

    def wait_for_front(self) -> None:
        """Stand still while another window has the keyboard, then go on.

        Roblox gets no key then, and a route that walks on by the clock ends short: a
        click on another window for a second is 8 tiles. After AWAY_SECONDS we bring
        Roblox back ourselves; nobody may be there to do it.
        """
        if not self.away():
            return
        held, since = sorted(self.inp.held), self.control.now()
        paused = self.control.waited
        self.inp.keys_up(held)
        while not self.screen.is_foreground():
            if self.control.now() - since >= AWAY_SECONDS:
                self._cant_front = not self.focus_roblox()
                break
            self.control.sleep(0.05)
        self.control.check()
        self.inp.keys_down(held)
        away = self.control.now() - since
        self.control.waited = paused + away
        log.info("Another window was in front of Roblox for %.1f s; stood still meanwhile.", away)

    def click_in_window(self, x: float, y: float) -> None:
        """Click a spot in the Roblox window, then put the mouse away again
        (and keep collecting if we were)."""
        r = self.screen.rect
        held = self.inp.mouse_held
        self.inp.mouse_up()
        self.inp.click(r.left + int(x), r.top + int(y))
        self.park_mouse()
        if held:
            self.inp.mouse_down()

    def park_mouse(self) -> None:
        """Rest the mouse near the top left (Natro's spot), where bees seldom
        fly: a click on a bee opens its info card over the middle of the view."""
        r = self.screen.rect
        self.inp.move_mouse(r.left + min(350, r.width // 4), r.top + min(100, r.height // 8))

    # ---------------------------------------------------------- movement
    def reset_character(self) -> None:
        """Respawn at the hive with Esc, R, Enter, then set the camera.

        Every built-in route starts here: on the hive pad, camera facing
        the hive (so W walks toward the hives and D toward the ramp), zoomed
        out. That is the orientation Natro's paths are written for.
        """
        from . import menus
        # Natro's nm_Reset: until the hive is in view, reset again and wait a
        # second longer each time. Live (lap 10, Dec 24) the game froze during
        # a reset, no hive showed either way we looked, and the walk to
        # Dandelion went into the hives behind us.
        seen = lost = False
        tries = 1 if self._claiming else min(self._resets, self.reset_tries)
        attempt, more = 0, 1        # one more after a conversation
        while attempt < tries:
            attempt += 1
            self.status("Resetting to hive")
            self.inp.release_all()
            if not self.focus_roblox():
                self._check_it_runs()
            self.inp.press("esc")
            self.control.sleep(0.4)
            self.inp.press("r")
            self.control.sleep(0.3)
            self.inp.press("enter")
            self.control.sleep(self.reset_wait + attempt - 1)
            self.set_camera_pitch()
            shows = self.face_hive()
            ours = (not shows or self._promptless is not None) and self._wait_for(
                vision.our_pad_visible, 1.0, grab=self.grab_hive_signs)
            held = 0 if shows or ours else menus.talk(self)
            if held:
                # Live (Dec 28) a reset did nothing while Bucko was still talking, four
                # times, and then we went looking for a hive with the words still up.
                log.info("A conversation was still open (%d clicks); resetting again.", held)
                tries, more = max(tries, attempt + more), 0
            lost = not held and self._hive_is_lost(ours)
            if ours and not shows:
                self._note_dim_hive()
            if shows or ours:
                self._resets = self.reset_tries
                seen = True
                menus.close_card(self)
                break
            self._check_it_runs()
            menus.close_windows(self)           # one left open hides it (live, Dec 24)
            if lost:
                break
            if attempt < tries and not held:
                log.warning("Our hive isn't in view (try %d of %d); resetting again.",
                            attempt, tries)
        else:
            if self._resets < self.reset_tries:     # never seen it: don't try again
                self._resets = 1
        if self.cfg.character.reset_turn_offset:
            self.mover.turn(self.cfg.character.reset_turn_offset)
        self.standard_camera()
        self.mover.reset_origin()
        self.at_hive = True
        self.current_field = None
        self._reset_moves = self.inp.moves if seen else None
        self.stats.add("resets")
        if lost:
            log.warning("No sign of our own hive after %d resets, so we may have none here "
                        "(another server?). Looking for ours, or a free one.", LOST_RESETS)
            self._resets = 1            # enough of those
            self.ensure_hive()

    def _check_it_runs(self) -> None:
        """Break off what we're at if Roblox closed or lost its connection.

        Live (Dec 30, 9:15 AM) it closed on the way to the Wealth Clock. Rejoining had to
        wait until that was over: ten tries at the cannon, each with resets and a search
        for our hive, on the desktop. That took 14 minutes."""
        if not self.can_rejoin:
            return
        if self.screen.locate():
            if not self.disconnected():
                return
            what = "Roblox has lost its connection"
        else:
            self.control.sleep(GONE_SECONDS)    # not only for a moment?
            if self.screen.locate():
                return
            what = "Roblox has closed"
        self.gone = True
        raise GameGone(f"{what}; joining again")

    def _hive_is_lost(self, ours: bool) -> bool:
        """After a reset, with a sign of our own hive up or not: whether to look for our hive again.

        A new server gives us no hive, and we only claimed one at the start. Live (Dec
        27, 5:17 PM) andrew changed servers mid-run, and the way to the cannon began at
        the spawn pad. The hives showed more gold from there (0.37) than from our own
        pad, so only the signs at our pad count."""
        if self._claiming or self._promptless is None:
            return False
        self._promptless = 0 if ours else self._promptless + 1
        return self._promptless >= LOST_RESETS

    def _note_dim_hive(self) -> None:
        """The signs say we're there, though the hive has too little gold.

        Live (Dec 27) one full of blue bees, with a red board around it, scored 0.08 to
        0.12 from its own pad, and we reset up to ten times in a row standing on it."""
        log.info("The hives hardly show, but the signs at our own do: we're there.")
        if not self._dim:
            self._save_debug_frame(self.grab(), "dim_hives")
        self._dim = True

    def start_from_hive(self) -> None:
        """Stand as after a reset, with no second one if we still do.

        Live (Dec 24) every start reset four times, twice of them standing on
        the pad where the reset before had just put us. A reset is only left
        out if it showed our hive, no key has moved or turned us since, and
        our own prompt is still up; making honey in between is fine.
        """
        if (self._reset_moves == self.inp.moves
                and self._wait_for(vision.own_hive_prompt_visible, 1.0, grab=self.grab_prompt)):
            log.info("Still at our hive since the last reset.")
            return
        self.reset_character()

    def face_hive(self) -> bool:
        """You respawn facing toward or away from your hive. Look both ways and turn
        round if there's plainly a hive behind us. False if the view we keep shows none.

        In 273 of 276 resets (Dec 27) we respawned facing it. With little gold either
        way the other side sometimes had more: three times we kept that, and each
        time the walk to the cannon went the wrong way."""
        here = vision.hive_score(self.grab())
        self.mover.turn(4)
        self.control.sleep(0.3)
        turned = vision.hive_score(self.grab())
        behind = turned > here and turned >= HIVE_BEHIND_SCORE
        if not behind:
            self.mover.turn(4)
            self.control.sleep(0.2)
        log.info("Facing the hive (hive score %.2f before turning, %.2f after)",
                 here, turned)
        return (turned if behind else here) >= HIVE_SEEN_SCORE

    def set_camera_pitch(self) -> None:
        """Put the camera at the same height every reset, whatever it was.

        Roblox keeps the camera pitch through a respawn, so anything that
        tilted it (a person, a stopped trip) would change every later screen
        check. Like Natro Macro, go to the bottom limit, then step back up a
        fixed number of times. Checked live at the hive: from the bottom,
        PageUp steps 3-8 show the hive wall well (hive score 0.36-0.47).
        """
        pitch = self.cfg.character.camera_pitch
        if pitch < 0:
            return
        for _ in range(10):
            self.inp.press("pagedown")
        for _ in range(pitch):
            self.inp.press("pageup")
        self.control.sleep(0.2)

    def standard_camera(self) -> None:
        """Zoom all the way out, wherever the camera started.

        Five presses were relative to the starting zoom: live (round all7)
        the first trip after launch looked from 1.29 times too close all
        trip and the token finder skipped every look. Fifteen reach the
        zoom limit from fully in.
        """
        for _ in range(15):
            self.inp.press("o")
            self.control.sleep(0.03)

    def travel(self, route_name: str, from_reset: bool = True, rest: float = 0.0) -> bool:
        """Play a route. Returns False (and logs why) if it is missing, or if
        the red cannon can't be reached.

        With ``character.move_method: cannon`` the ``<route>_cannon`` version
        is played when there is one, and for ``constants.ALWAYS_BY_CANNON`` always,
        for ``constants.ALWAYS_ON_FOOT`` never.
        ``rest``: seconds to wait after the reset, for the bees to come back out.
        """
        route = self.routes.get(route_name)
        cannon = (self.routes.get(f"{route_name}_cannon")
                  if route_name in constants.ALWAYS_BY_CANNON
                  or self.cfg.character.move_method == "cannon"
                  and route_name not in constants.ALWAYS_ON_FOOT else None)
        if route is None and cannon is None:
            log.warning("There's no path named '%s'.", route_name)
            self.stats.add("missing routes")
            return False
        if from_reset:
            self.start_from_hive()
            self.control.sleep(rest)
            use_due_items(self, "travelling")
        self.status(f"Travelling: {route_name}{' (cannon)' if cannon else ''}")
        try:
            self._play(cannon or route)
        except RouteBlocked:
            raise
        except RouteError as exc:
            log.warning("%s; leaving %s for now. If this keeps happening, set the way "
                        "of travelling to walk.", exc, route_name)
            self.stats.add("cannon misses")
            self.missed("cannon")
            return False
        return True

    def _play(self, route) -> None:
        # Pretend time has no use for a thread of its own (see ``_walking``).
        following = self._trail.following() if self.control.real_time else nullcontext()
        self.mover.forget_way()
        began, waited = self.control.now(), self.control.waited
        self._launch = None
        try:
            with self._walking(), following:
                self._play_walking(route)
        finally:
            m = self.mover
            self._way = (f"{self.control.now() - began:.1f} s from hive {self.cfg.reconnect.hive_slot} at walk "
                         f"speed {m.walkspeed:g}, haste x{min(m.slowest, m.fastest or 1.0):.2f} to "
                         f"x{m.fastest or 1.0:.2f}, looks at most {m.longest_gap:.2f} s apart, "
                         f"stood waiting {self.control.waited - waited:.1f} s")
            if self._launch is not None:
                log.info("The cannon on %s: %s.", route.name, self._launch)

    def note_the_way(self, name: str) -> None:
        """After a miss: how the last route went, in the log and as pictures."""
        log.info("The way there: %s.", self._way)
        self._save_debug_frame(sheet_of(self._trail.looks), f"{name}_way")

    def _watch_launch(self) -> None:
        if self.control.real_time:
            self._launch = Launch(lambda: vision.cannon_prompt_visible(self.grab_prompt()),
                                  self.grab_middle, self.control.now).start()

    def _play_walking(self, route) -> None:
        """Natro's own routes are played exactly as Natro plays them (andrew,
        Dec 23): the keys and times of the path, the speed read at face value
        all the way, and nothing of ours in between. A player's own route also
        gets our look-out for walls."""
        watch = None
        if self.watch_blocks and not route.builtin:
            def watch():
                return BlockWatch(self.look, self.control.now)
        with self.as_written():
            route.play(self.mover, self.cfg.character.walkspeed,
                       hive_slot=self.cfg.reconnect.hive_slot,
                       hive_bees=self.cfg.character.hive_bees,
                       hooks={"cannon": self.go_to_cannon, "prompt": self.walk_to_prompt,
                              "watch": watch, "fired": self._watch_launch})

    @contextmanager
    def as_written(self):
        """Walk just as far as a path says, with our speed read at face value."""
        reader = self.mover.speed
        exact = isinstance(reader, SpeedReader)
        if exact:
            reader.at_face_value = True
        try:
            yield
        finally:
            if exact:
                reader.at_face_value = False
            self.at_hive = False
            self.mover.reset_origin()

    def walk_steps(self, steps, seconds: float | None = None) -> None:
        """Walk on from where we stand, for at most ``seconds``.

        Each step is (keys, tiles), such as ("wd", 4), or ("jump", seconds of
        space held), ("turn", 45-degree turns) or ("wait", seconds).
        """
        tile = 4.0 / self.cfg.character.walkspeed
        end = None if seconds is None else self.control.now() + seconds
        with self._walking():
            for keys, amount in steps:
                left = float("inf") if end is None else end - self.control.now()
                if left <= 0:
                    break
                if keys == "jump":
                    self.mover.hold(["space"], amount)
                elif keys == "turn":
                    self.inp.tap("." if amount > 0 else ",", abs(amount))
                elif keys == "wait":
                    self.control.sleep(min(amount, left))
                else:
                    self.mover.hold(list(keys), min(amount * tile, left))
        self.mover.reset_origin()

    def go_to_cannon(self, tries: int = CANNON_TRIES) -> None:
        """From the ramp spot, get onto the red cannon (Natro's nm_gotoCannon).

        Jump right onto the ramp, walk up, then keep walking right until the
        'Fire Cannon' prompt shows. If it shows and then goes away we ran
        past it, so step back left. After a miss, reset and try again.
        """
        speed = self.cfg.character.walkspeed

        def tiles(n: float) -> float:
            return n * 4.0 / speed

        for attempt in range(1, tries + 1):
            self.inp.keys_down(["space", "d"])
            self.control.sleep(0.1)
            self.inp.keys_up(["space"])
            self.mover.hold(["d"], tiles(2))
            self.mover.hold(["w", "d"], tiles(1.5))
            self.inp.keys_down(["d"])
            seen = self._wait_for(vision.cannon_prompt_visible, 10.0, every=self._look_gap,
                                  grab=self.grab_prompt)
            self.inp.keys_up(["d"])
            if seen:
                for _ in range(9):
                    self.control.sleep(0.5)
                    if vision.cannon_prompt_visible(self.grab_prompt()):
                        log.info("At the cannon (try %d).", attempt)
                        return
                    self.mover.hold(["a"], tiles(1.5))
            log.info("Didn't reach the cannon (try %d of %d).", attempt, tries)
            self._save_debug_frame(self.grab(), "missed_cannon")
            if attempt == SLOT_DOUBT and self._promptless is not None:
                # Live (Dec 27) our hive was 2 after a change of server, and the walk
                # here still began as from 4.
                log.info("Making sure which hive is ours.")
                self.ensure_hive()
            elif attempt < tries:
                self.reset_character()
            if attempt < tries:
                walk_to_ramp(self.mover, speed, self.cfg.reconnect.hive_slot)
        raise RouteError(f"Couldn't reach the cannon after {tries} tries")

    def prompt_says(self, text: str) -> bool:
        """True when the blue "E" prompt shows at the top centre with ``text``.

        The box is a quick pixel check; the words are read only once it
        shows (OCR is slow), and trusted if OCR isn't available.
        """
        frame = self.grab()
        if not vision.prompt_box_visible(frame):
            return False
        read = self.read_text(vision.prompt_words(frame))
        return not read or text.lower() in read.lower()

    def walk_to_prompt(self, text: str, keys: list, back: list, tiles: float,
                       press: str = "e") -> bool:
        """Step along ``keys`` (then back along ``back``) until the prompt shows.

        Half a tile at a time, up to ``tiles`` forward and twice that back.
        Presses ``press`` once the prompt is seen; if it never is, presses
        anyway where we stand (the route goes on as it always did).
        """
        step = 0.5 * 4.0 / self.cfg.character.walkspeed
        found = self.prompt_says(text)
        for sweep, span in ((keys, tiles), (back, 2 * tiles)):
            walked = 0.0
            while not found and sweep and walked < span:
                self.mover.hold(sweep, step)
                walked += 0.5
                found = self.prompt_says(text)
            if found:
                break
        if found:
            log.info("At the %s.", text)
        else:
            log.warning("No \"%s\" prompt; pressing %s anyway.", text, press)
        self.inp.press(press)
        return found

    @property
    def _look_gap(self) -> float:
        """s to wait between looks for a prompt with a key held: none, as Natro.
        Only a pretend clock needs a little, or it would stand still."""
        return 0.0 if self.control.real_time else 0.01

    def _wait_for(self, check, seconds: float, every: float = 0.1, grab=None) -> bool:
        grab = grab or self.grab
        start = last = self.control.now()
        looks, longest, copying, reading = 0, 0.0, 0.0, 0.0
        while last < start + seconds:
            frame = grab()
            copied = self.control.now()
            if check(frame):
                return True
            read = self.control.now()
            self.control.sleep(every)
            now = self.control.now()
            looks, longest = looks + 1, max(longest, now - last)
            copying, reading, last = max(copying, copied - last), max(reading, read - copied), now
        # A long pause while a key is held means we may have run past it.
        log.debug("Not seen in %d looks over %.1f s, at most %.2f s apart "
                  "(copying the screen up to %.2f s, reading it up to %.2f s).",
                  looks, last - start, longest, copying, reading)
        return False

    def go_to_field(self, field_name: str, sprinklers: bool = False, rest: float = 0.0) -> bool:
        """Travel to a field and, with ``sprinklers``, place them there.

        Like Natro, trust the route: whether we really are in the field shows
        by the honey coming in (``GatherTrip.check``), and if it doesn't the
        trip ends with a reset. Only a test round looks where we landed
        (``check_arrival``), to score it. False if we aren't there: no route,
        no cannon, or a test landing that missed.
        """
        route = f"hive_to_{field_name}"
        try:
            travelled = self.travel(route, rest=rest)
        except RouteBlocked as exc:     # a player's own route; Natro's never stop for a wall
            log.warning("%s.", exc)
            self.stats.add("blocked routes")
            try:
                travelled = self.travel(route, rest=rest)
            except RouteBlocked as again:
                log.warning("%s.", again)
                travelled = False
        if not travelled:
            return False
        self.standard_camera()          # gathering looks from all the way out
        if self.check_arrival:
            missed = self._why_missed(field_name, sprinklers)
            if missed:
                log.warning("Didn't reach %s (%s); resetting.", field_name, missed)
                self._save_debug_frame(self.grab(), f"missed_{field_name}")
                self._save_debug_frame(sheet_of(self._trail.looks), f"missed_{field_name}_way")
                self.stats.add("missed fields")
                self.reset_character()
                return False
        elif sprinklers:
            self.place_sprinklers()
            if self.sprinkler_refused():
                # Live (Dec 22, cactus) it went down while we were still gliding.
                self.control.sleep(SPRINKLER_RETRY_SECONDS)
                self.place_sprinklers()
        self.current_field = field_name
        return True

    def _why_missed(self, field_name: str, sprinklers: bool) -> str | None:
        """Why we don't seem to be in the field a route went to, or None if we
        are. With ``sprinklers`` they are placed too, and the game refusing
        them ("You must be standing in a field to build a Sprinkler") counts:
        live (rose, Dec 21) a walk that ended by the hive dispensers passed the
        counter check, with bees still unloading.
        """
        colour = self.field_colour(field_name)
        if colour is None and field_name in FLOWERS_REQUIRED and not self._on_flowers(field_name):
            return f"no {field_name} flowers in sight"
        if colour is False:
            return f"the flowers here aren't {field_name}'s"
        if not (colour or self.in_a_field() or self._in_a_field_after_landing()):
            return "pollen counter not moving"
        if not sprinklers:
            return None
        self.place_sprinklers()
        if not self.sprinkler_refused():
            return None
        # Live (Dec 22, cactus) a good cannon landing was refused: the sprinkler
        # went down while we were still gliding. If a moment later we stand on
        # flowers and collecting still fills the bag, we're there.
        self.control.sleep(SPRINKLER_RETRY_SECONDS)
        if not (self._on_flowers(field_name) and self.in_a_field()):
            return "sprinkler refused, so not in a field"
        log.info("Sprinkler refused mid-landing; we're in %s, placing it again.", field_name)
        self.place_sprinklers()
        return None

    def field_colour(self, field_name: str) -> bool | None:
        """Whether the flowers under us are the field's colour (see
        ``vision.field_colour_check``), from the middle of three looks."""
        colour = constants.FIELDS.get(field_name, {}).get("color")
        unlike = self.NOT_LIKE.get(field_name)
        if colour not in ("blue", "red") and unlike is None:
            return None

        def check(sig):
            if colour in ("blue", "red"):
                return vision.field_colour_check(sig, colour)
            return False if vision.field_colour_check(sig, unlike) is True else None

        votes = []
        for i in range(3):
            if i:
                self.control.sleep(0.3)
            votes.append(check(vision.flower_signature(self.grab())))
        if votes.count(True) >= 2:
            return True
        if votes.count(False) >= 2:
            return False
        return None

    # Mixed fields whose route can end in a field of one colour next door:
    # their flowers are never plainly that colour. Live (Dec 22, round 9)
    # the walk to cactus ended in mushroom (red and white, no blue; cactus
    # shows 4-8% blue) and the pollen check let it through.
    NOT_LIKE = {"cactus": "red"}

    # Fields you can fall (or be knocked) into from a field's edge, nearest
    # first. Live (Dec 21) the gatherer walked off clover's raised edge and
    # landed in blue flower below several times.
    FALLS_INTO = {"clover": ("blue flower",)}

    def field_we_are_in(self, field_name: str) -> str | None:
        """Which field we're standing in, when we may have left ``field_name``.

        ``field_name`` unless the flowers say otherwise; a field we can fall
        into from it when its flowers plainly match; None when we've plainly
        left and can't tell where to (a reset is then the only way home).
        """
        for other in self.FALLS_INTO.get(field_name, ()):
            if self.field_colour(other) is True:
                return other
        if self.field_colour(field_name) is False:
            return None
        return field_name

    def close_reward_popup(self, frame=None) -> bool:
        """Close an amulet reward popup with "Keep Old"; True if one was up.

        Live (round all9) a Stick Bug amulet popup appeared mid-trip and sat
        over the middle of the screen for the rest of the round: the hive
        search walked past our pad under it. Keep Old leaves the gear as it
        is (``character.amulet_popup: leave`` to never click).
        """
        if self.cfg.character.amulet_popup != "keep_old":
            return False
        frame = self.grab() if frame is None else frame
        at = vision.amulet_keep_old(frame)
        if at is None:
            return False
        k, middle = layout.scale(frame), frame.shape[1] // 2
        x, y = at
        card = frame[max(0, y - int(183 * k)):y - int(30 * k),
                     max(0, middle - int(179 * k)):middle + int(358 * k)]
        try:
            stats = " ".join(self.read_text(card).split())
        except Exception:   # noqa: BLE001 - the stats are only for the log
            stats = "(unreadable)"
        log.info("An amulet popup is up; keeping the old one. Old / new: %s", stats)
        self.stats.add("amulet popups closed")
        self.click_in_window(x, y)
        self.control.sleep(0.5)
        return True

    def _on_flowers(self, field_name: str) -> bool:
        """Whether we stand on the field's flowers, not by the hives or a
        cannon. Red and blue fields by their colour; the others show some of
        each with white (cactus landing 8/5/15%, pineapple 1.3/1.6/19; the
        hive pads 0/0.1/9, the red cannon 4/0.4/42, blue HQ 0.5/86/3)."""
        self.close_reward_popup()
        colour = self.field_colour(field_name)
        if colour is not None:
            return colour
        votes = 0
        for i in range(3):
            if i:
                self.control.sleep(0.3)
            frame = self.grab()
            red, blue, white = vision.flower_signature(frame)[:3]
            there = min(red, blue) >= FLOWERS_MIN_PERCENT and white >= 5.0
            if not there:           # by night, or only a strip of the field in view
                among = vision.flowers_among_leaves(frame)
                there = all(got >= least for got, least in zip(among, AMONG_LEAVES_PERCENT))
            votes += there
        return votes >= 2

    def sprinkler_refused(self) -> bool:
        """True if the feed (bottom right) says a sprinkler needs a field.

        We stand still meanwhile, on every trip, so a slow read is given up.
        """
        if constants.SPRINKLER_COUNTS.get(self.cfg.gather.sprinkler, 0) == 0:
            return False
        text = self.read_text(news_corner(self.grab()),
                              timeout=SPRINKLER_READ_SECONDS).lower()
        return "standing in a field" in text or "build a sprinkler" in text

    def in_a_field(self) -> bool:
        """True if collecting now moves the pollen counter (or we can't tell)."""
        before = vision.pollen_counter(self.grab())
        if (before == 1).sum() < FIELD_CHECK_MIN_TEXT:
            return True                     # counter not readable: trust the route
        self.inp.mouse_down()
        try:
            self.control.sleep(FIELD_CHECK_SECONDS)
        finally:
            self.inp.mouse_up()
        self.control.sleep(0.3)
        return vision.counter_changed(before, vision.pollen_counter(self.grab()))

    def _in_a_field_after_landing(self) -> bool:
        """Look once more a moment later.

        Live (mountain top, Dec 21) the cannon glide was still coming down
        when the first check ran, so a good landing counted as a miss and we
        reset off the field.
        """
        self.control.sleep(2.0)
        return self.in_a_field()

    def return_to_hive(self, method: str = "walk") -> None:
        """Go back to the hive to make honey.

        Walking keeps the pollen; a reset loses it (checked live, December
        2026: the bag empties on respawn), so a reset is only the fallback.
        """
        self.close_reward_popup()
        use_due_items(self, "going home")
        if method == "walk" and self.current_field:
            field = self.current_field
            self._hive_looks = []
            self.mover.walk_to(0, 0)   # back to where the route into the field ended
            if self._travel_home(field) and self.find_own_hive():
                self._hive_looks = []
                self.at_hive = True
                self.current_field = None
                self.reached("hive")
                return
            log.warning("Couldn't walk back to the hive from %s; resetting "
                        "(the pollen in the bag is lost).", field)
            self._save_debug_frame(self.grab(), f"missed_hive_from_{field}")
            self._save_debug_frame(sheet_of(self._hive_looks[:600]),
                                   f"missed_hive_from_{field}_looks")
            self._save_debug_frame(sheet_of(self._trail.looks), f"missed_hive_from_{field}_way")
            self._hive_looks = []
            self.stats.add("lost walks home")
            self.missed("hive")
        elif self.current_field:
            log.info("Going home from %s by reset (the pollen in the bag is lost).",
                     self.current_field)
        self.current_field = None
        self.reset_character()

    def _travel_home(self, field: str) -> bool:
        """Play ``<field>_to_hive`` to its end, as Natro does."""
        # Live (Dec 22, mushroom) the gatherer left the camera pushed right in
        # behind us, the walk home reached the hive row that way and the
        # search along the pads never found ours: zoom out first, as after a
        # reset.
        self.standard_camera()
        return self.travel(f"{field}_to_hive", from_reset=False)

    def find_own_hive(self) -> bool:
        """Natro's nm_findHiveSlot: from the end of the walk home hold a along
        the hives until our own prompt shows (at most 15 s), then make sure we
        didn't slide past it, stepping back 1.5 tiles at a time. False when it
        isn't there: Natro resets then, which ends on our own pad.

        Only our own prompt stops us. Live (lap 7, Dec 24) two walks home
        stopped for "Send Trade Request to" by the player at hive 1, and
        never came back to our hive next to it.
        """
        # What each look saw, half size: a miss saves them (``return_to_hive``).
        # Live (laps 13 and 14, Dec 24) six walks home went by our hive with
        # looks 0.05 s apart, and one picture at the end couldn't tell why.
        self._hive_looks = looks = []
        others: list[float] = []        # when a prompt showed
        start = self.control.now()

        def grab() -> np.ndarray:
            frame = self.grab_prompt()
            at = self.control.now() - start
            prompt = vision.prompt_box_visible(frame)
            # Looks come up to 60 a second: kept all, the last 600 were from after
            # our hive when we'd gone by it (live, lap 22, Dec 24).
            if prompt or not looks or at - looks[-1][0] >= HIVE_LOOK_GAP:
                looks.append((at, vision.prompt_region(frame)[::2, ::2].copy()))
            if prompt:
                others.append(at)
            return frame

        def ours() -> bool:
            return vision.own_hive_prompt_visible(grab())

        # Live (Dec 31, 9:05 PM) the walk home ended on our own pad, at its left edge. The
        # prompt takes 0.3 s to come up; we were on our way left by then, past it for good.
        if not self._wait_for(vision.own_hive_prompt_visible, HIVE_PROMPT_SECONDS,
                              every=self._look_gap, grab=grab):
            self.inp.keys_down(["a"])
            try:
                with priority.above_normal():
                    seen = self._wait_for(vision.own_hive_prompt_visible, 15.0,
                                          every=self._look_gap, grab=grab)
            finally:
                self.inp.keys_up(["a"])
            if not seen:
                log.info("Prompts on the way, none of them ours: %s.",
                         ", ".join(f"{at:.1f} s" for at in others) or "no prompt at all")
                return False
            log.debug("Our prompt showed after %.2f s along the hives, walking x%.2f.",
                      self.control.now() - start, self.mover.pace)
        for _ in range(9):
            self.control.sleep(0.5)
            if ours():
                return True
            self.mover.hold(["d"], 1.5 * 4.0 / self.cfg.character.walkspeed)
        return False

    # --------------------------------------------------------- gathering
    def place_sprinklers(self) -> None:
        """Place every sprinkler you own around the field center."""
        g = self.cfg.gather
        count = constants.SPRINKLER_COUNTS.get(g.sprinkler, 0)
        if count == 0:
            return
        key = str(g.sprinkler_slot)
        if count == 1:
            self.inp.press(key)
            self.control.sleep(0.4)
            return
        # Several sprinklers: a small square around the center, jumping to
        # place each one so they do not stack on the same spot.
        for x, z in self.sprinkler_spots():
            self.mover.walk_to(x, z)
            self.put_sprinkler()
            self.control.sleep(0.4)
        self.mover.walk_to(0, 0)

    def sprinkler_spots(self) -> list[tuple[float, float]]:
        """Where each of yours goes, in studs from the middle of them."""
        return constants.sprinkler_spots(self.cfg.gather.sprinkler, self.cfg.gather.sprinkler_spacing)

    def put_sprinkler(self) -> None:
        """One, right here. In a jump if there are several: they can stand closer then."""
        g = self.cfg.gather
        if constants.SPRINKLER_COUNTS.get(g.sprinkler, 0) > 1:
            self.mover.jump()
            self.control.sleep(0.15)
        self.inp.press(str(g.sprinkler_slot))

    # -------------------------------------------------------- converting
    def convert(self, balloon: bool = True, longest: float | None = None) -> None:
        """Make honey at the hive until the backpack is empty, and the balloon over
        the hive too unless told to leave that for later: it keeps what's in it.
        ``longest``: at most this many seconds for the balloon, if less than set."""
        c = self.cfg.convert
        if not self.at_hive:
            self.reset_character()
        self.status("Converting honey")
        self.inp.press("e")
        start = self.control.now()
        last = self.backpack()
        last_change = start
        retried = False
        if last is None:
            log.warning("Can't read the backpack meter; converting for a fixed 30 s. "
                        "Is something covering the top of the game?")
        # The meter's colour steps only every few percent, and a big bag
        # converts slowly: live, a full 45M bag sat in the "100%" colour for
        # over 12 s while honey was being made, so we gave up early. The
        # pollen counter's digits change every second, so they count as
        # progress too.
        counter = vision.pollen_counter(self.grab())
        while self.control.now() - start < c.convert_timeout:
            use_due_items(self, "making honey")
            self.control.sleep(1.0)
            frame = self.grab()
            self.field_boost.at_hive(frame)
            pct = vision.backpack_percent(frame, self.cfg.capture.backpack_offset)
            if pct is not None:
                self.stats.backpack = pct
            now_counter = vision.pollen_counter(frame)
            moving = vision.counter_changed(counter, now_counter)
            counter = now_counter
            if pct is None:
                if self.control.now() - start >= 30:
                    break
                continue
            if pct <= 0:
                break
            if pct != last or moving:
                last, last_change = pct, self.control.now()
            elif self.control.now() - last_change > 12:
                if retried:
                    # Not going down even after a second E: either we are not
                    # at the hive or the reading is wrong. Don't stand here.
                    log.warning("Backpack stuck at %s%% while converting; moving on", pct)
                    break
                self.inp.press("e")
                retried = True
                last_change = self.control.now()
        if balloon and c.convert_balloon and c.balloon_wait > 0:
            self.status("Waiting for balloon")
            self._convert_balloon(min(c.balloon_wait, longest or c.balloon_wait))
        self.last_convert = self.control.now()
        if balloon:
            self.last_balloon = self.last_convert
        self.stats.add("conversions")
        self.count_honey()

    HONEY_DONE = 5.0   # no honey for this long: the bag and balloon are done. After E the
    # first honey took 3.6 s to come in (live, Dec 22), so not much shorter.
    HONEY_STOPPED = 12.0        # with an E still there: press it again after this long ...
    HONEY_LOST = 30.0           # ... and give up after this (Natro's "Inactive Honey")
    UNREAD = 20.0               # longest wait with nothing to tell how it goes

    def _convert_balloon(self, longest: float) -> None:
        """Wait until the balloon over the hive is done too, ``longest`` seconds at most.

        As Natro: that's when the game says "Balloon Blessing", or when it no longer
        offers an E. Without either, once no more honey comes in: live the honey of
        a hive without a balloon stopped 4 to 10 s into the wait.
        """
        start = self.control.now()
        last, since, pressed, read = None, start, False, False
        empty = 0       # looks in a row that say there's nothing left
        why = "time is up"
        while (now := self.control.now()) - start < longest:
            use_due_items(self, "making honey")
            self.control.sleep(min(1.0, max(0.05, longest - (now - start))))
            frame, now = self.grab(), self.control.now()
            if self.field_boost.at_hive(frame):     # as Natro. The balloon keeps what's in it.
                why = "time for the next field boost"
                break
            if messages.shown(frame, ("hiveballoon",), messages.BLUE):
                why = "Balloon Blessing"
                break
            have = honey.honey_total(frame)
            if have is not None:
                self._honey_seen.append(have)
            coming = vision.honey_coming_in(frame, self.cfg.character.hive_bees < 25)
            read = read or coming or have is not None
            if coming or have is not None and have != last:
                since = now
            last = last if have is None else have
            idle = now - since
            offered = prompt_shows(frame)
            empty = empty + 1 if vision.empty_bag_prompt_visible(frame) else 0
            if empty >= 2 and idle >= 2:
                why = "nothing left to convert"
                break
            if offered and (idle < self.HONEY_LOST or not read):
                if read and idle >= self.HONEY_STOPPED and not pressed:
                    self.inp.press("e")
                    pressed = True
            elif idle >= (self.HONEY_DONE if read else self.UNREAD):
                why = "no more honey"
                break
        log.info("Balloon: %s after %.0f s", why, self.control.now() - start)

    HONEY_LOOKS = 6    # looks at the honey counter before giving up
    MOST_HONEY = 0.1   # more than this share of all our honey at once is a misreading

    def count_honey(self) -> None:
        """Log the honey the game says we have, and what we earned since the
        last visit to the hive.

        How fast the bag fills doesn't tell how much honey we make: its size
        changes with the buffs of the moment (50 to 71 million within one trip,
        103 million in another, live, Dec 23), and honey tokens go past it.
        """
        have = last = None
        for _ in range(self.HONEY_LOOKS):
            frame = self.grab()
            seen = honey.honey_total(frame)
            # A digit can be hidden for a moment: two looks must agree (the
            # last of the honey may still be coming in).
            if None not in (seen, last) and 0 <= seen - last <= last * 0.001:
                have = seen
                break
            last = seen
            self.control.sleep(0.3)
        now = self.control.now()
        seen_before, self._honey_seen = self._honey_seen, []
        if have is None:
            log.debug("Couldn't read the honey counter: %r", honey.honey_text(frame))
            return
        if self._honey is not None:
            before, then = self._honey
            earned = have - before
            # A big balloon adds far more than that in one visit (live, Dec 25: 72 to
            # 120 billion in 280 s), but then we saw it climb there bit by bit.
            climbed = before
            for seen in seen_before:
                if climbed <= seen <= climbed * (1 + self.MOST_HONEY):
                    climbed = seen
            if not (earned >= 0 and have <= climbed * (1 + self.MOST_HONEY)):
                # One of the two is misread, or honey was spent: start afresh.
                log.debug("Honey went from %s to %s; not counted", f"{before:,}", f"{have:,}")
            else:
                minutes = max(now - then, 1.0) / 60
                log.info("Honey: %s, %s more than %.1f minutes ago (%.1f million a minute)",
                         f"{have:,}", f"{earned:,}", minutes, earned / 1e6 / minutes)
        else:
            log.info("Honey: %s", f"{have:,}")
        self._honey = (have, now)

    # -------------------------------------------------------- reconnect
    def launch_url(self, url: str) -> None:
        log.info("Launching %s", url)
        if sys.platform == "win32":
            # Handing the link to Windows asks "Select an app to open this link"
            # when two programs are registered for it, and waits there (andrew's
            # PC, Dec 24). So start the registered Roblox with it ourselves.
            command = roblox_command(url)
            if command:
                try:
                    with plain_dlls():
                        subprocess.Popen(command)
                    return
                except OSError as exc:
                    log.warning("Couldn't start %s: %s", command[0], exc)
            os.startfile(url)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", url], check=False)
        else:
            subprocess.run(["xdg-open", url], check=False)

    def close_roblox(self) -> None:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/IM", "RobloxPlayerBeta.exe", "/F"],
                           check=False, capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        elif sys.platform == "darwin":
            subprocess.run(["pkill", "-x", "RobloxPlayer"], check=False)

    def join_url(self, instance_id: str | None = None) -> str:
        r = self.cfg.reconnect
        code = private_link_code(r.private_server_link)
        if code and r.fallback_public and self._private_misses > self.PRIVATE_TRIES:
            log.warning("The private server didn't let us in %d or more times in a row: joining a "
                        "public one.", self.PRIVATE_TRIES)
            code = None
        self._instance, self._public = instance_id, not (instance_id or code)
        if instance_id:
            return (f"roblox://experiences/start?placeId={constants.PLACE_ID}"
                    f"&gameInstanceId={instance_id}")
        if code and shared_link(r.private_server_link):
            return f"roblox://navigation/share_links?code={code}&type=Server"
        if code:
            return f"roblox://placeID={constants.PLACE_ID}&linkCode={code}"
        return f"roblox://placeID={constants.PLACE_ID}"

    def private_code(self) -> str | None:
        return private_link_code(self.cfg.reconnect.private_server_link)

    def server(self) -> dict | None:
        """The server we're on, as a card says it (team.py): a public one by its id; the
        private one, which nobody gets into by that, by what stands for its link."""
        if self._instance:
            return {"id": self._instance}
        code = self.private_code()
        if code and not self._public:
            return {"link": same_link(code)}
        found = self._roblox_log.server()
        return {"id": found} if found else None

    def boost(self) -> tuple[str | None, float]:
        """The field that's boosted, if we know of one, and for how many seconds."""
        left = self.boost_until - self.control.now()
        return (self.boosted_field, left) if self.boosted_field and left > 0 \
            else self.field_boost.left()

    def rejoin(self, instance_id: str | None = None, load_seconds: float = 35) -> bool:
        """Close Roblox, join again, wait for the game, and claim a hive.

        Claimed as at the start: live (Dec 24) the setting's hive was another
        player's by then, and pressing E there left us without one.
        """
        self.status("Reconnecting")
        self.notify("Reconnecting", "Rejoining Bee Swarm Simulator.", "warn")
        self._private_misses += 1       # counts this one, until we're in
        if not self._open_roblox(instance_id, 90):
            return False
        self.control.sleep(load_seconds)
        if self.disconnected():
            return False
        self._private_misses = 0        # so the next time tries the private one again
        self.ensure_hive()
        self.stats.add("reconnects")
        return True

    PRIVATE_TRIES = 5   # failed joins of the private server before a public one (Revolution)

    def _open_roblox(self, instance_id: str | None, seconds: float) -> bool:
        """Close Roblox and join again; True once its window is there."""
        self.inp.release_all()
        self.close_roblox()
        self.control.sleep(3)
        self.launch_url(self.join_url(instance_id))
        deadline = self.control.now() + seconds
        while self.control.now() < deadline:
            self.control.sleep(2)
            if self.screen.locate():
                self.screen.activate()
                return True
        log.warning("Roblox did not open")
        return False

    def join_server(self, instance_id: str, seconds: float) -> bool:
        """Join this public server. True once the game has loaded, which leaves us
        on the spawn pad without a hive; False if it hasn't after ``seconds``.

        From a game that's running, only open the link, as Natro does on some of
        its tries: that saves closing and starting Roblox. If the game doesn't
        take the link, this and later ones are joined the slow way."""
        self.status("Joining another server")
        start = self.control.now()
        self._reset_moves = None        # we don't stand at our hive any more
        self.at_hive, self.current_field = False, None
        self._honey = None
        self.inp.release_all()
        how = "switched"
        if not (self._switches and self._in_game() and self._switch(instance_id)):
            how, start = "opened", self.control.now()
            if not self._open_roblox(instance_id, min(seconds, WINDOW_SECONDS)):
                return False
            log.debug("Roblox is open after %.1f s.", self.control.now() - start)
        while self.control.now() - start < seconds:
            self.control.sleep(HOP_LOOK)
            if not self.screen.locate():
                continue
            frame = self.grab()
            if not frame.size:
                continue
            if vision.is_disconnected(frame):
                log.info("That server didn't let us in.")
                return False
            if self._in_game(frame):
                self.screen.activate()
                log.info("In the game after %.1f s (%s).", self.control.now() - start, how)
                return True
        log.warning("The game hadn't loaded after %.0f s (%s).", seconds, how)
        self._save_debug_frame(self.grab(), "not_loaded")
        return False

    def _in_game(self, frame: np.ndarray | None = None) -> bool:
        """The pollen counter is there once we're in the game."""
        frame = self.grab() if frame is None else frame
        if not frame.size:          # the window is minimized (live, Dec 25)
            return False
        return not vision.game_loading(frame) and vision.backpack_percent(
            frame, self.cfg.capture.backpack_offset) is not None

    def _switch(self, instance_id: str) -> bool:
        """Open the link in the running Roblox. True once the old server is gone."""
        self.launch_url(self.join_url(instance_id))
        end, gone = self.control.now() + SWITCH_SECONDS, 0
        while self.control.now() < end:
            self.control.sleep(HOP_LOOK)
            if not self.screen.locate():
                return True
            frame = self.grab()
            if vision.game_loading(frame):
                return True
            # Something may cover the counter for a moment.
            gone = 0 if self._in_game(frame) else gone + 1
            if gone >= 3:
                return True
        log.info("Roblox stayed on the old server; closing it before each hop from now on.")
        self._switches = False
        return False

    def owns_hive_here(self, looks: int = 4) -> bool:
        """After a reset: see if we stand on our own hive.

        Your own hive shows a blue prompt ("Make Honey", or "To Make Honey,
        Collect Pollen..." with an empty bag). Without a hive you respawn on
        the spawn pad, where no prompt shows. Like Natro's atHive, look
        without taking a step: live (Dec 24) the step onto the pad we took
        first walked off it, so the prompt went away and the start-up kept
        the wrong hive slot.
        """
        frame = None
        for look in range(looks):
            if look:
                self.control.sleep(0.6)
            frame = self.grab()
            if vision.our_pad_visible(frame):
                return True
        self._save_debug_frame(frame, "hive_check")
        return False

    def _save_debug_frame(self, frame, name: str) -> None:
        """Keep the frame behind a surprising decision, for diagnosis."""
        if frame is None or not isinstance(frame, np.ndarray):
            return
        try:
            from PIL import Image
            self.debug_dir.mkdir(parents=True, exist_ok=True)
            path = self.debug_dir / f"{name}.png"
            Image.fromarray(frame).save(path, compress_level=1)     # took 8 to 26 s (live)
            log.info("Saved %s for diagnosis.", path)
        except Exception as exc:  # never let a debug save stop the macro
            log.debug("Couldn't save %s: %s", name, exc)

    def ensure_hive(self) -> bool:
        """Make sure the player has a hive; claim a free one if not.

        With one, walks to the ramp end of the hive row (hive 1) and along the
        pads until our own prompt says which slot it is. Without one, claims
        like Natro's nm_claimHiveSlot. The hive slot setting is updated for
        this run (save the preset to keep it). Returns False if no free hive
        was found, in which case the setting is kept. Later resets come back here
        when our own prompt stays away (see ``_hive_is_lost``).
        """
        self._resets = min(self._resets, FIRST_RESETS)      # it may not be there at all
        self._promptless = None
        try:
            self.reset_character()
            if self.owns_hive_here():
                log.info("Already have a hive; finding which one along the row.")
                return self._find_own_hive()
            self._claiming = True           # without a hive, no reset shows one
            return self._claim_free_hive()
        finally:
            self._claiming, self._promptless = False, 0

    def _find_own_hive(self) -> bool:
        """Walk along the hives to see which slot ours is.

        Which slot it is depends on the server: a new server put andrew's hive
        in slot 2 while the preset said 5, and every route from the hive
        started in the wrong place (live, Dec 23). So any hive works without a
        setting.
        """
        speed = self.cfg.character.walkspeed

        def tiles(n: float) -> float:
            return n * 4.0 / speed

        self.status("Finding our hive")
        doubtful: list[tuple[float, int]] = []      # how far from the slot, and the slot
        for _ in range(FIND_TRIES):
            self.start_from_hive()
            with self._walking():
                self.mover.hold(["w"], tiles(HIVE_WALL_TILES))
                walk_to_ramp(self.mover, speed, HIVE_COUNT)  # overshoot: stops at the ramp end
                # The prompts show a couple of tiles out from the wall.
                self.mover.hold(["s"], tiles(HIVE_PAD_TILES))
                walked = self._tiles_to_our_prompt()
            if walked is None:
                continue
            log.info("Our prompt showed %.1f tiles from the ramp end.", walked)
            at = (walked - HIVE_PROMPT_TILES) / HIVE_SPACING_TILES + 1
            slot = min(HIVE_COUNT, max(1, round(at)))
            seen_before = any(slot == other for _, other in doubtful)
            doubtful.append((abs(at - slot), slot))
            if abs(at - slot) <= HIVE_DOUBT:
                return self._our_hive_is(slot)
            if seen_before:
                self._doubt_walkspeed(walked)
                return self._our_hive_is(slot)
            log.info("That's between two hives; walking it again.")
        if doubtful:
            self._doubt_walkspeed(walked)
            return self._our_hive_is(min(doubtful)[1])
        log.warning("Didn't see our hive's pad along the row; keeping hive slot %d.",
                    self.cfg.reconnect.hive_slot)
        self.reset_character()
        return True

    def _doubt_walkspeed(self, walked: float | None) -> None:
        """Say that the walk speed in the settings may be wrong, and which would fit.

        Live (Dec 25) andrew changed to a blue hive without a gifted Hasty Bee and
        the setting stayed at 33.35 for 29. Every walk ended 13% short: 6 of 9 walks
        home missed, and hive 5's prompt came up at 45.7 to 47.3 tiles, not 40.6.
        """
        speed = self.cfg.character.walkspeed
        fits = []
        for change in [1 / b for b in HASTY_BOOSTS] + list(HASTY_BOOSTS):
            at = ((walked or 0.0) * change - HIVE_PROMPT_TILES) / HIVE_SPACING_TILES + 1
            if 1 <= round(at) <= HIVE_COUNT:
                fits.append((abs(at - round(at)), speed * change))
        off, better = min(fits, default=(1.0, speed))
        better = float(f"{better:.4g}")
        fine = off <= HIVE_DOUBT / 2
        # The window asks about it afterwards.
        self.walkspeed_doubt = f"{better:g} would fit if a gifted Hasty Bee came or went." if fine else ""
        log.warning("Our hive's prompt doesn't come up where any hive is. Check Walk speed "
                    "under Your hive (now %g): it changes with your bees, like a gifted "
                    "Hasty Bee's 15%%.%s", speed,
                    f" {better:g} would fit." if fine else "")

    def _our_hive_is(self, slot: int) -> bool:
        if slot != self.cfg.reconnect.hive_slot:
            log.info("Found our own hive at hive %d (the setting said %d); using %d.",
                     slot, self.cfg.reconnect.hive_slot, slot)
        else:
            log.info("Found our own hive at hive %d.", slot)
        self.cfg.reconnect.hive_slot = slot
        self.reset_character()
        return True

    def _tiles_to_our_prompt(self) -> float | None:
        """Hold a from the ramp end until our own prompt shows, as on the walk
        home; the tiles walked, or None if it didn't show along the whole row.

        In one go: steps of 0.75 tiles were counted wrong both ways. Live (laps
        15 and 16, Dec 24) they ran on while our speed was read, and hive 3 was
        taken for hive 2; timed by the clock (lap 17) they came out 20% long.
        """
        tile = 4.0 / self.cfg.character.walkspeed
        walked, last = 0.0, self.control.now()
        self.inp.keys_down(["a"])
        try:
            while walked <= HIVE_ROW_TILES:
                frame = self.grab_prompt()
                pace = 1.0 if self.mover.speed is None else float(self.mover.speed())
                now = self.control.now()
                walked, last = walked + (now - last) * pace / tile, now
                # Only our own: the player at hive 1 shows "Send Trade Request to",
                # and was taken for our hive once (live, lap 6, Dec 24).
                if vision.own_hive_prompt_visible(frame):
                    return walked
                self.control.sleep(self._look_gap)
        finally:
            self.inp.keys_up(["a"])
        return None

    def _claim_free_hive(self) -> bool:
        """Natro's nm_claimHiveSlot, from the spawn pad: straight to the hive of
        the hive slot setting. If that isn't free, reset, go to hive 1 and look
        at each hive up to the setting's; then back to the free one nearest the
        ramp, or on to the end of the row if there was none.

        Our own walk went into the hive wall first and looked along the row
        from there. Live (Dec 24, a new server with three free hives) that never
        came by a prompt, and the lap was played without a hive.
        """
        want = self.cfg.reconnect.hive_slot
        self.status("Looking for a free hive")

        def go(steps) -> None:
            with self._walking():
                Route("claim_hive", steps=[{"go": list(keys), "tiles": n} for keys, n in steps],
                      units="tiles").play(self.mover, self.cfg.character.walkspeed)
            self.control.sleep(0.5)

        def claim(slot: int) -> bool:
            """Take the hive we stand at."""
            self.inp.press("e")
            self.control.sleep(2.0)
            if vision.claim_prompt_visible(self.grab()):
                log.warning("Pressed E at hive %d but it is still free.", slot)
                return False
            log.info("Claimed hive %d. Set reconnect.hive_slot to %d in your "
                     "preset to keep it.", slot, slot)
            self.notify("Claimed a hive", f"Hive {slot} (counted from the cannon end).")
            self.cfg.reconnect.hive_slot = slot
            self.reset_character()
            return True

        go(SPAWN_TO_HIVE[want - 1])
        frame = self.grab()
        if vision.own_hive_prompt_visible(frame):       # we had one, seen only now
            return self._find_own_hive()
        if vision.claim_prompt_visible(frame) and claim(want):
            return True
        for _ in range(CLAIM_TRIES):
            self.reset_character()
            if vision.own_hive_prompt_visible(self.grab()):     # back on our own pad
                return self._find_own_hive()
            go(SPAWN_TO_HIVE[0])
            free = []
            for slot in range(1, HIVE_COUNT + 1):
                if slot > 1:
                    go([("a", HIVE_SPACING_TILES)])
                frame = self.grab()
                if vision.own_hive_prompt_visible(frame):
                    return self._find_own_hive()
                if vision.claim_prompt_visible(frame):
                    free.append(slot)
                if slot >= want and free:
                    # The setting's hive if it's free after all, else the first.
                    take = slot if slot == want and slot in free else free[0]
                    if take != slot:
                        go([("d", (slot - take) * HIVE_SPACING_TILES)])
                    if vision.claim_prompt_visible(self.grab()) and claim(take):
                        return True
                    break
        self._save_debug_frame(self.grab(), "no_free_hive")
        log.warning("Found no free hive to claim, and none of ours; looking again later.")
        self.trouble("Found no free hive", "It can't make honey without one. Claim one yourself, or join "
                     "another server, and press Start again.")
        self.reset_character()
        return False


def sheet_of(looks: list[tuple[float, np.ndarray]], columns: int = 8) -> np.ndarray | None:
    """The pictures of a walk side by side, each with the seconds since it
    began; None if there are none."""
    from PIL import Image, ImageDraw
    if not looks:
        return None
    h, w = looks[0][1].shape[:2]
    sheet = Image.new("RGB", (columns * w, -(-len(looks) // columns) * h))
    draw = ImageDraw.Draw(sheet)
    for i, (at, look) in enumerate(looks):
        x, y = i % columns * w, i // columns * h
        sheet.paste(Image.fromarray(look), (x, y))
        draw.text((x + 3, y + h - 13), f"{at:.2f}", fill=(255, 255, 0))
    return np.asarray(sheet)


def roblox_command(url: str) -> list[str] | None:
    """What Windows' registry says to run for a ``roblox:`` link, with ``url`` in it."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"roblox\shell\open\command") as key:
            command = os.path.expandvars(winreg.QueryValueEx(key, "")[0])
    except OSError:
        return None
    parts = [quoted or bare for quoted, bare in re.findall(r'"([^"]*)"|(\S+)', command)]
    if not parts:
        return None
    if not any("%1" in part for part in parts):
        parts.append("%1")
    return [part.replace("%1", url) for part in parts]


class RobloxLog:
    """Which server Roblox says it joined last, in the log it writes. Bloxstrap goes by the
    same line."""

    EVERY = 10.0                    # s between looks
    JOINED = re.compile(rb"! Joining game '([0-9a-f\-]{36})'")

    def __init__(self, folder: Path | None = None):
        self.folder = folder or (
            Path(os.environ.get("LOCALAPPDATA", "")) / "Roblox" / "logs" if sys.platform == "win32"
            else Path.home() / "Library" / "Logs" / "Roblox")
        self._looked, self._found = float("-inf"), None
        self._file, self._read = None, 0

    def server(self) -> str | None:
        if time.monotonic() - self._looked >= self.EVERY:
            self._looked = time.monotonic()
            try:
                self._look()
            except (OSError, ValueError) as exc:    # none written yet, or it's just being changed
                log.debug("Couldn't read Roblox's log: %s", exc)
        return self._found

    def _look(self) -> None:
        newest = max(self.folder.glob("*.log"), key=lambda p: p.stat().st_mtime)
        if newest != self._file:
            self._file, self._read, self._found = newest, 0, None
        with newest.open("rb") as f:
            f.seek(max(0, self._read - 100))        # the line may have been half written
            text = f.read()
            self._read = f.tell()
        if joined := self.JOINED.findall(text):
            self._found = joined[-1].decode()


# For Roblox to open when hopping. Live (Dec 25) the game had loaded 13 to 23 s after
# the launch; twice no window came at all, and we waited 90 s for it.
WINDOW_SECONDS = 25.0
SWITCH_SECONDS = 6.0        # for a running game to leave the old server
HOP_LOOK = 0.25             # s between looks meanwhile
# How light the picture is: 0.47 to 0.58 in three by day, 0.22 and 0.28 in two by night.
DAYLIGHT = 0.42
FREE_SPOTS = 2              # a server has to have
GROWN = 3                   # players: a server that isn't just starting or emptying


def fetch_public_servers(place_id: int = constants.PLACE_ID, cursor: str = "",
                         timeout: float = 10, order: str = "Desc") -> tuple[list[dict], str]:
    """One page of public servers from the Roblox games API; with ``order``
    "Asc" the emptiest first."""
    url = (f"https://games.roblox.com/v1/games/{place_id}/servers/Public"
           f"?sortOrder={order}&excludeFullGames=true&limit=100")
    if cursor:
        url += f"&cursor={cursor}"
    req = urllib.request.Request(url, headers={"User-Agent": "HoneywiseMacro"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    return data.get("data", []), data.get("nextPageCursor") or ""


def choose_server(servers: list[dict], visited: set[str],
                  rng: random.Random | None = None, empty: bool = False) -> str | None:
    """Pick a random server that we have not visited, from the fullest with room, or
    with ``empty`` from the emptiest.

    A server with one free spot counts as full: the list is a little old, and
    live (Dec 25) such servers were often full by the time we got there.
    """
    rng = rng or random
    options = [(s.get("playing", 0), s["id"]) for s in servers
               if s.get("id") not in visited
               and s.get("playing", 0) <= s.get("maxPlayers", 6) - FREE_SPOTS]
    if empty:
        least = min(options, default=(0, ""))[0]
        options = [o for o in options if o[0] == least]
    enough = min(GROWN, max(options, default=(0, ""))[0])
    options = [server for playing, server in options if playing >= enough]
    return rng.choice(options) if options else None
