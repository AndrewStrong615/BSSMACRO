"""Machines with a window of their own: blender, wind shrine, sticker printer
and sticker stack. They use up items, so each does only what's filled in.

Ported from Natro Macro (GPL-3.0): nm_Blender, nm_shrine, nm_StickerPrinter
and nm_StickerStack. The numbers are pixels from the window's middle and from a
share of its height, as Roblox lays these windows out at 100% display scale.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .. import constants, menus
from ..core import pictures
from .stops import TimedRouteTask, press_e

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

MOST_ITEMS = 60         # presses of "next" before we give up on finding an item


class ItemsTask(TimedRouteTask):
    """Works through a list of items from the settings, one per visit."""

    kind = "collect"
    items: dict[str, str] = {}

    def __init__(self, item: str):
        super().__init__(item)
        self.ran_out: set[str] = set()      # until the macro is started again

    def slots(self, game: "Game") -> list:
        raise NotImplementedError

    def _count_key(self, i: int, slot) -> str:
        """Changing a slot starts its count again."""
        return f"{self.key}:{i}:{slot.item}:{slot.amount}:{slot.repeat}"

    def to_do(self, game: "Game") -> list[tuple[int, object]]:
        """The slots with something left to do, the next one first."""
        slots = self.slots(game)
        start = int(game.state.data.get(f"{self.key}:next", 0))
        out = []
        for n in range(len(slots)):
            i = (start + n) % len(slots)
            slot = slots[i]
            done = game.state.data.get(self._count_key(i, slot), 0)
            if slot.item in self.items and slot.item not in self.ran_out \
                    and (slot.repeat == 0 or done < slot.repeat):
                out.append((i, slot))
        return out

    def wanted(self, game: "Game") -> bool:
        return bool(self.to_do(game))

    def _next(self, game: "Game") -> None:
        """Click the arrow to the next item."""
        raise NotImplementedError

    def _which(self, game: "Game") -> list[str]:
        """The items whose picture shows; one, if all is well."""
        raise NotImplementedError

    def look(self, game: "Game") -> None:
        """Leaf through every item once: do we know each by its picture?"""
        known = set()
        for n in range(len(self.items) + 4):
            shows = self._which(game)
            known.update(shows)
            log.info("The %s's item %d looks like: %s.", self.item, n + 1,
                     ", ".join(shows) or "nothing we know")
            frame = game.grab()
            h, w = frame.shape[:2]
            game._save_debug_frame(frame[h // 2 - 300:h // 2 + 300, w // 2 - 350:w // 2 + 350],
                                   f"look_{self.item}_{n + 1:02d}")
            self._next(game)
            game.control.sleep(0.4)
        log.info("The %s: %d of %d items known by their picture. Not seen: %s.", self.item,
                 len(known), len(self.items), ", ".join(sorted(set(self.items) - known)) or "none")

    def did(self, game: "Game", i: int, slot) -> None:
        key = self._count_key(i, slot)
        game.state.data[key] = game.state.data.get(key, 0) + 1
        game.state.data[f"{self.key}:next"] = i + 1
        game.state.save()


class BlenderTask(ItemsTask):
    items = constants.BLENDER_ITEMS
    IN_USE_AGAIN = 10 * 60
    FAILED_AGAIN = 20 * 60

    def __init__(self):
        super().__init__("blender")

    def slots(self, game: "Game") -> list:
        return game.cfg.collect.blender

    def cooldown(self, game: "Game") -> float:
        return game.state.data.get("blender seconds", 0)

    @staticmethod
    def _at(game: "Game", x: float, y: float) -> tuple[int, int]:
        r = game.screen.rect
        return r.width // 2 + x, int(0.48 * r.height) + y

    def _see(self, game: "Game", name: str, variation: int = 2, order: int = 1,
             size: tuple[int, int] = (550, 400)) -> bool:
        x, y = self._at(game, -275, -220)
        return pictures.find(game.grab(), name, variation,
                             (x, y, x + size[0], y + size[1]), order) is not None

    def _retry_in(self, game: "Game", seconds: int) -> bool:
        game.state.data["blender seconds"] = seconds
        game.state.mark(self.key)
        return False

    def use(self, game: "Game") -> bool:
        try:
            return self._blend(game)
        finally:
            menus.close_windows(game)

    def _blend(self, game: "Game") -> bool:
        press_e(game)
        if self._see(game, "CancelCraft", order=7):
            menus.click(game, *self._at(game, 230, 130))
            game.control.sleep(0.3)
        if self._see(game, "EndCraftR", 3):
            log.info("The blender is still busy.")
            return self._retry_in(game, self.IN_USE_AGAIN)
        if self._see(game, "EndCraftG", 4):         # done: this hands it over
            menus.click(game, *self._at(game, -120, 120))
        game.control.sleep(0.8)
        for i, slot in self.to_do(game):
            if not self._find(game, slot.item):
                log.warning("Couldn't find %s in the blender.", slot.item)
                continue
            game.control.sleep(0.2)
            if self._see(game, "NoItems"):
                log.warning("Not enough in the bag to blend %s; leaving it until the "
                            "macro is started again.", slot.item)
                self.ran_out.add(slot.item)
                continue
            menus.click(game, *self._at(game, 0, 130))
            game.control.sleep(0.15)
            if slot.amount > 1:
                menus.click(game, *self._at(game, -60, 140), times=slot.amount - 1)
            game.control.sleep(0.2)
            menus.click(game, *self._at(game, 70, 130))
            game.control.sleep(0.6)
            if not self._see(game, "EndCraftR", 3):
                log.warning("Told the blender to make %d %s, but it isn't working on it.",
                            slot.amount, slot.item)
                return self._retry_in(game, self.FAILED_AGAIN)
            log.info("Blending %d %s.", slot.amount, slot.item)
            self.did(game, i, slot)
            game.state.data["blender seconds"] = slot.amount * constants.BLENDER_SECONDS_EACH
            game.state.mark(self.key)
            return True
        return self._retry_in(game, self.FAILED_AGAIN)

    def _next(self, game: "Game") -> None:
        menus.click(game, *self._at(game, 230, 110))

    def _shows(self, game: "Game", item: str) -> bool:
        return self._see(game, f"blender_{self.items[item]}", order=4, size=(170, 245))

    def _which(self, game: "Game") -> list[str]:
        return [item for item in self.items if self._shows(game, item)]

    def look(self, game: "Game") -> None:
        for name in ("CancelCraft", "EndCraftR", "EndCraftG"):
            if self._see(game, name, 4):
                log.info("The blender shows %s, so there's nothing to leaf through.", name)
                return
        super().look(game)

    def _find(self, game: "Game", item: str) -> bool:
        for _ in range(MOST_ITEMS):
            if self._shows(game, item):
                return True
            self._next(game)
            game.control.sleep(0.15)
        return False


# What the wind shrine gives lands around it (nm_shrine).
SHRINE_LOOT = [
    ("wd", 7), ("w", 10), ("wd", 10), ("s", 7), ("d", 2), ("s", 3.75), ("a", 3),
    *4 * [("a", 5), ("s", 1.5), ("d", 5), ("s", 1.5)],
    *2 * [("a", 15), ("w", 1), ("d", 15), ("w", 1)], ("a", 15),
    *4 * [("w", 1.5), ("d", 5), ("w", 1.5), ("a", 5)],
]


class WindShrineTask(ItemsTask):
    items = constants.SHRINE_ITEMS
    cooldowns = {"wind shrine": constants.SHRINE_COOLDOWN}

    def __init__(self):
        super().__init__("wind shrine")

    def slots(self, game: "Game") -> list:
        return game.cfg.collect.wind_shrine

    @staticmethod
    def _at(game: "Game", x: float, y: float) -> tuple[int, int]:
        r = game.screen.rect
        return int(0.515 * r.width) + x, int(0.535 * r.height) + y

    def use(self, game: "Game") -> bool:
        i, slot = self.to_do(game)[0]
        press_e(game, 2.0)
        self._ask(game)
        if not self._find(game, slot.item):
            log.warning("Couldn't find %s at the wind shrine.", slot.item)
            menus.close_windows(game)
            return False
        game.control.sleep(0.2)
        if slot.amount > 1:
            menus.click(game, *self._at(game, 157, 40), times=slot.amount - 1, gap=0.035)
        game.control.sleep(0.3)
        menus.click(game, *self._at(game, -72, 116))
        game.control.sleep(2.0)
        thanked = menus.talk(game) > 0
        if thanked:
            log.info("Donated %d %s to the wind shrine.", slot.amount, slot.item)
            self.did(game, i, slot)
            game.control.sleep(0.5)
            game.walk_steps(SHRINE_LOOT)
        else:
            log.warning("Offered %d %s to the wind shrine, but it said nothing.",
                        slot.amount, slot.item)
        menus.close_windows(game)
        return thanked

    @staticmethod
    def _ask(game: "Game") -> None:
        r = game.screen.rect
        menus.click(game, r.width // 2, int(0.74 * r.height) - 5)      # "I'd like to donate"
        game.control.sleep(0.3)

    def _next(self, game: "Game") -> None:
        menus.click(game, *self._at(game, 157, -45))

    def _shows(self, frame, game: "Game", item: str) -> bool:
        x, y = self._at(game, -250, -100)
        return pictures.find(frame, f"shrine_{self.items[item]}", 2,
                             (x, y, x + 500, y + 300), order=4) is not None

    def _which(self, game: "Game") -> list[str]:
        frame = game.grab()
        return [item for item in self.items if self._shows(frame, game, item)]

    def look(self, game: "Game") -> None:
        self._ask(game)
        super().look(game)

    def _find(self, game: "Game", item: str) -> bool:
        for _ in range(MOST_ITEMS):
            game.control.sleep(0.15)
            if self._shows(game.grab(), game, item):
                return True
            self._next(game)
            game.control.sleep(0.1)
        return False


class StickerTask(TimedRouteTask):
    """The two sticker machines; E opens their window and closes it."""

    kind = "collect"
    PRINT_SECONDS = 8

    def __init__(self, item: str):
        super().__init__(item)
        self.empty = False              # until the macro is started again

    @staticmethod
    def _at(game: "Game", x: float, y: float) -> tuple[int, int]:
        r = game.screen.rect
        return r.width // 2 + x, 4 * r.height // 10 + y

    def _close(self, game: "Game") -> None:
        game.control.sleep(0.5)
        menus.close_windows(game)

    def _nothing_left(self, game: "Game", what: str) -> bool:
        log.warning("No %s left for the %s; leaving it until the macro is started again.",
                    what, self.item)
        self.empty = True
        self._close(game)
        return False


class StickerPrinterTask(StickerTask):
    cooldowns = {"sticker printer": constants.STICKER_PRINTER_COOLDOWN}
    EGG_X = dict(zip(constants.PRINTER_EGGS, (-95, -40, 15, 70, 125)))

    def __init__(self):
        super().__init__("sticker printer")

    def wanted(self, game: "Game") -> bool:
        return game.cfg.collect.sticker_printer in self.EGG_X and not self.empty

    def look(self, game: "Game") -> None:
        """Choose each egg; only the button below would use one."""
        log.info("The sticker printer is %son cooldown.",
                 "" if self._button(game, "stickerprinterCD") else "not ")
        for egg, x in self.EGG_X.items():
            menus.click(game, *self._at(game, x, -20), settle=0.2)
            game.control.sleep(0.4)
            log.info("With a %s egg chosen it %s.", egg, "can print"
                     if self._button(game, "stickerprinterConfirm") else "can't print")
            game._save_debug_frame(game.grab(), f"look_{self.item}_{egg}")

    def _button(self, game: "Game", name: str) -> bool:
        x, y = self._at(game, 150, 160)
        return pictures.find(game.grab(), name, 10, (x, y, x + 100, y + 60)) is not None

    def use(self, game: "Game") -> bool:
        egg = game.cfg.collect.sticker_printer
        press_e(game, 1.0)
        if self._button(game, "stickerprinterCD"):
            log.info("The sticker printer is on cooldown.")
            self._close(game)
            return False
        menus.click(game, *self._at(game, self.EGG_X[egg], -20), settle=0.2)
        game.control.sleep(0.3)
        if not self._button(game, "stickerprinterConfirm"):
            return self._nothing_left(game, f"{egg} eggs")
        menus.click(game, *self._at(game, 225, 195), settle=0.2)
        printed = menus.yes_to_all(game) > 0
        game.control.sleep(self.PRINT_SECONDS if printed else 0)
        self._close(game)
        return printed


class StickerStackTask(StickerTask):
    """Adds a sticker or a ticket each time the stack's boost is about to end."""

    priority = 21
    STICKERS = ("stickernormal", "stickernormalalt")    # no skins, no vouchers
    USUAL_SECONDS = 15 * 60

    def __init__(self):
        super().__init__("sticker stack")

    def wanted(self, game: "Game") -> bool:
        return game.cfg.collect.sticker_stack != "off" and not self.empty

    def cooldown(self, game: "Game") -> float:
        return game.state.data.get("sticker stack seconds", self.USUAL_SECONDS)

    def boost_seconds(self, frame) -> int | None:
        """The time in "(15:00)": what one more sticker makes the boost last."""
        h, w = frame.shape[:2]
        x, y = w // 2 - 275, 4 * h // 10
        end = pictures.find(frame, "digit_close", 20, (x + 275, y, x + 550, y + 45))
        if end is None:
            return None
        digits = {}
        for n in range(10):
            for at in pictures.find_all(frame, f"digit_{n}", 20,
                                        (end[0] - 60, y, end[0], y + 45)):
                digits.setdefault(at[0], str(n))
        text = "".join(digits[k] for k in sorted(digits))
        if len(text) != 4 or text[3] != "0":
            return None
        return 60 * int(text[:2]) + int(text[2:])

    def _sticker(self, game: "Game", frame) -> tuple[int, int] | None:
        x, y = self._at(game, -275, 0)
        for name in self.STICKERS:
            at = pictures.find(frame, name, 25, (x, y, x + 275, y + 220))
            if at:
                return at
        return None

    def look(self, game: "Game") -> None:
        frame = game.grab()
        log.info("The sticker stack's boost reads %s seconds; a plain sticker is at %s.",
                 self.boost_seconds(frame), self._sticker(game, frame))

    def use(self, game: "Game") -> bool:
        mode = game.cfg.collect.sticker_stack
        press_e(game, 1.0)
        frame = game.grab()
        seconds = self.boost_seconds(frame)
        if seconds is None:
            log.info("Couldn't read how long the sticker stack's boost lasts.")
        at = self._sticker(game, frame) if mode in ("stickers", "both") else None
        if at:
            menus.click(game, at[0] + 26, at[1] - 10)
        elif mode in ("tickets", "both"):
            menus.click(game, *self._at(game, 105, -78))
        else:
            return self._nothing_left(game, "stickers")
        most = 4
        asked = menus.yes_to_all(game, most=most)
        if not asked:
            return self._nothing_left(game, "stickers" if at else "tickets")
        if asked >= most and menus.question(game.grab(), "yes"):
            log.warning("The sticker stack kept asking, so that wasn't a plain sticker; said no.")
            self._close(game)
            return False
        game.state.data["sticker stack seconds"] = (seconds or self.USUAL_SECONDS) \
            + (10 if at else 0)
        game.state.mark(self.key)
        game.control.sleep(2.0)
        self._close(game)
        return True
