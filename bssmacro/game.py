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
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import constants
from .config import DATA_DIR, Config
from .core import honey, vision
from .core.blocked import Blocked, BlockWatch, small_grey
from .core.buffs import SpeedReader
from .core.control import Control
from .core.glance import Glance
from .core.input import InputBackend
from .core.movement import Mover
from .core.routes import (
    HIVE_SPACING_TILES,
    Route,
    RouteBlocked,
    RouteBook,
    RouteError,
    walk_to_ramp,
)
from .core.screen import Screen
from .core.vision import cv2
from .state import State
from .stats import Stats
from .webhook import Webhook

log = logging.getLogger(__name__)

# andrew (Dec 23): go to every field by the red cannon, except those of the
# 35 bee zone. A field with a cannon route is tried this often by cannon and
# only then on foot, once.
CANNON_TRIES = 2
# Presses of E before a flight goes ahead anyway, and how long each gets. The
# shortest flight opens its glider 0.55 s after E, so a throw this late has
# missed its times whatever we do.
CANNON_FIRES = 3
CANNON_THROW_SECONDS = 1.0


HIVE_COUNT = 6
FLOWERS_REQUIRED = {"cactus"}  # mixed fields whose flower mix we check on arrival
ROUTE_SPEED_STEADY_SECONDS = 3.0  # a haste change must hold this long mid-route
HIVE_FIRST_STEP_TILES = 0.6   # ramp end to hive 1 (tuned live)
HIVE_PAD_TILES = 2.0          # from the hive wall out onto its pad
HIVE_DEPTH_STEP_TILES = 2.5   # between sweeps of the hive row when looking for our hive
HIVE_SCAN_STEP_TILES = 0.75
HIVE_WALL_TILES = 10.0       # from the spawn pad into the hive wall
HIVE_REALIGN_FIRST_TILES = 6.0  # along the pads before lining up on the hive wall again
FIELD_CHECK_SECONDS = 1.5
FIELD_CHECK_MIN_TEXT = 40     # bright pixels in the pollen counter crop
SPRINKLER_RETRY_SECONDS = 2.0
FLOWERS_MIN_PERCENT = 1.0   # each of red and blue, on a mixed or white field



# A lost hive search sweeps the whole row at several depths (up to ~16 min
# live, round all3): past this, reset instead (reset ends at the hive).
# 90 s was too short: in round all4 it cut off the walks home from blue
# flower, mushroom and stump, whose searches took up to ~2 min in all3.
HIVE_SEARCH_SECONDS = 180.0
PAD_HINT_EVERY = 3      # sweep steps between looks for our pad name
PAD_HINT_QUIET = 8      # steps after a hint before the next
PAD_HINT_SCORE = 0.68
PAD_HINT_SETTLE = 0.3   # s for the prompt to show after a half step
STUCK_AGAIN = 5.0     # s: a second stuck this soon jumps and goes round wider
STUCK_WINDOW = 30.0   # s: a third stuck in this long lines up on the wall again
STUCK_SKIP_TILES = 2.0
OFF_ROW_GOLD = 0.03  # honey-gold share under which no hive is in sight
SCAN_STILL = 2.0    # mean grey change under which the search went nowhere
SCAN_STILL_STEPS = 3  # steps (of HIVE_SCAN_STEP_TILES) the view must stay the same


class _HiveSearchTimeout(Exception):
    """The hive search ran past HIVE_SEARCH_SECONDS."""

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
    # The field the quest book says to gather in next (QuestBookTask).
    quest_field: str | None = None
    wall_clock: object = time.time   # real time, for hourly events like Mondo
    mover: Mover = None  # type: ignore[assignment]
    reset_wait: float | None = None
    debug_dir: Path = DATA_DIR / "debug"   # frames saved for diagnosis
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
        self._glancing = False
        self.at_hive = False
        self.current_field: str | None = None
        self.last_convert = self.control.now()
        self._honey: tuple[int, float] | None = None   # honey at the last visit, and when
        # Set by the scheduler: returns True when a higher-priority task
        # wants to cut the current gather trip short.
        self.interrupt_check = lambda: False

    # ------------------------------------------------------------ status
    def status(self, text: str) -> None:
        self.stats.current_task = text
        log.info(text)

    def notify(self, title: str, text: str = "", level: str = "info",
               screenshot: bool = False, ping: bool = False) -> None:
        image = self.grab() if screenshot else None
        self.webhook.send(title, text, level, image, ping)

    def read_text(self, image: np.ndarray) -> str:
        """Windows OCR of part of a frame ("" where it isn't available)."""
        from .core import ocr
        return ocr.read_text(image)

    def grab(self) -> np.ndarray:
        return self.screen.grab()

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
        own = reader.grab if reader else None
        self._glance.fresh()
        self._glancing = True
        if reader:
            reader.grab, reader.newest_only = self.look, True
        try:
            yield
        finally:
            self._glancing = False
            if reader:
                reader.grab, reader.newest_only = own, False

    # -------------------------------------------------------- reading UI
    def backpack(self) -> int | None:
        """Backpack fill 0-100, or None if the pollen meter can't be read."""
        pct = vision.backpack_percent(self.grab(), self.cfg.capture.backpack_offset)
        self.stats.backpack = pct
        return pct

    def disconnected(self) -> bool:
        return vision.is_disconnected(self.grab())

    def night(self) -> bool:
        return vision.is_night(self.grab())

    # ------------------------------------------------------------- focus
    def focus_roblox(self) -> bool:
        """Make sure key presses go to Roblox and not another window.

        Finds the window, brings it to the front and clicks once inside it
        (near the top left, away from buttons, the spot Natro uses) so the
        game has keyboard focus.
        """
        if self.screen.is_foreground():
            return True
        if not self.screen.locate():
            log.error("Roblox window not found. Open Bee Swarm Simulator first.")
            return False
        ok = self.screen.activate()
        self.control.sleep(0.3)
        self.park_mouse()
        self.inp.click()
        self.control.sleep(0.2)
        if not ok and not self.screen.is_foreground():
            log.error("Could not bring Roblox to the front. Click on the Roblox "
                      "window, then press %s.", self.cfg.hotkeys.start.upper())
            return False
        return True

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
        self.status("Resetting to hive")
        self.inp.release_all()
        self.focus_roblox()
        self.inp.press("esc")
        self.control.sleep(0.4)
        self.inp.press("r")
        self.control.sleep(0.3)
        self.inp.press("enter")
        self.control.sleep(self.reset_wait)
        self.set_camera_pitch()
        self.face_hive()
        if self.cfg.character.reset_turn_offset:
            self.mover.turn(self.cfg.character.reset_turn_offset)
        self.standard_camera()
        self.mover.reset_origin()
        self.at_hive = True
        self.current_field = None
        self.stats.add("resets")

    def face_hive(self) -> None:
        """You respawn facing toward or away from your hive. Look both ways
        and keep the view with more hive in it."""
        here = vision.hive_score(self.grab())
        self.mover.turn(4)
        self.control.sleep(0.3)
        turned = vision.hive_score(self.grab())
        if turned < here:
            self.mover.turn(4)
            self.control.sleep(0.2)
        log.info("Facing the hive (hive score %.2f before turning, %.2f after)",
                 here, turned)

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

    def travel(self, route_name: str, from_reset: bool = True, walk: bool = False) -> bool:
        """Play a route. Returns False (and logs why) if it is missing.

        With ``character.move_method: cannon`` a ``<route>_cannon`` version
        is played when there is one; if the cannon can't be reached the
        walking route is played instead.
        """
        route = self.routes.get(route_name)
        use_cannon = self.cfg.character.move_method == "cannon" and not walk
        cannon = self.routes.get(f"{route_name}_cannon") if use_cannon else None
        if route is None and cannon is None:
            log.warning("No route named '%s'. Record it with: "
                        "python -m bssmacro record \"%s\"", route_name, route_name)
            self.stats.add("missing routes")
            return False
        if cannon is not None:
            if from_reset:
                self.reset_character()
            self.status(f"Travelling: {route_name} (cannon)")
            try:
                self._play(cannon)
                return True
            except RouteError as exc:
                log.warning("%s; walking instead.", exc)
                self.stats.add("cannon misses")
                if route is None:
                    return False
                from_reset = True
        if from_reset:
            self.reset_character()
        self.status(f"Travelling: {route_name}")
        self._play(route)
        return True

    def _play(self, route) -> None:
        with self._walking():
            self._play_walking(route)

    def _play_walking(self, route) -> None:
        reader = self.mover.speed
        steady = getattr(reader, "patience", None)
        if steady is not None:
            reader.patience = max(steady, ROUTE_SPEED_STEADY_SECONDS)
            reader.repay = True
            reader.start_route()
        try:
            route.play(self.mover, self.cfg.character.walkspeed,
                       hive_slot=self.cfg.reconnect.hive_slot,
                       hive_bees=self.cfg.character.hive_bees,
                       hooks={"cannon": self.go_to_cannon, "thrown": self.wait_for_throw,
                              "prompt": self.walk_to_prompt,
                              "watch": (lambda: BlockWatch(self.look, self.control.now))
                              if self.watch_blocks else None})
        finally:
            if steady is not None:
                reader.patience = steady
                reader.repay = False
                reader.owed = 0.0
            self.at_hive = False
            self.mover.reset_origin()

    def go_to_cannon(self, tries: int = 3) -> None:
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
            seen = self._wait_for(self._cannon_prompt_or_jump(), 10.0)
            self.inp.keys_up(["d"])
            if seen:
                for _ in range(9):
                    self.control.sleep(0.5)
                    if vision.cannon_prompt_visible(self.grab()):
                        log.info("At the cannon (try %d).", attempt)
                        return
                    self.mover.hold(["a"], tiles(1.5))
            log.info("Didn't reach the cannon (try %d of %d).", attempt, tries)
            if attempt < tries:
                self.reset_character()
                walk_to_ramp(self.mover, speed, self.cfg.reconnect.hive_slot,
                             (lambda: BlockWatch(self.grab, self.control.now))
                             if self.watch_blocks else None)
        raise RouteError(f"Couldn't reach the cannon after {tries} tries")

    def wait_for_throw(self) -> float:
        """E was just let go: wait until its prompt is gone, so we're off.

        Returns the seconds since that E, for the flight to take off its first
        sleep: flights are timed from the key, as Natro does. If the prompt
        stays, the game missed the key: press it again.
        """
        control = self.control
        for again in range(CANNON_FIRES):
            up = control.now()
            while control.now() - up < CANNON_THROW_SECONDS:
                asked, frame = control.now(), self.look()
                if self._glancing:
                    asked = self._glance.taken
                if frame is not None and asked >= up and not vision.cannon_prompt_visible(frame):
                    log.info("The cannon threw us within %.2f s of letting go of E.", asked - up)
                    return control.now() - up
                control.sleep(0.02)
            if again + 1 < CANNON_FIRES:
                log.info("The cannon didn't fire; pressing E again.")
                self.inp.keys_down(["e"])
                control.sleep(0.1)
                self.inp.keys_up(["e"])
        log.warning("The cannon's prompt is still there after %d presses of E.", CANNON_FIRES)
        return control.now() - up

    def _cannon_prompt_or_jump(self):
        """The check for walking up to the cannon: is the prompt showing?

        Live (Dec 22) the first try after a reset now and then stuck against
        the foot of the ramp with d held, and ran out its 10 s there. When
        the view stands still (core/blocked.py), jump, as a player would.
        """
        watch = BlockWatch(self.grab, self.control.now) if self.watch_blocks else None

        def check(frame) -> bool:
            if vision.cannon_prompt_visible(frame):
                return True
            if watch is not None:
                try:
                    watch()
                except Blocked:
                    log.info("Stuck on the way up to the cannon; jumping.")
                    self.inp.press("space")
                    watch.still_since = None
            return False
        return check

    def prompt_says(self, text: str) -> bool:
        """True when the blue "E" prompt shows at the top centre with ``text``.

        The box is a quick pixel check; the words are read only once it
        shows (OCR is slow), and trusted if OCR isn't available.
        """
        frame = self.grab()
        if not vision.prompt_box_visible(frame):
            return False
        h, w = frame.shape[:2]
        read = self.read_text(frame[:max(1, int(h * 0.10)), int(w * 0.30):int(w * 0.70)])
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

    def _wait_for(self, check, seconds: float, every: float = 0.1) -> bool:
        end = self.control.now() + seconds
        while self.control.now() < end:
            if check(self.grab()):
                return True
            self.control.sleep(every)
        return False

    def go_to_field(self, field_name: str, sprinklers: bool = False) -> bool:
        """Travel to a field; if we didn't land in one, reset and try again:
        by cannon CANNON_TRIES times, then on foot (twice if there is no
        cannon route).

        Other players standing round the hives can stop a walk (Dandelion's
        path crosses them), so check we arrived: swinging the collector in a
        field moves the pollen counter at once. With ``sprinklers`` they are
        placed on arrival, and the game refusing them ("You must be standing
        in a field to build a Sprinkler") counts as a miss too: live (rose,
        Dec 21) a walk that ended by the hive dispensers passed the counter
        check (bees still unloading) and the macro "gathered" there.
        """
        route = f"hive_to_{field_name}"
        # A route blocked on the way (someone or a mob in the path) says little
        # about the next try, so it earns one try more. Live (round all14,
        # pine tree) the cannon missed, then the walk was blocked, and the
        # field was given up without another walk.
        by_cannon = (self.cfg.character.move_method == "cannon"
                     and self.routes.get(f"{route}_cannon") is not None)
        on_foot = self.routes.get(route) is not None
        cannon_tries = CANNON_TRIES if by_cannon else 0
        tries = cannon_tries + (on_foot if by_cannon else 2)
        attempt, blocked_extra = 0, False
        rescue, rescued = None, False
        while attempt < tries:
            attempt += 1
            walk = by_cannon and attempt > cannon_tries
            try:
                if rescue is not None:
                    played, rescue = rescue, None   # once, even if it's blocked
                    self._play(played)
                    travelled = True
                else:
                    travelled = self.travel(route, walk=walk)
            except RouteBlocked as exc:
                log.warning("%s.", exc)
                self.stats.add("blocked routes")
                travelled = None
                if not blocked_extra:
                    blocked_extra, tries = True, tries + 1
            if travelled is False:
                return False
            if travelled:
                # Live (Dec 22, cactus) the camera was still zoomed in 2.4-3.1x on
                # arrival, no cactus flowers were in view and the check passed
                # anyway; zoom out first and, where we know the field's mix of
                # flowers, insist on seeing it.
                self.standard_camera()
                colour = self.field_colour(field_name)
                if colour is None and field_name in FLOWERS_REQUIRED and not self._on_flowers(field_name):
                    log.warning("No %s flowers in sight after the route.", field_name)
                    colour = False
                if colour is False:
                    log.warning("The flowers here aren't %s's after the route.", field_name)
                elif colour or self.in_a_field() or self._in_a_field_after_landing():
                    if not sprinklers:
                        self.current_field = field_name
                        return True
                    self.place_sprinklers()
                    if not self.sprinkler_refused():
                        self.current_field = field_name
                        return True
                    # Live (Dec 22, cactus) a good cannon landing was refused:
                    # the sprinkler went down while we were still gliding. If a
                    # moment later we stand on flowers and collecting still
                    # fills the bag, we're there; place them again.
                    self.control.sleep(SPRINKLER_RETRY_SECONDS)
                    if self._on_flowers(field_name) and self.in_a_field():
                        log.info("Sprinkler refused mid-landing; we're in %s, placing it again.",
                                 field_name)
                        self.place_sprinklers()
                        self.current_field = field_name
                        return True
                    log.warning("The game says we're not in a field (sprinkler refused) after the "
                                "route to %s.", field_name)
            cannon_route = self.routes.get(f"{route}_cannon") if by_cannon and not walk else None
            if cannon_route is not None and getattr(cannon_route, "rescue", None) and not rescued:
                log.warning("The cannon landing missed %s; trying the landing rescue.", field_name)
                self.stats.add("landing rescues")
                rescued, attempt = True, attempt - 1
                rescue = Route(name=f"{cannon_route.name}_rescue", steps=cannon_route.rescue,
                               units=cannon_route.units, start="field", builtin=cannon_route.builtin)
                continue
            retry = "; trying again"
            if by_cannon:
                retry = "; trying the cannon again" if attempt < cannon_tries \
                    else "; walking there instead"
            log.warning("Didn't reach %s (pollen counter not moving)%s.", field_name,
                        retry if attempt < tries else "")
            self.stats.add("missed fields")
            self.reset_character()
        return False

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
        h, w = frame.shape[:2]
        x, y = at
        card = frame[max(0, y - int(h * 0.12)):y - int(h * 0.02), int(w * 0.43):int(w * 0.64)]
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
            red, blue, white = vision.flower_signature(self.grab())[:3]
            votes += min(red, blue) >= FLOWERS_MIN_PERCENT and white >= 5.0
        return votes >= 2

    def sprinkler_refused(self) -> bool:
        """True if the feed (bottom right) says a sprinkler needs a field."""
        if constants.SPRINKLER_COUNTS.get(self.cfg.gather.sprinkler, 0) == 0:
            return False
        frame = self.grab()
        h, w = frame.shape[:2]
        text = self.read_text(frame[int(h * 0.80):, int(w * 0.70):]).lower()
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
        if method == "walk" and self.current_field:
            field = self.current_field
            self.mover.walk_to(0, 0)   # back to where the route into the field ended
            if self._travel_home(field) and self.find_own_hive():
                self.at_hive = True
                self.current_field = None
                return
            log.warning("Couldn't walk back to the hive from %s; resetting "
                        "(the pollen in the bag is lost).", field)
            self.stats.add("lost walks home")
        self.current_field = None
        self.reset_character()

    def _travel_home(self, field: str) -> bool:
        """Play ``<field>_to_hive``, stopping early if we pass our own hive.

        Live (Dec 22) the walk home from clover went right past our hive
        (pad 6, next door) and on to the Shop; stopping where "Make Honey"
        shows keeps the bag however the rest of the route would have gone.
        """
        last = [0.0]
        seen = [None]
        walking: list[str] = []

        def watch() -> None:
            now = self.control.now()
            if now - last[0] < 0.25 and not self._glancing:
                return
            last[0] = now
            frame = self.look()
            if frame is None or self._glancing and frame is seen[0]:
                return
            seen[0] = frame
            if vision.make_honey_prompt_visible(frame):
                walking[:] = [k for k in self.mover.held if k in "wasd"]
                raise _AtOwnHive

        # Live (Dec 22, mushroom) the gatherer left the camera pushed right in
        # behind us, the walk home reached the hive row that way and the
        # search along the pads never found ours: zoom out first, as after a
        # reset.
        self.standard_camera()
        old, self.mover.guard = self.mover.guard, watch
        try:
            return self.travel(f"{field}_to_hive", from_reset=False)
        except _AtOwnHive:
            self.inp.release_all()
            log.info("Passed our own hive on the way home; stopping there.")
            self.mover.guard = old
            self._back_onto_our_pad(walking)
            return True
        finally:
            self.mover.guard = old

    def _back_onto_our_pad(self, held: list[str]) -> None:
        """We saw "Make Honey" while walking: if we slid past it, step back.

        Live (rounds all17 spider, all19 cactus) the walk home stopped on
        our prompt, slid off the pad as the keys came up, and the search
        that followed walked away and never found it in 180 s.
        """
        self.control.sleep(0.3)
        if not held or self.at_own_hive():
            return
        back = {"w": "s", "s": "w", "a": "d", "d": "a"}
        keys = [back[k] for k in held]
        tile = 4.0 / self.cfg.character.walkspeed
        for _ in range(6):
            self.mover.hold(keys, 0.5 * tile)
            self.control.sleep(0.3)
            if self.at_own_hive():
                log.info("Stepped back onto our hive's pad.")
                return

    def find_own_hive(self) -> bool:
        """From the hive row, walk along the pads to our hive's "Make Honey".

        Walking routes back from a field end somewhere along the hive row
        (Natro then searches for the hive too).
        """
        speed = self.cfg.character.walkspeed

        def tiles(n: float) -> float:
            return n * 4.0 / speed

        self._saw_cannon = False
        self._cannon_walk_tried = False
        self._scan_ref = None
        self._hive_search_ends = self.control.now() + HIVE_SEARCH_SECONDS
        try:
            with self._walking():
                return self._search_for_hive(tiles)
        except _HiveSearchTimeout:
            log.warning("Couldn't find our hive in %.0f s; resetting.", HIVE_SEARCH_SECONDS)
            self.stats.add("hive searches timed out")
            return False
        finally:
            self._hive_search_ends = None

    def _search_for_hive(self, tiles) -> bool:
        if self.at_own_hive():
            return True
        # Live (round all13, strawberry) the camera stood inside a grey wall
        # by the shop, right by the hive row, and this called it lost; the
        # reset threw away a walk home that was in the right place. Until it
        # can tell those apart it only notes it and the search goes on.
        if self._off_the_hive_row():
            log.info("The walk home may have ended off the hive row (no hives in sight); "
                     "searching anyway.")
            self.stats.add("walks home maybe off the row")
        if self._sweep_row_from_ramp_end():
            return True
        # Natro's walk paths end at one end of the hive row and it then walks
        # along the row (nm_findHiveSlot). Our dead reckoning ends a little
        # nearer or farther from the pads, so sweep the row at three depths.
        span = HIVE_SPACING_TILES * HIVE_COUNT + 3.0
        for depth_key, depth, key in ((None, 0.0, "a"), ("w", HIVE_DEPTH_STEP_TILES, "d"),
                                      ("s", 2 * HIVE_DEPTH_STEP_TILES, "a")):
            if depth_key:
                self.mover.hold([depth_key], tiles(depth))
            walked = 0.0
            while walked <= span:
                if self.at_own_hive():
                    return True
                self._scan_step(key, tiles)
                walked += HIVE_SCAN_STEP_TILES
        return False

    def _off_the_hive_row(self) -> bool:
        """True when no hive is in sight at all where the walk home ended.

        Live (round all11) pineapple's walk home ended among the rocks by
        pad 1 (honey-gold 0.002 of the upper screen all search) and
        bamboo's in the blue flower field (0.02); searches on the hive row
        read 0.13-0.29, clover's at its lowest 0.05. Rather than search
        there for 180 s, give up at once.
        """
        if not self.watch_blocks:
            return False
        def looks() -> float:
            best = 0.0
            for i in range(3):
                if i:
                    self.control.sleep(0.3)
                best = max(best, vision.honey_gold(self.grab()))
            return best

        first = looks()
        if first >= OFF_ROW_GOLD:
            return False
        # A camera inside a wall (round all13, strawberry) usually clears
        # once we step off it: look again a tile back, and log both.
        self.mover.hold(["s"], 4.0 / self.cfg.character.walkspeed)
        second = looks()
        self.mover.hold(["w"], 4.0 / self.cfg.character.walkspeed)
        log.info("Hives in sight where the walk home ended: honey-gold %.3f, %.3f a tile back.",
                 first, second)
        return second < OFF_ROW_GOLD

    def _own_pad_in_view(self) -> bool:
        """True when our hive's pad name (data/templates/own_pad.png, cut from
        the player's own pad, not shipped) is in view.

        Measured on films (rounds all11-all13): background scores 0.49-0.62,
        our pad's name in view but not stood on 0.75-0.98. Stood on, the
        player hides it, so this is a hint to look round, not a find.
        A look at half size takes ~0.2 s, so it runs every few steps.
        """
        if not self.watch_blocks or cv2 is None:
            return False
        tpl = getattr(self, "_pad_tpl", False)
        if tpl is False:
            tpl = vision._load_template("own_pad") if vision.has_template("own_pad") else None
            if tpl is not None and tpl.ndim == 3:
                tpl = cv2.cvtColor(tpl, cv2.COLOR_RGB2GRAY)
            self._pad_tpl = tpl
        if tpl is None:
            return False
        frame = self.grab()
        h, w = frame.shape[:2]
        half = cv2.resize(frame, (w // 2, h // 2))
        g = cv2.cvtColor(half[int(h * 0.175):int(h * 0.475)], cv2.COLOR_RGB2GRAY)
        for k in (0.8, 1.0, 1.25):
            t = cv2.resize(tpl, (max(4, int(tpl.shape[1] * k)), max(4, int(tpl.shape[0] * k))))
            if t.shape[0] > g.shape[0] or t.shape[1] > g.shape[1]:
                continue
            if cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED).max() >= PAD_HINT_SCORE:
                return True
        return False

    def _scan_step(self, key: str, tiles, end_of_row: bool = False) -> bool:
        """One step of the pad search; off the wall when the steps go nowhere.

        Live (round all6, pineapple) the search spent its whole time pressed
        against a block by the end hive, the view never changing. When the
        view is the same as it was SCAN_STILL_STEPS steps ago (3 studs a
        step, ~9 in all), step a tile out from the hive wall and go on.

        Comparing one step's before and after fired on every walk home in
        round all8, 1-3 times in the first 40 s: a step is a 0.1 s hold, and
        the frame taken right after it can still be from before it.
        """
        self.mover.hold([key], tiles(HIVE_SCAN_STEP_TILES))
        if not self.watch_blocks:
            return
        now = small_grey(self.grab())
        ref = getattr(self, "_scan_ref", None)
        if ref is None or ref[0] != key or ref[1].shape != now.shape:
            self._scan_ref = (key, now, 0)
            return
        steps = ref[2] + 1
        if steps < SCAN_STILL_STEPS:
            self._scan_ref = (key, ref[1], steps)
            return
        change = float(np.abs(ref[1] - now).mean())
        if change < SCAN_STILL and end_of_row:
            # Live (round all14, spider) the d sweep reached hive 1's side by
            # the red cannon; stepping round it led into the passage behind
            # the cannon. Heading that way, blocked means the row's end.
            log.info("The sweep reached the end of the row (change %.1f); sweeping back.", change)
            self._scan_ref = None
            return True
        if change < SCAN_STILL:
            # Live (round all10, spider) two of these left the search a
            # tile or two out from the pads; it then walked across our pad
            # in front of where "Make Honey" shows. Step out round the
            # obstacle, go on past it and back in to the same depth.
            # Live (round all13, pine tree) one corner, a blue wall by a red
            # slope, caught this 21 times in 2.5 min: the same step round
            # walked back into it. Fires close together escalate.
            now_t = self.control.now()
            fires = [t for t in getattr(self, "_stuck_fires", []) if now_t - t < STUCK_WINDOW]
            fires.append(now_t)
            self._stuck_fires = fires
            self._scan_ref = None
            if len(fires) >= 3:
                log.info("The search is stuck against something again (%d times in %.0f s, "
                         "change %.1f); lining up on the hive wall further along.",
                         len(fires), STUCK_WINDOW, change)
                self._stuck_fires = []
                self.mover.hold(["s"], tiles(1.0))
                self.mover.hold([key], tiles(STUCK_SKIP_TILES))
                self._scan_realign = True
            elif len(fires) == 2 and fires[-1] - fires[-2] < STUCK_AGAIN:
                log.info("The search is stuck against something again; jumping, then "
                         "round it wider (change %.1f).", change)
                self.mover.hold([key, "space"], tiles(1.0))
                self.mover.hold(["s"], tiles(2.0))
                self.mover.hold([key], tiles(3 * HIVE_SCAN_STEP_TILES))
                self.mover.hold(["w"], tiles(2.0))
            else:
                log.info("The search is stuck against something; stepping round it "
                         "(change %.1f).", change)
                self.mover.hold(["s"], tiles(1.0))
                self.mover.hold([key], tiles(2 * HIVE_SCAN_STEP_TILES))
                self.mover.hold(["w"], tiles(1.0))
        else:
            self._scan_ref = (key, now, 0)

    def at_own_hive(self, frame=None) -> bool:
        """True when our hive's prompt shows: "Make Honey", full bag or empty.

        The template only knows "Make Honey"; with an empty bag the prompt
        says "To Make Honey, Collect Pollen...", and live (Dec 22) the sweep
        along the pads never matched at all on some walks home. Any other
        blue prompt box is read (OCR, ~2 s) and kept if it mentions making
        honey; trade requests and dispensers along the row don't.
        """
        ends = getattr(self, "_hive_search_ends", None)
        if ends is not None and self.control.now() > ends:
            raise _HiveSearchTimeout
        frame = self.grab() if frame is None else frame
        if self.close_reward_popup(frame):
            frame = self.grab()
        if vision.cannon_prompt_visible(frame):
            self._saw_cannon = True
        if vision.make_honey_prompt_visible(frame):
            return True
        if not vision.prompt_box_visible(frame):
            return False
        h, w = frame.shape[:2]
        box = frame[:max(1, int(h * 0.10)), int(w * 0.30):int(w * 0.70)]
        # Live (round all5) the search walked past the Black Bear and the
        # shop with their prompts up, reading the same words (~2 s of OCR)
        # at every step, and ran out its time. The same prompt again is
        # the same answer. Compare the box's letters at full size: a small
        # grey copy can't tell "Claim Hive" from "Make Honey" (its samples
        # miss the thin letters) and would walk us past our own hive.
        look = vision.prompt_text_mask(frame)
        seen = getattr(self, "_last_prompt", None)
        if seen is not None and look is not None and vision.same_prompt_text(seen[0], look):
            return seen[1]
        text = self.read_text(box)
        ours = "make honey" in text.lower().replace("\n", " ")
        self._last_prompt = (look, ours)
        return ours

    def _sweep_row_from_ramp_end(self) -> bool:
        """Line up on the hive wall, step out onto the pads, walk every pad.

        Walks home end a few tiles off (live, Dec 22: mushroom at the red
        cannon, clover by pad 6). Into the hive wall until it stops us takes
        out the depth error; then along the pads one way to past the ramp end
        and all the way back, watching for our "Make Honey". Live (dandelion,
        Dec 22) walking along the wall itself was blocked by a hive's side
        short of the ramp end, so the sweep runs on the pads, both ways, and
        relies on no stop along the row.
        """
        speed = self.cfg.character.walkspeed

        def tiles(n: float) -> float:
            return n * 4.0 / speed

        def found() -> bool:
            if self.at_own_hive():
                log.info("Found our hive walking the pads.")
                return True
            # Live (round all13, pine tree) the sweep climbed onto the red
            # cannon's platform and then wandered behind it for two minutes.
            # The cannon's prompt says we are at the ramp end. Live (round
            # all14, rose) the old cannon-to-hive walk from there ended in the
            # shop, so: back off, line up on the hive wall once and sweep the
            # row from this end (once a search; then the sweep carries on).
            if getattr(self, "_saw_cannon", False) and not getattr(self, "_cannon_walk_tried", True):
                self._cannon_walk_tried = True
                log.info("The sweep reached the red cannon; sweeping the row from the ramp end.")
                self.mover.hold(["s"], tiles(2.0))
                return line_up(HIVE_PAD_TILES) or sweep("a", row, HIVE_PAD_TILES)
            return False

        def line_up(depth: float) -> bool:
            """Into the hive wall until it stops us, then out onto the pads."""
            self.mover.hold(["w"], tiles(HIVE_WALL_TILES))
            if found():
                return True
            self.mover.hold(["s"], tiles(depth))
            return False

        def near_pad(depth: float) -> bool:
            """Our pad's name is in view: look round here slowly, half a tile
            at a time with a pause for the prompt, then line up once."""
            log.info("Our hive's pad is in view; looking round here slowly.")
            for key in ("d", "d", "a", "a", "a", "a", "d", "d"):
                self.mover.hold([key], tiles(0.5))
                self.control.sleep(PAD_HINT_SETTLE)
                if found():
                    return True
            return line_up(depth)

        def sweep(key: str, length: float, depth: float) -> bool:
            # Live (round all11, spider) the first line-up was against the
            # front of the red cannon's platform, some 10 studs out from the
            # hive wall, and the whole sweep then ran in that lane, clear of
            # the pads, past our hive. Line up again a little way in and then
            # every hive, so a wrong line-up costs one pad, not the row.
            walked, again = 0.0, HIVE_REALIGN_FIRST_TILES
            steps, quiet = 0, 0
            while walked <= length:
                if found():
                    return True
                steps += 1
                quiet -= 1
                if steps % PAD_HINT_EVERY == 0 and quiet <= 0 and self._own_pad_in_view():
                    quiet = PAD_HINT_QUIET
                    if near_pad(depth):
                        return True
                # Live (round all13: pepper, dandelion, pine tree) a line-up
                # past hive 1, beside the red cannon, walked into the passage
                # behind it and the search spent its time there. Line up on
                # the row only, and only on the a sweep: the d sweep heads for
                # the ramp and cannon end and overshoots it from mid-row.
                if key == "a" and again <= walked <= row:
                    if line_up(depth):
                        return True
                    again += HIVE_SPACING_TILES
                # Past the row on the a sweep a still view is the shop end.
                if self._scan_step(key, tiles, end_of_row=key == "d" or walked > row):
                    at_end[0] = key == "d"
                    return False
                walked += HIVE_SCAN_STEP_TILES
                if getattr(self, "_scan_realign", False):
                    self._scan_realign = False
                    walked += STUCK_SKIP_TILES
                    if line_up(depth):
                        return True
            return False

        def straight_to_our_pad(depth: float) -> bool:
            """From the ramp end, walk straight to our slot's pad and look
            round it, before sweeping the row pad by pad (any slot, the same
            few seconds). Then back to the ramp end for the sweep."""
            slot = self.cfg.reconnect.hive_slot
            along = max(0.0, HIVE_FIRST_STEP_TILES + HIVE_SPACING_TILES * (slot - 1) - 1.5)
            log.info("At the ramp end; walking straight to hive %d's pad.", slot)
            self.mover.hold(["a"], tiles(along))
            if line_up(depth):
                return True
            for key in ("a", "a", "a", "a", "a", "a"):
                self.mover.hold([key], tiles(0.5))
                self.control.sleep(PAD_HINT_SETTLE)
                if found():
                    return True
            self.mover.hold(["d"], tiles(along + 3.0))
            return False

        row = HIVE_SPACING_TILES * HIVE_COUNT + 3.0
        at_end = [False]
        self.mover.hold(["w"], tiles(HIVE_WALL_TILES))
        for depth in (HIVE_PAD_TILES, HIVE_DEPTH_STEP_TILES):
            self.mover.hold(["s"], tiles(depth))
            if sweep("d", row, depth):
                return True
            if at_end[0] and depth == HIVE_PAD_TILES and straight_to_our_pad(depth):
                return True
            if sweep("a", 2 * row, depth):
                return True
            self.mover.hold(["d"], tiles(row))   # back to the middle of the row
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
        spacing = 6.0
        offsets = [(-1, -1), (1, -1), (1, 1), (-1, 1)][:count]
        for ox, oz in offsets:
            self.mover.walk_to(ox * spacing / 2, oz * spacing / 2)
            self.mover.jump()
            self.control.sleep(0.15)
            self.inp.press(key)
            self.control.sleep(0.4)
        self.mover.walk_to(0, 0)

    # -------------------------------------------------------- converting
    def convert(self) -> None:
        """Make honey at the hive until the backpack is empty."""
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
                        "Run `python -m bssmacro calibrate` to check it.")
        # The meter's colour steps only every few percent, and a big bag
        # converts slowly: live, a full 45M bag sat in the "100%" colour for
        # over 12 s while honey was being made, so we gave up early. The
        # pollen counter's digits change every second, so they count as
        # progress too.
        counter = vision.pollen_counter(self.grab())
        while self.control.now() - start < c.convert_timeout:
            self.control.sleep(1.0)
            frame = self.grab()
            pct = vision.backpack_percent(frame, self.cfg.capture.backpack_offset)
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
        if c.convert_balloon and c.balloon_wait > 0:
            self.status("Waiting for balloon")
            self.control.sleep(c.balloon_wait)
        self.last_convert = self.control.now()
        self.stats.add("conversions")
        self.count_honey()

    HONEY_LOOKS = 6    # looks at the honey counter before giving up
    MOST_HONEY = 0.1   # a visit that adds more than this share of all our honey is a misreading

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
        if have is None:
            log.debug("Couldn't read the honey counter: %r", honey.honey_text(frame))
            return
        if self._honey is not None:
            before, then = self._honey
            earned = have - before
            if not 0 <= earned <= before * self.MOST_HONEY:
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
            os.startfile(url)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", url], check=False)
        else:
            subprocess.run(["xdg-open", url], check=False)

    def close_roblox(self) -> None:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/IM", "RobloxPlayerBeta.exe", "/F"],
                           check=False, capture_output=True)
        elif sys.platform == "darwin":
            subprocess.run(["pkill", "-x", "RobloxPlayer"], check=False)

    def join_url(self, instance_id: str | None = None) -> str:
        r = self.cfg.reconnect
        code = private_link_code(r.private_server_link)
        if instance_id:
            return (f"roblox://experiences/start?placeId={constants.PLACE_ID}"
                    f"&gameInstanceId={instance_id}")
        if code:
            return f"roblox://placeID={constants.PLACE_ID}&linkCode={code}"
        return f"roblox://placeID={constants.PLACE_ID}"

    def rejoin(self, instance_id: str | None = None, load_seconds: float = 35) -> bool:
        """Close Roblox, join again, wait for the game, and claim a hive."""
        self.status("Reconnecting")
        self.notify("Reconnecting", "Rejoining Bee Swarm Simulator.", "warn")
        self.inp.release_all()
        self.close_roblox()
        self.control.sleep(3)
        self.launch_url(self.join_url(instance_id))
        deadline = self.control.now() + 90
        while self.control.now() < deadline:
            self.control.sleep(2)
            if self.screen.locate():
                break
        else:
            log.warning("Roblox did not open")
            return False
        self.screen.activate()
        self.control.sleep(load_seconds)
        if self.disconnected():
            return False
        self.claim_hive()
        self.stats.add("reconnects")
        return True

    def claim_hive(self) -> None:
        """Walk to the hive slot and press E. Needs a recorded route.

        Without one, look along the hive row for a free hive instead.
        """
        slot = self.cfg.reconnect.hive_slot
        for name in (f"claim_hive_{slot}", "claim_hive"):
            route = self.routes.get(name)
            if route:
                self.status(f"Claiming hive {slot}")
                route.play(self.mover, self.cfg.character.walkspeed,
                           hive_slot=slot, hive_bees=self.cfg.character.hive_bees)
                self.inp.press("e")
                self.control.sleep(1)
                self.reset_character()
                return
        self.ensure_hive()

    def owns_hive_here(self, looks: int = 3) -> bool:
        """After a reset: step onto the pad and see if it is our hive.

        Your own hive shows a blue prompt ("Make Honey", or "To Make Honey,
        Collect Pollen..." with an empty bag). Without a hive you respawn on
        the spawn pad, where no prompt shows. Look a few times, a little
        further onto the pad each time, before deciding there is no hive
        (one look missed andrew's hive at dusk).
        """
        speed = self.cfg.character.walkspeed
        self.mover.hold(["w"], 1.5 * 4.0 / speed)
        frame = None
        for look in range(looks):
            self.control.sleep(0.6)
            frame = self.grab()
            if vision.make_honey_prompt_visible(frame) or (
                    vision.prompt_box_visible(frame)
                    and not vision.claim_prompt_visible(frame)):
                return True
            if look < looks - 1:
                self.mover.hold(["w"], 0.5 * 4.0 / speed)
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
            Image.fromarray(frame).save(path)
            log.info("Saved %s for diagnosis.", path)
        except Exception as exc:  # never let a debug save stop the macro
            log.debug("Couldn't save %s: %s", name, exc)

    def ensure_hive(self) -> bool:
        """Make sure the player has a hive; claim the first free one if not.

        Walks to the ramp end of the hive row (hive 1) and checks each hive's
        pad: "Claim Hive" is claimed; our own "Make Honey" means we already
        have that hive. On a claim the hive slot setting is updated for this
        run (save the preset to keep it). Returns False if no free hive was
        found, in which case the configured hive slot is kept.
        """
        self.reset_character()
        owned = self.owns_hive_here()
        if owned:
            # Which slot it is depends on the server: a new server put
            # andrew's hive in slot 2 while the preset said 5, and every
            # route from the hive started in the wrong place (live, Dec 23).
            # Walk the row once to find it, so any hive works without a setting.
            log.info("Already have a hive; finding which one along the row.")
        speed = self.cfg.character.walkspeed

        def tiles(n: float) -> float:
            return n * 4.0 / speed

        self.status("Finding our hive" if owned else "Looking for a free hive")
        self.reset_character()
        # Without a hive you respawn on the spawn pad, further out from the
        # hive wall than a hive's own pad. Natro's ramp walk (5 tiles in) then
        # ran along open ground past the ramp end and up the cannon ramp
        # (live, Dec 21, a new server). Walk well into the wall first: it
        # stops us, so the extra steps are harmless from a hive pad too.
        self.mover.hold(["w"], tiles(HIVE_WALL_TILES))
        walk_to_ramp(self.mover, speed, HIVE_COUNT)  # overshoot: stops at the ramp end
        # Checked live: the ramp end is level with hive 1, and the prompt shows
        # once you stand on a hive's pad, a couple of tiles out from the wall.
        # Timed steps drift by about a tile per hive, so walk along the pads
        # in short steps and watch for the prompt instead of stopping at
        # computed spots.
        self.mover.hold(["s"], tiles(HIVE_PAD_TILES))
        walked = 0.0
        end = HIVE_FIRST_STEP_TILES + HIVE_SPACING_TILES * (HIVE_COUNT - 1) + 3.0
        while walked <= end:
            frame = self.grab()
            slot = min(HIVE_COUNT, max(1, round(
                (walked - HIVE_FIRST_STEP_TILES) / HIVE_SPACING_TILES) + 1))
            # With an empty bag our pad shows "To Make Honey, Collect Pollen
            # From Flower Fields" instead (live, Dec 23: the finder walked past
            # our pad and kept the wrong slot); owns_hive_here takes it too.
            if vision.make_honey_prompt_visible(frame) or (
                    owned and vision.prompt_box_visible(frame)
                    and not vision.claim_prompt_visible(frame)):
                if slot != self.cfg.reconnect.hive_slot:
                    log.info("Found our own hive at hive %d (the setting said %d); using %d.",
                             slot, self.cfg.reconnect.hive_slot, slot)
                else:
                    log.info("Found our own hive at hive %d.", slot)
                self.cfg.reconnect.hive_slot = slot
                self.reset_character()
                return True
            if vision.claim_prompt_visible(frame) and not owned:
                self.inp.press("e")
                self.control.sleep(2.0)
                if vision.claim_prompt_visible(self.grab()):
                    log.warning("Pressed E at hive %d but it is still free.", slot)
                else:
                    log.info("Claimed hive %d. Set reconnect.hive_slot to %d in your "
                             "preset to keep it.", slot, slot)
                    self.notify("Claimed a hive",
                                f"Hive {slot} (counted from the cannon end).")
                    self.cfg.reconnect.hive_slot = slot
                    self.reset_character()
                    return True
            self.mover.hold(["a"], tiles(HIVE_SCAN_STEP_TILES))
            walked += HIVE_SCAN_STEP_TILES
        if owned:
            log.warning("Didn't see our hive's pad along the row; keeping hive slot %d.",
                        self.cfg.reconnect.hive_slot)
            self.reset_character()
            return True
        log.info("No free hive to claim; assuming you already have hive %d.",
                 self.cfg.reconnect.hive_slot)
        self.reset_character()
        return False


def private_link_code(link: str) -> str | None:
    m = re.search(r"privateServerLinkCode=([\w-]+)", link or "")
    return m.group(1) if m else None


def fetch_public_servers(place_id: int = constants.PLACE_ID, cursor: str = "",
                         timeout: float = 10) -> tuple[list[dict], str]:
    """One page of public servers from the Roblox games API."""
    url = (f"https://games.roblox.com/v1/games/{place_id}/servers/Public"
           f"?sortOrder=Desc&excludeFullGames=true&limit=100")
    if cursor:
        url += f"&cursor={cursor}"
    req = urllib.request.Request(url, headers={"User-Agent": "BSSMacro"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    return data.get("data", []), data.get("nextPageCursor") or ""


def choose_server(servers: list[dict], visited: set[str],
                  rng: random.Random | None = None) -> str | None:
    """Pick a random server that has room and that we have not visited."""
    rng = rng or random
    options = [s["id"] for s in servers
               if s.get("id") not in visited
               and s.get("playing", 0) < s.get("maxPlayers", 6)]
    return rng.choice(options) if options else None


class _AtOwnHive(Exception):
    """Raised from the walk home's guard when "Make Honey" shows."""
