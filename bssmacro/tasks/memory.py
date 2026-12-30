"""Memory match: go to the board and play it to the end.

Ported from Natro Macro's nm_MemoryMatch and nm_SolveMemoryMatch (GPL-3.0) by
OfficerAC. Each turn shows two tiles and a pair is won. So remember every tile
seen, take the pairs we know, and otherwise turn over ones we haven't seen.

Which prizes to go for is chosen as in Revolution Macro: some never, on each board
perhaps only a few, and some before the others when there's more than one pair to take.
"""

from __future__ import annotations

import logging
import random
from collections.abc import Iterable
from typing import TYPE_CHECKING

import numpy as np

from .. import beesmas, constants, menus
from ..core import pictures
from .stops import TimedRouteTask, press_e

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

WIDE = {"extreme", "winter"}        # five tiles across instead of four
TILE = 80                           # pixels from one tile to the next
MOST_TURNS = 14                     # you get 3 or 5, and one more for some badges
OPEN_SECONDS = 10.0
SHOW_SECONDS = 3.0                  # for a tile to turn over
SAME = 10                           # how far two looks at one item may differ
ITEM = 15                           # how far off an item's picture may be, on average
GOLD, BACK = (235, 200, 76), (177, 128, 62)     # the board, and a tile face down
INSIDE = (159, 115, 56)             # behind the item on a turned tile
PICTURES = {f"MM{item}{n}": item for item in constants.MEMORY_ITEMS.values() for n in (1, 2)}


def _plain(area: np.ndarray, colour: tuple[int, int, int], off: int = 12) -> bool:
    return bool(area.size and (np.abs(area[..., :3].astype(int) - colour) <= off).all())


def _items(names: Iterable[str]) -> set[str]:
    """The pictures' names for ours; "?" is a prize we have no picture of."""
    return {"?" if n.lower() == constants.MEMORY_OTHER else constants.MEMORY_ITEMS[n.lower()]
            for n in names}


class Board:
    def __init__(self, game: "Game", wide: bool, skip: Iterable[str] = (),
                 rng: random.Random | None = None, only: Iterable[str] = (),
                 first: Iterable[str] = ()):
        self.game = game
        self.rng = rng or random.Random()
        self.skip, self.only, self.first = _items(skip), _items(only), _items(first)
        r = game.screen.rect
        self.mx, self.my = r.width // 2, r.height // 2
        self.left = 40 if wide else 0
        self.tiles = [(self.mx - 200 + TILE * col - self.left, self.my - 200 + TILE * row)
                      for col in range(1, 6 if wide else 5) for row in range(1, 5)]
        self.seen: dict[int, np.ndarray] = {}
        self.items: dict[int, str] = {}
        self.unwanted: set[int] = set()
        self.won: set[int] = set()
        self.unsure: tuple[int, int] | None = None      # won last turn, by the looks of it
        self.no_pair: set[frozenset[int]] = set()       # looked like one and wasn't
        self.two_left = False

    # ------------------------------------------------------------- reading
    def _title(self, frame: np.ndarray) -> bool:
        region = (self.mx - 250, self.my - 210, self.mx + 250, self.my - 160)
        return any(pictures.alike(frame, name, region) for name in ("MMTitle", "MMTitleWide"))

    def _face_down(self, frame: np.ndarray, i: int) -> bool:
        """The plain back of a tile, with the board showing past its corner."""
        x, y = self.tiles[i]
        return (_plain(frame[y - 20:y + 20, x - 20:x + 20], BACK)
                and _plain(frame[y + 39:y + 42, x + 39:x + 42], GOLD))

    def is_open(self, frame: np.ndarray) -> bool:
        return self._title(frame) or sum(
            self._face_down(frame, i) for i in range(len(self.tiles))) >= 4

    def _shown(self, frame: np.ndarray, i: int) -> bool:
        """A tile that is turned over, with its item on it already."""
        x, y = self.tiles[i]
        return (pictures.alike(frame, "MMBorder", (x - 35, y - 20, x - 27, y)) is not None
                and not _plain(frame[y - 10:y + 10, x - 10:x + 10], INSIDE))

    def _chances_left(self, number: int) -> bool:
        x, y = self.mx - 275 - self.left, self.my - 146
        return pictures.alike(self.game.grab(), f"Chances{number}",
                              (x, y, x + 100, y + 100)) is not None

    def _last_chance(self) -> bool:
        """"1" is in "10" too, so it only counts after a turn that had two left."""
        if not self.two_left:
            return False
        end = self.game.control.now() + 10
        while self.game.control.now() < end:
            if self._chances_left(1):
                return True
            self.game.control.sleep(0.05)
        return False

    # ------------------------------------------------------------- choosing
    def _wanted(self, item: str) -> bool:
        """What we can't name may be the rarest of all, so that's always wanted."""
        return item == "?" or (item not in self.skip and (not self.only or item in self.only))

    def _alike(self, i: int, j: int) -> bool:
        """By name too: one item can be drawn a bit differently on two tiles (live,
        Dec 25: Enzymes x3 twice, and the pair was left lying)."""
        if i not in self.seen or j not in self.seen or frozenset((i, j)) in self.no_pair:
            return False
        return (self.items[i] == self.items[j] != "?"
                or pictures.same(self.seen[i], self.seen[j], SAME))

    def _match(self, i: int, unwanted_too: bool = False) -> int | None:
        """A tile we know has the same as tile ``i``."""
        for j in self.seen:
            if j != i and j not in self.won and (unwanted_too or j not in self.unwanted) \
                    and self._alike(i, j):
                return j
        return None

    def _check_last_pair(self) -> None:
        """A pair stays turned over. By the end of the next turn, others are back."""
        if self.unsure:
            frame = self.game.grab()
            if any(self._face_down(frame, i) for i in self.unsure):
                log.debug("Tiles %d and %d weren't a pair.", *(i + 1 for i in self.unsure))
                self.won -= set(self.unsure)
                self.no_pair.add(frozenset(self.unsure))
        self.unsure = None

    def _known_pair(self, unwanted_too: bool = False) -> tuple[int, int] | None:
        for i in sorted(self.seen, key=lambda i: self.items[i] not in self.first):
            if i not in self.won and (unwanted_too or i not in self.unwanted):
                j = self._match(i, unwanted_too)
                if j is not None:
                    return i, j
        return None

    def _fresh(self, but: int | None = None) -> int | None:
        """One we haven't seen; failing that, any that is still in the game."""
        left = [i for i in range(len(self.tiles)) if i not in self.won and i != but]
        new = [i for i in left if i not in self.seen]
        return self.rng.choice(new or left) if left else None

    # -------------------------------------------------------------- playing
    def _still(self, i: int) -> np.ndarray:
        """The item on a tile, once it has stopped growing."""
        x, y = self.tiles[i]
        look = None
        for _ in range(8):
            before = look
            look = self.game.grab()[y - 25:y + 25, x - 25:x + 25].copy()
            if before is not None and (np.abs(look.astype(int) - before) <= SAME).all():
                break
            self.game.control.sleep(0.1)
        return look

    def _turn_over(self, i: int) -> bool:
        """Click a tile, wait until it shows what it has, and remember that."""
        game, (x, y) = self.game, self.tiles[i]
        r = game.screen.rect
        for _ in range(2):
            game.inp.move_mouse(r.left + x, r.top + y)
            game.control.sleep(0.4)
            game.inp.mouse_down()
            game.control.sleep(0.1)
            game.inp.mouse_up()
            game.control.sleep(0.1)
            game.inp.move_mouse(r.left + self.mx, r.top + self.my - 190)
            game.control.sleep(0.3)
            end = game.control.now() + SHOW_SECONDS
            while game.control.now() < end:
                if self._shown(game.grab(), i):
                    game.control.sleep(0.3)
                    look = self._still(i)
                    self.seen[i] = look
                    self.items[i] = PICTURES.get(pictures.most_like(look, PICTURES, ITEM), "?")
                    if not self._wanted(self.items[i]):
                        self.unwanted.add(i)
                    return True
                game.control.sleep(0.05)
        return False

    def play(self) -> int | None:
        """Play until the turns are up. The pairs won, or None if no board opened."""
        game = self.game
        end = game.control.now() + OPEN_SECONDS
        while not self.is_open(game.grab()):
            if game.control.now() >= end:
                return None
            game.control.sleep(0.2)
        for turn in range(1, MOST_TURNS + 1):
            last = self._last_chance()
            if turn > 1 and not self.is_open(game.grab()):
                break
            pair = self._known_pair()
            if pair is None and len(self.seen) == len(self.tiles):
                pair = self._known_pair(unwanted_too=True)
            first = pair[0] if pair else self._fresh()
            if first is None:
                break
            shown = self._turn_over(first)
            self.two_left = self._chances_left(2)
            if pair:
                second = pair[1]
            else:
                second = self._match(first, last) if last or first not in self.unwanted else None
                if second is None:
                    second = self._fresh(but=first)
            if second is None:
                break
            shown = self._turn_over(second) and shown
            self._check_last_pair()
            if shown and self._alike(first, second):
                self.won |= {first, second}
                self.unsure = first, second
            log.debug("Memory match turn %d: tile %d (%s) and tile %d (%s)%s.", turn,
                      first + 1, self.items.get(first, "not seen"), second + 1,
                      self.items.get(second, "not seen"),
                      ", a pair" if second in self.won else "")
            if last or len(self.won) == len(self.tiles):
                break
        game.park_mouse()
        game.control.sleep(1.2)
        end = game.control.now() + 12.5
        while self.is_open(game.grab()) and game.control.now() < end:
            game.control.sleep(0.25)
        return len(self.won) // 2


class MemoryMatchTask(TimedRouteTask):
    kind = "memory"
    priority = 34
    cooldowns = constants.MEMORY_COOLDOWNS

    def __init__(self, item: str):
        super().__init__(item)
        self.name = f"{item} memory match"

    def wanted(self, game: "Game") -> bool:
        c = game.cfg.collect
        if self.item != "winter":
            return c.memory_match.get(self.item, False)
        self.interrupts_gather = c.beesmas_interrupt
        return beesmas.wanted(game, self.name)

    def use(self, game: "Game") -> bool:
        press_e(game, 1.5)
        c = game.cfg.collect
        board = Board(game, self.item in WIDE, c.memory_skip, first=c.memory_first,
                      only=getattr(c, f"memory_{self.item}"))
        pairs = board.play()
        if pairs is None:
            log.warning("Pressed E at the %s, but no board opened.", self.name)
            game._save_debug_frame(game.grab(), "memory_match")
        else:
            log.info("Played the %s: %d pairs in %d tiles seen. Won: %s.", self.name, pairs,
                     len(board.seen),
                     ", ".join(sorted({board.items[i] for i in board.won})) or "nothing")
            game.stats.add("memory match pairs", pairs)
        menus.close_windows(game)
        return pairs is not None        # a board without a pair is played too
