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
from .core.blocked import BlockWatch
from .core.buffs import SpeedReader
from .core.control import Control
from .core.glance import Glance
from .core.input import InputBackend
from .core.movement import Mover
from .core.routes import (
    HIVE_SPACING_TILES,
    RouteBlocked,
    RouteBook,
    RouteError,
    walk_to_ramp,
)
from .core.screen import Rect, Screen
from .state import State
from .stats import Stats
from .webhook import Webhook

log = logging.getLogger(__name__)

# Natro resets and walks to the red cannon again this often before it gives up.
CANNON_TRIES = 10

HIVE_COUNT = 6
FLOWERS_REQUIRED = {"cactus"}  # mixed fields whose flower mix we check on arrival
HIVE_FIRST_STEP_TILES = 0.6   # ramp end to hive 1 (tuned live)
HIVE_PAD_TILES = 2.0          # from the hive wall out onto its pad
HIVE_SCAN_STEP_TILES = 0.75
HIVE_WALL_TILES = 10.0       # from the spawn pad into the hive wall
FIELD_CHECK_SECONDS = 1.5
FIELD_CHECK_MIN_TEXT = 40     # bright pixels in the pollen counter crop
SPRINKLER_RETRY_SECONDS = 2.0
FLOWERS_MIN_PERCENT = 1.0   # each of red and blue, on a mixed or white field
# Or red flowers, blue ones and leaves by how the colours compare: cactus from
# the cannon 3-5, 2.5-4 and 74-79; hive pads 3, 1 and 45; the red cannon 10% leaves.
AMONG_LEAVES_PERCENT = (1.5, 2.0, 40.0)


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
        self._glancing = False
        self.at_hive = False
        self.current_field: str | None = None
        self.last_convert = self.control.now()
        self._honey: tuple[int, float] | None = None   # honey at the last visit, and when
        # Set by the scheduler: returns True when a higher-priority task
        # wants to cut the current gather trip short.
        self.interrupt_check = lambda: False
        self.honey_text_seen = False    # the "(+N/sec)" by the honey has shown on this screen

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

    def grab_prompt(self) -> np.ndarray:
        """Like :meth:`grab`, but only where the "E" prompts show; the rest is
        black. Natro takes just that box while a key is held, so it stops soon
        after the prompt comes up. A whole window is about 40 times the pixels,
        and on a busy PC (live, lap 5, Dec 23) we ran on past our hive.
        """
        r = self.screen.rect
        half, rows = vision.PROMPT_BOX_HALF_WIDTH, min(r.height, vision.PROMPT_BOX_ROWS[1])
        x0, x1 = max(0, r.width // 2 - half), min(r.width, r.width // 2 + half)
        frame = np.zeros((r.height, r.width, 3), np.uint8)
        frame[:rows, x0:x1] = self.screen.grab(Rect(r.left + x0, r.top, x1 - x0, rows))
        return frame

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

    def travel(self, route_name: str, from_reset: bool = True) -> bool:
        """Play a route. Returns False (and logs why) if it is missing, or if
        the red cannon can't be reached.

        With ``character.move_method: cannon`` the ``<route>_cannon`` version
        is played when there is one.
        """
        route = self.routes.get(route_name)
        cannon = (self.routes.get(f"{route_name}_cannon")
                  if self.cfg.character.move_method == "cannon" else None)
        if route is None and cannon is None:
            log.warning("No route named '%s'. Record it with: "
                        "python -m bssmacro record \"%s\"", route_name, route_name)
            self.stats.add("missing routes")
            return False
        if from_reset:
            self.reset_character()
        self.status(f"Travelling: {route_name}{' (cannon)' if cannon else ''}")
        try:
            self._play(cannon or route)
        except RouteBlocked:
            raise
        except RouteError as exc:
            log.warning("%s; leaving %s for now. If this keeps happening, set the way "
                        "of travelling to walk.", exc, route_name)
            self.stats.add("cannon misses")
            return False
        return True

    def _play(self, route) -> None:
        with self._walking():
            self._play_walking(route)

    def _play_walking(self, route) -> None:
        """Natro's own routes are played exactly as Natro plays them (andrew,
        Dec 23): the keys and times of the path, the speed read at face value
        all the way, and nothing of ours in between. A player's own route also
        gets our look-out for walls."""
        reader = self.mover.speed
        exact = isinstance(reader, SpeedReader)
        if exact:
            reader.at_face_value = True
        watch = None
        if self.watch_blocks and not route.builtin:
            def watch():
                return BlockWatch(self.look, self.control.now)
        try:
            route.play(self.mover, self.cfg.character.walkspeed,
                       hive_slot=self.cfg.reconnect.hive_slot,
                       hive_bees=self.cfg.character.hive_bees,
                       hooks={"cannon": self.go_to_cannon, "prompt": self.walk_to_prompt,
                              "watch": watch})
        finally:
            if exact:
                reader.at_face_value = False
            self.at_hive = False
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
            seen = self._wait_for(vision.cannon_prompt_visible, 10.0, every=0.01,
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
            if attempt < tries:
                self.reset_character()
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

    def _wait_for(self, check, seconds: float, every: float = 0.1, grab=None) -> bool:
        grab = grab or self.grab
        end = self.control.now() + seconds
        while self.control.now() < end:
            if check(grab()):
                return True
            self.control.sleep(every)
        return False

    def go_to_field(self, field_name: str, sprinklers: bool = False) -> bool:
        """Travel to a field and, with ``sprinklers``, place them there.

        Like Natro, trust the route: whether we really are in the field shows
        by the honey coming in (``GatherTrip.check``), and if it doesn't the
        trip ends with a reset. Only a test round looks where we landed
        (``check_arrival``), to score it. False if we aren't there: no route,
        no cannon, or a test landing that missed.
        """
        route = f"hive_to_{field_name}"
        try:
            travelled = self.travel(route)
        except RouteBlocked as exc:     # a player's own route; Natro's never stop for a wall
            log.warning("%s.", exc)
            self.stats.add("blocked routes")
            try:
                travelled = self.travel(route)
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
            frame = self.grab()
            red, blue, white = vision.flower_signature(frame)[:3]
            there = min(red, blue) >= FLOWERS_MIN_PERCENT and white >= 5.0
            if not there:           # by night, or only a strip of the field in view
                among = vision.flowers_among_leaves(frame)
                there = all(got >= least for got, least in zip(among, AMONG_LEAVES_PERCENT))
            votes += there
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
        """Play ``<field>_to_hive`` to its end, as Natro does."""
        # Live (Dec 22, mushroom) the gatherer left the camera pushed right in
        # behind us, the walk home reached the hive row that way and the
        # search along the pads never found ours: zoom out first, as after a
        # reset.
        self.standard_camera()
        return self.travel(f"{field}_to_hive", from_reset=False)

    def _natros_hive_search(self, tiles) -> bool:
        """Natro's nm_findHiveSlot: from the end of the walk home hold a along
        the hives until our prompt shows (at most 15 s), then make sure we
        didn't slide past it, stepping back 1.5 tiles at a time."""
        others: list = []       # prompts read and found not to be ours

        def ours(frame) -> bool:
            # "Make Honey", or "To Make Honey, Collect Pollen" with an empty
            # bag, which takes reading: any prompt but the ones we know.
            if vision.make_honey_prompt_visible(frame):
                return True
            if not vision.prompt_box_visible(frame) or vision.claim_prompt_visible(frame) \
                    or vision.cannon_prompt_visible(frame):
                return False
            text = vision.prompt_text_mask(frame)
            return text is None or not any(vision.same_prompt_text(o, text) for o in others)

        left = 15.0
        while left > 0:
            if not ours(self.grab_prompt()):
                start = self.control.now()
                self.inp.keys_down(["a"])
                try:
                    seen = self._wait_for(ours, left, every=0.01, grab=self.grab_prompt)
                finally:
                    self.inp.keys_up(["a"])
                left -= self.control.now() - start
                if not seen:
                    return False
            for _ in range(9):
                self.control.sleep(0.5)
                frame = self.grab_prompt()
                if ours(frame):
                    if self.at_own_hive(frame):
                        return True
                    text = vision.prompt_text_mask(frame)
                    if text is None:
                        return False
                    others.append(text)
                    break                       # somebody else's: walk on
                self.mover.hold(["d"], tiles(1.5))
            else:
                return False
        return False

    def find_own_hive(self) -> bool:
        """From the end of a walk home, find our hive the way Natro does. False
        when it isn't there: Natro resets then, which ends on our own pad."""
        speed = self.cfg.character.walkspeed
        return self._natros_hive_search(lambda tiles: tiles * 4.0 / speed)

    def at_own_hive(self, frame=None) -> bool:
        """True when our hive's prompt shows: "Make Honey", full bag or empty.

        The template only knows "Make Honey"; with an empty bag the prompt
        says "To Make Honey, Collect Pollen...", and live (Dec 22) the sweep
        along the pads never matched at all on some walks home. Any other
        blue prompt box is read (OCR, ~2 s) and kept if it mentions making
        honey; trade requests and dispensers along the row don't.
        """
        frame = self.grab() if frame is None else frame
        if self.close_reward_popup(frame):
            frame = self.grab()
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
                    and not vision.claim_prompt_visible(frame)
                    and not vision.cannon_prompt_visible(frame)):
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
