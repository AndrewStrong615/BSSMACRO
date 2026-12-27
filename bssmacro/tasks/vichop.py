"""Vic Hop: from server to server, to fight the Vicious Bee where it's night.

The hopping is what Revolution Macro's Vic Hop does: public servers, none twice,
and on to the next one if it's day. The search is Fuzzy Macro's (BSD 3-Clause):
one walk past five fields, looking at each from below the ground, where the bee
shows while it hides. Revolution looks at the same five.

The fight and how we tell that it's on are Natro Macro's (GPL-3.0, nm_killVB): the
bee attacks who comes near, and the game says so in the chat with a warning sign,
and with a party popper once it's dead. It drops nothing to pick up: who hit it
gets the stingers. Where we can't look from below we search as Natro does too
(nm_locateVB), by walking through six fields until it attacks.
"""

from __future__ import annotations

import logging
import threading
from collections import Counter
from typing import TYPE_CHECKING, NamedTuple

import numpy as np

from ..core import mobs, pictures, viciousbee, vision
from ..core.routes import STUDS_PER_TILE, RouteError, walk_to_ramp
from ..game import FREE_SPOTS, GROWN, choose_server, fetch_public_servers
from . import vicpaths
from .base import Task
from .bosses import Fight
from .bugs import swinging

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

NIGHT_SECONDS = 300.0       # it leaves after that (Natro)
VISITS = 3                  # to a field, if we die there before we've found it
REST = 2.0                  # s at the hive before we set out
CHAT_SECONDS = 35.0         # the chat's text is gone after 40 s without a touch
LOOK_TILES = 4.0            # walked between two looks at the chat
LIST_SECONDS = 120.0        # the list of servers is out of date after that
PAGES = 8                   # of 100 servers, to look through in one go
ENOUGH = 10                 # servers of the right size on a page
LOST_SECONDS = 20.0         # no health bar for so long: the fight is in another field
# No other mob comes there: a health bar is the bee's. In Cactus it was a Werewolf's,
# and got counted as a kill (live, Dec 25).
BY_BAR = ("pepper",)
HOME_TRIES = 5              # servers, to find a free hive at the end


class Area(NamedTuple):
    """How Natro searches a field, in tiles from where the route ends."""

    bees: int       # needed to get in
    lanes: int      # there and back again
    across: float
    down: float     # from lane to lane
    right: float    # to the corner where the first lane begins
    up: float


AREAS = {
    "pepper": Area(35, 1, 20, 7, 10, 7),
    "mountain top": Area(25, 2, 17, 5.5, 8.5, 10.5),
    "rose": Area(15, 2, 13, 6, 6.5, 12),
    "cactus": Area(15, 1, 26, 5.5, 13, 3.7),
    "spider": Area(5, 2, 21, 5.7, 10.5, 9.5),
    "clover": Area(0, 2, 22, 5.7, 11, 10),
}
SQUARE = [step for key in "wdsa" for step in ((key, 4), ("wait", 1.0))]


def search_path(area: Area) -> list:
    lane = [("a", area.across), ("s", area.down), ("d", area.across), ("s", area.down)]
    return [("d", area.right), ("w", area.up), *area.lanes * lane, ("a", area.across)]


def pieces(steps: list) -> list:
    """The same walk in short bits, to look in between."""
    bits = []
    for keys, tiles in steps:
        while tiles > LOOK_TILES:
            bits.append((keys, LOOK_TILES))
            tiles -= LOOK_TILES
        bits.append((keys, tiles))
    return bits


def chat_says(frame: np.ndarray) -> str | None:
    """"dead" or "found" if the chat has the sign of it. The chat is in one of
    the upper corners."""
    h, w = frame.shape[:2]
    corners = [(0, 40, w * 7 // 20, h // 2), (w * 13 // 20, 40, w, h // 2)]
    for what in ("dead", "found"):
        if any(pictures.find(frame, f"vicious_{what}{n}", 5, corner)
               for n in (2, 3) for corner in corners):
            return what
    return None


def shift_lock(frame: np.ndarray) -> bool | None:
    """Whether shift lock is on, by its button in the lower left corner. None without
    one: then it's switched off in Roblox's settings."""
    h = frame.shape[0]
    for state, name in ((False, "shift_lock_off"), (True, "shift_lock_on")):
        if pictures.find(frame, name, 40, (0, h - 145, 130, h)):
            return state
    return None


def keep(game: "Game", frame: np.ndarray, name: str) -> None:
    """Save a picture without waiting for it: that can take seconds, and it stings."""
    threading.Thread(target=game._save_debug_frame, args=(frame, name.replace(" ", "_")),
                     daemon=True).start()


class VicHopTask(Task):
    name = "vic hop"
    priority = 10

    def __init__(self) -> None:
        self._servers: list[dict] = []
        self._listed = float("-inf")        # when we got them
        self._cursors = {"Desc": "", "Asc": ""}     # how far we got in the list, from each end
        self._pages = {"Desc": 0, "Asc": 0}
        self._visited: set[str] = set()
        self._chat = float("-inf")          # when we last touched it
        self._found = False                 # it's attacking
        self._announced = False             # and the chat said so
        self._locked = False                # shift lock is on

    def enabled(self, game: "Game") -> bool:
        return game.cfg.vichop.enabled

    def due(self, game: "Game") -> bool:
        return game.state.ready(self.name, game.cfg.vichop.every_minutes * 60)

    def run(self, game: "Game") -> None:
        """One go through ``max_servers`` servers, after a look at the one we're on."""
        self._listed, self._visited = float("-inf"), set()
        self._cursors, self._pages = {"Desc": "", "Asc": ""}, {"Desc": 0, "Asc": 0}
        joined = nights = killed = 0
        start = game.control.now()
        hunting = 0.0
        has_hive = True
        if AREAS["pepper"].bees <= game.cfg.character.hive_bees:
            viciousbee.load()       # downloaded once; a night is too short to wait for that
        for n in range(game.cfg.vichop.max_servers + 1):
            if n:
                if not self.hop(game):
                    continue
                joined, has_hive = joined + 1, False
            if not game.night():
                log.info("Server %d: it's day.", n)
                continue
            nights += 1
            log.info("Server %d: it's night.", n)
            if n:
                has_hive = game.ensure_hive()
                if not has_hive:
                    continue
            began = game.control.now()
            came = self.hunt(game)
            hunting += game.control.now() - began
            log.info("Vicious Bee: %s.", came)
            if came == "killed":
                killed += 1
                game.stats.add("vicious bees")
                game.notify("Vicious Bee defeated", f"Server {n}.", "good", screenshot=True)
        game.status("Vic Hop finished")
        game.notify("Vic Hop finished", f"{joined} servers, {nights} by night, "
                    f"{killed} Vicious Bees defeated.")
        log.info("Vic Hop: %d servers joined, %d by night, %d Vicious Bees defeated.",
                 joined, nights, killed)
        log.info("%.0f s a server, without the hunts.",
                 (game.control.now() - start - hunting) / max(1, joined))
        game.stats.add(self.name if joined else f"{self.name} (failed)")
        self.go_home(game, has_hive)
        game.state.mark(self.name)

    def hop(self, game: "Game") -> bool:
        """Join a server we haven't been on, one with room to spare."""
        if (game.control.now() - self._listed >= LIST_SECONDS
                or choose_server(self._servers, self._visited) is None):
            self.list_servers(game)
        server = choose_server(self._servers, self._visited)
        if server is None:
            log.warning("No server with room that we haven't been on.")
            self._visited.clear()
            game.control.sleep(15)          # the list is only given out so often
            return False
        self._visited.add(server)
        return game.join_server(server, game.cfg.vichop.hop_timeout_seconds)

    def list_servers(self, game: "Game") -> None:
        """Look for servers with a few players and room to spare. It's night for 2.5
        minutes after 10 to 30 of day (wiki), and the emptiest have likely just
        started: by day (live, Dec 25: 0 of 7). Those we want are somewhere in the
        middle of a long list, so go in from both ends, and from where we were."""
        self._listed, self._servers = game.control.now(), []
        for page in range(PAGES):
            order = min(self._cursors, key=lambda o: self._pages[o])
            try:
                servers, self._cursors[order] = fetch_public_servers(
                    order=order, cursor=self._cursors[order])
            except (OSError, ValueError) as exc:
                log.warning("Couldn't get the list of servers: %s", exc)
                break
            self._pages[order] += 1
            self._servers += servers
            good = [s for s in servers if GROWN <= s.get("playing", 0)
                    <= s.get("maxPlayers", 6) - FREE_SPOTS]
            if not self._cursors[order]:
                self._pages[order] = 0      # that was the last page: from the start again
            if len(good) >= ENOUGH:
                # Go on from here next time, not from the other end.
                self._pages[order] = min(self._pages.values()) - 1
                break
            game.control.sleep(1.0)
        log.debug("%d servers listed after %d pages, players: %s", len(self._servers), page + 1,
                  sorted(Counter(s.get("playing", 0) for s in self._servers).items()))

    def go_home(self, game: "Game", has_hive: bool) -> None:
        """Back to the private server; without one, stay if we have a hive here."""
        if game.cfg.reconnect.private_server_link:
            game.rejoin()
            return
        for _ in range(HOME_TRIES):
            if has_hive:
                return
            has_hive = self.hop(game) and game.ensure_hive()
        if not has_hive:
            log.warning("No free hive on %d servers.", HOME_TRIES)

    # ------------------------------------------------------- on one server
    def hunt(self, game: "Game") -> str:
        """"killed", "gone" (someone else did), "not found", "lost" (it attacked,
        but we didn't meet it) or "too long"."""
        self._found = self._announced = False
        self._chat = float("-inf")
        self._end = game.control.now() + NIGHT_SECONDS
        bees = game.cfg.character.hive_bees
        fields = [name for name, area in AREAS.items()
                  if name in game.cfg.vichop.fields and area.bees <= bees]
        dead = False
        # The walk goes through the gate to Pepper, whichever fields we want.
        if AREAS["pepper"].bees <= bees and set(fields) & set(vicpaths.APPROACH):
            try:
                dead, fields = self.hunt_below(game, fields)
            except RouteError as exc:
                log.warning("Can't look from below (%s); walking through the fields.", exc)
        for name in fields:
            if dead or game.control.now() >= self._end:
                break
            dead = self.visit(game, name)
        if dead:
            return "killed" if self._found else "gone"
        if game.control.now() >= self._end:
            return "too long"
        return "lost" if self._found else "not found"

    def visit(self, game: "Game", name: str) -> bool:
        """Natro's way: go there and walk about until it attacks. Whether it's dead."""
        visits = 0
        # Like Natro: once it's found, come back for as long as it's there.
        while (visits < VISITS or self._found) and game.control.now() < self._end:
            visits += 1
            if not game.go_to_field(name, rest=REST):
                break
            came = self.search(game, name, AREAS[name])
            if came != "died":
                return came == "dead"
            log.info("We died in %s.", name)
        return False

    def hunt_below(self, game: "Game", fields: list[str]) -> tuple[bool, list[str]]:
        """Look from below the ground. Whether the bee is dead, and the fields still
        to be walked through: the one where we saw it, if that wasn't the end of it."""
        lock = shift_lock(game.grab())
        if lock is None:
            raise RouteError("no shift lock button; switch it on in Roblox's settings")
        eyes = viciousbee.load()
        if eyes is None:
            raise RouteError("no detector")
        self._locked = lock
        self.lock(game, False)
        game.start_from_hive()
        game.control.sleep(REST)
        start = game.control.now()
        try:
            with game._walking(), game.as_written():
                walk_to_ramp(game.mover, game.cfg.character.walkspeed, game.cfg.reconnect.hive_slot)
                for name, way, after in vicpaths.LOOKS:
                    game.status(f"Looking for the Vicious Bee below {name}")
                    self.follow(game, way)
                    seen, says = self.look_below(game, eyes, name) if name in fields else (False, None)
                    if says == "dead":
                        return True, []
                    self.follow(game, after)
                    if seen:
                        break
                else:
                    log.info("Nothing below any field, after %.0f s.", game.control.now() - start)
                    return False, []
                log.info("The Vicious Bee is in %s, seen after %.0f s.", name, game.control.now() - start)
                self.follow(game, vicpaths.APPROACH[name])
        finally:
            self.lock(game, False)
        says = chat_says(frame := self.look(game))
        keep(game, frame, f"vicious_{says}_{name}")
        self._announced = says == "found"
        self._found = self._announced or (name in BY_BAR and self.bar(frame))
        dead = says == "dead" or (self._found and self.fight(game, name) == "dead")
        return dead, [name]

    @staticmethod
    def bar(frame: np.ndarray) -> bool:
        return any(mobs.is_mobs(frame, bar) for bar in mobs.health_bars(frame))

    def look_below(self, game: "Game", eyes: viciousbee.Detector, name: str) -> tuple[bool, str | None]:
        """Whether the bee shows, and what the chat says."""
        best = 0.0
        for _ in range(2):
            game.control.sleep(0.2)             # for the camera to get there
            frame = self.look(game)
            best = max(best, eyes.score(frame))
        log.info("Below %s: %.2f sure it's there.", name, best)
        keep(game, frame, f"vicious_below_{name}")
        return best >= viciousbee.SURE, chat_says(frame)

    def follow(self, game: "Game", steps: list) -> None:
        """Walk a path of :mod:`vicpaths`, with Fuzzy Macro's timing."""
        inp, sleep = game.inp, game.control.sleep

        def press(key: str, hold: float = 0.02, rest: float = 0.03) -> None:
            inp.key_down(key)
            sleep(hold)
            inp.key_up(key)
            sleep(rest)

        for what, much in steps:
            if what == "sleep":
                sleep(much)
            elif what == "jump":
                press("space", 0.05, much)
            elif what in ("glide", "glide now"):
                press("space", 0.05, 0.05 if what == "glide now" else 0.3)
                press("space", 0.05, much)
            elif what.startswith("hold "):
                press(what[5:], much, 0.0)
            elif what == "lock":
                self.lock(game, much)
            elif what == "drag":
                inp.move_mouse(*game.screen.rect.center)
                inp.drag_camera(*much)
            elif what == "cannon":
                if not vision.cannon_prompt_visible(game.grab_prompt()):
                    log.info("Not at the cannon; going there from the hive.")
                    self.lock(game, False)
                    game.reset_character()
                    walk_to_ramp(game.mover, game.cfg.character.walkspeed, game.cfg.reconnect.hive_slot)
                    game.go_to_cannon()
                    self.lock(game, True)
                    self.follow(game, [(",", 2)])
                press("e", 0.07, much)
            elif set(what) <= set("wasd"):
                # Fuzzy Macro lets go an eighth of a stud early.
                game.mover.hold(list(what), (much * STUDS_PER_TILE - 0.125) / game.cfg.character.walkspeed)
            else:
                for _ in range(much):
                    press(what)

    def lock(self, game: "Game", on: bool) -> None:
        """Shift lock on or off: with it on we face, and glide, where the camera looks."""
        if self._locked == on:
            return
        if on:      # else the camera swings when Roblox puts the mouse there
            game.inp.move_mouse(*game.screen.rect.center)
        game.inp.press("shift")
        self._locked = on
        if not on:
            game.control.sleep(0.3)
            return
        game.control.sleep(0.1)
        if shift_lock(game.grab()) is False:
            self._locked = False
            raise RouteError("shift lock doesn't go on")

    def search(self, game: "Game", name: str, area: Area) -> str | None:
        """"dead" (the bee), "died" (we did), or None if it isn't here."""
        if self._found:
            return self.fight(game, name)
        noted = False
        game.status(f"Searching for the Vicious Bee in {name}")
        with swinging(game):
            for step in [("wait", 0.0), *pieces(search_path(area))]:
                game.walk_steps([step])
                frame = self.look(game)
                if says := chat_says(frame):
                    self._found = self._announced = says == "found"
                    keep(game, frame, f"vicious_{says}_{name}")
                    break
                if mobs.news(frame, "died"):
                    return "died"
                # In case the chat is closed or looks different here.
                if not noted and self.bar(frame):
                    noted = True
                    log.info("A health bar in %s, but nothing in the chat.", name)
                    keep(game, frame, f"bar_without_chat_{name}")
                    if name in BY_BAR:
                        self._found = True
                        break
            else:
                return None
        return self.fight(game, name) if self._found else "dead"

    def fight(self, game: "Game", name: str) -> str | None:
        """Around in a square, a second in each corner. Unlike Natro's this ends
        when no health bar shows for a while: the chat also tells of a bee that
        attacks someone in another field, and stays there after it. If the chat
        never told us, that's also how we know it's dead."""
        game.status(f"Fighting the Vicious Bee in {name}")
        fight = Fight(game, gone=None, planters=True)
        with swinging(game):
            while game.control.now() < self._end:
                for step in SQUARE:
                    game.walk_steps([step])
                    frame = self.look(game)
                    says = chat_says(frame)
                    self._announced |= says is not None
                    if says == "dead":
                        return "dead"
                    if fight.look(frame) == "died":
                        return "died"
                if fight.unseen >= LOST_SECONDS:
                    if fight.seen is not None and not self._announced:
                        return "dead"
                    log.info("No health bar in %s: it isn't here.", name)
                    return None
        return None

    def look(self, game: "Game") -> np.ndarray:
        """The screen, with the chat's text still showing (Natro's nm_OpenChat)."""
        if game.control.now() - self._chat >= CHAT_SECONDS:
            game.inp.press("/")
            game.control.sleep(0.1)
            game.inp.press("enter")
            game.control.sleep(0.1)
            self._chat = game.control.now()
        return game.grab()
