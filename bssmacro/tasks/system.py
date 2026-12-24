"""Housekeeping tasks: reconnecting, converting and hotbar buffs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Task

if TYPE_CHECKING:
    from ..game import Game


class ReconnectTask(Task):
    """Rejoin when Roblox shows 'Disconnected', on a restart schedule, and as
    long as we have no hive: Natro too goes from server to server until it has
    claimed one. Live (Dec 24) a round without a hive missed the cannon and the
    field for ten minutes."""

    name = "reconnect"
    priority = 0
    interrupts_gather = True

    def __init__(self):
        self._last_check = float("-inf")

    def enabled(self, game: "Game") -> bool:
        return game.cfg.reconnect.enabled

    def _restart_due(self, game: "Game") -> bool:
        hours = game.cfg.reconnect.scheduled_restart_hours
        return hours > 0 and game.state.since("restart") >= hours * 3600

    def due(self, game: "Game") -> bool:
        if self._restart_due(game) or not game.has_hive:
            return True
        now = game.control.now()
        if now - self._last_check < game.cfg.reconnect.check_seconds:
            return False
        self._last_check = now
        located = game.screen.locate()
        return (not located) or game.disconnected()

    def run(self, game: "Game") -> None:
        reason = ("scheduled restart" if self._restart_due(game)
                  else "disconnect" if game.has_hive else "no free hive on this server")
        game.notify("Rejoining", f"Reason: {reason}", "warn", screenshot=True,
                    ping=game.cfg.discord.critical_pings and reason == "disconnect")
        for attempt in range(1, 6):
            if game.rejoin():
                game.state.mark("restart")
                game.notify("Rejoined", f"Back in game after {attempt} attempt(s).",
                            "good")
                return
            game.control.sleep(min(60, 10 * attempt))
        game.notify("Could not rejoin", "Gave up after 5 attempts.", "bad",
                    screenshot=True, ping=game.cfg.discord.critical_pings)
        game.state.mark("restart")


def convert_due(game: "Game", backpack: int | None, minutes_since: float) -> bool:
    """Revolution-style convert rules (also used inside gather trips).

    * Always convert at or above ``max_backpack``.
    * Never convert by time before ``min_minutes``.
    * After ``max_minutes``, convert if the backpack is above ``min_backpack``.
    """
    c = game.cfg.convert
    if backpack is None:
        # Can't read the meter: fall back to time only.
        return c.max_minutes > 0 and minutes_since >= c.max_minutes
    if backpack >= c.max_backpack:
        return True
    if minutes_since < c.min_minutes:
        return False
    if c.max_minutes > 0 and minutes_since >= c.max_minutes:
        return backpack >= c.min_backpack
    return False


class ConvertTask(Task):
    """Convert between non-gather tasks if the bag filled up some other way."""

    name = "convert"
    priority = 5

    def due(self, game: "Game") -> bool:
        # Only for a bag that is really full; trips handle the normal rules.
        pct = game.backpack()
        return pct is not None and pct >= game.cfg.convert.max_backpack

    def run(self, game: "Game") -> None:
        game.reset_character()
        game.convert()


class HotbarTask(Task):
    """Use hotbar items on a timer, even when not gathering."""

    priority = 8

    def __init__(self, index: int):
        self.index = index
        self.name = f"hotbar {index}"

    def _slot(self, game: "Game"):
        return game.cfg.hotbar[self.index]

    def enabled(self, game: "Game") -> bool:
        s = self._slot(game)
        return s.enabled and not s.only_while_gathering

    def due(self, game: "Game") -> bool:
        s = self._slot(game)
        return game.state.ready(f"hotbar:{s.slot}", s.every_seconds)

    def run(self, game: "Game") -> None:
        use_hotbar(game, self._slot(game))


def use_hotbar(game: "Game", slot) -> None:
    game.inp.press(str(slot.slot))
    game.state.mark(f"hotbar:{slot.slot}")
    game.stats.add(f"used {slot.name or 'slot ' + str(slot.slot)}")


def use_due_gather_buffs(game: "Game") -> None:
    """Press every in-field hotbar buff whose timer is up."""
    for slot in game.cfg.hotbar:
        if slot.enabled and slot.only_while_gathering and \
                game.state.ready(f"hotbar:{slot.slot}", slot.every_seconds):
            use_hotbar(game, slot)
