"""Housekeeping tasks: reconnecting, converting and hotbar buffs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Task

if TYPE_CHECKING:
    from ..game import Game


class ReconnectTask(Task):
    """Rejoin when Roblox shows 'Disconnected', and on a restart schedule."""

    name = "reconnect"
    priority = 0
    interrupts_gather = True

    def __init__(self):
        self._last_check = float("-inf")
        self._started: float | None = None      # by the state's clock
        self._gave_up = False                   # the last time, so that was told

    def enabled(self, game: "Game") -> bool:
        return game.cfg.reconnect.enabled

    def _restart_due(self, game: "Game") -> bool:
        """So many hours after the last one, or after Start."""
        if self._started is None:
            self._started = game.state.clock()
        hours = game.cfg.reconnect.scheduled_restart_hours
        since = min(game.state.since("restart"), game.state.clock() - self._started)
        return hours > 0 and since >= hours * 3600

    def due(self, game: "Game") -> bool:
        if self._restart_due(game):
            return True
        now = game.control.now()
        if not game.gone and now - self._last_check < game.cfg.reconnect.check_seconds:
            return False
        self._last_check, game.gone = now, False
        located = game.screen.locate()
        return (not located) or game.disconnected()

    def run(self, game: "Game") -> None:
        reason = "scheduled restart" if self._restart_due(game) else "disconnect"
        game.notify("Rejoining", f"Reason: {reason}", "warn", screenshot=True,
                    ping="disconnect" if reason == "disconnect" and not self._gave_up else "")
        for attempt in range(1, 6):
            if game.rejoin():
                game.state.mark("restart")
                self._gave_up = False
                game.notify("Rejoined", f"Back in game after {attempt} attempt(s).",
                            "good")
                return
            game.control.sleep(min(60, 10 * attempt))
        game.notify("Could not rejoin", "5 attempts failed; it keeps trying.", "bad",
                    screenshot=True, ping="" if self._gave_up else "failed rejoin")
        self._gave_up = True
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
        game.start_from_hive()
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
        return s.enabled and s.when == "any time"

    def due(self, game: "Game") -> bool:
        s = self._slot(game)
        return game.state.ready(f"hotbar:{s.slot}", s.every_seconds)

    def run(self, game: "Game") -> None:
        use_hotbar(game, self._slot(game))


def use_hotbar(game: "Game", slot) -> None:
    game.inp.press(str(slot.slot))
    game.state.mark(f"hotbar:{slot.slot}")
    game.stats.add(f"used {slot.name or 'slot ' + str(slot.slot)}")


def use_due_items(game: "Game", when: str) -> bool:
    """Use every hotbar item for this moment (config.HOTBAR_WHEN) whose timer is up;
    whether there was one. A slot on more lines has one timer, as in Revolution."""
    used = False
    for slot in game.cfg.hotbar:
        if slot.enabled and slot.when == when and \
                game.state.ready(f"hotbar:{slot.slot}", slot.every_seconds):
            use_hotbar(game, slot)
            used = True
    return used
