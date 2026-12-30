"""What several accounts of one player do for each other, as in Revolution Macro.

One account is the main one, the others help it: they look for Vicious Bees and Mondo
Chicks on other servers, gather in the field that the main one has boosted (Tad Sync), or
in the fields that Robo Bear's quests ask for. Each puts on its card what the others need
to know, and reads theirs; ``relay.py`` carries the cards.

A card is what somebody else's macro says, so nothing on it is used unless it's what it
should be.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections import deque
from collections.abc import Callable
from typing import TYPE_CHECKING, NamedTuple

from . import constants
from .relay import Person, Relay
from .words import doing, nice

if TYPE_CHECKING:
    from .config import Config
    from .game import Game

log = logging.getLogger(__name__)

MAIN, HELPER, SEARCHER = "main", "helper", "searcher"
# How old a found bee may be. A night is 2 min 35 s (wiki), and getting to it takes over one.
BEE_FRESH = 120.0
RESET_FRESH = 30.0              # s in which an account may still be told to reset
BEEN = 30                       # servers that others needn't look at again


class Bee(NamedTuple):
    server: str
    field: str


def server_id(value) -> str | None:
    """The id of a server, if it is one: it ends up in a link that we open."""
    return value if isinstance(value, str) and re.fullmatch(r"[\w\-]{1,64}", value) else None


def same_link(code: str) -> str:
    """Stands for a private server's code on a card. The code itself lets anyone in."""
    return hashlib.sha256(code.encode()).hexdigest()[:16]


def roles_of(cfg: Config) -> dict[str, str]:
    """What this account is in each of the jobs that take more than one."""
    return {job: part.role for job, part in (
        ("vic hop", cfg.vichop), ("mondo hop", cfg.mondo_hop), ("tad sync", cfg.tad_sync),
        ("robo bear", cfg.robo_bear)) if part.enabled and part.role != "alone"}


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


class Team:
    _shared: Team | None = None

    def __init__(self, cfg: Config | None = None):
        self.cfg = cfg
        self.game: Game | None = None
        self.playing: Callable[[], bool] = lambda: False
        self.relay: Relay | None = None
        self.orders: dict[str, dict] = {}       # to each helper: field, next, reset
        self.robo_quests: list[tuple[str, float]] = []      # fields wanted, and how far each is
        self._bee: dict | None = None
        self._mondo: dict | None = None
        self._been: deque[str] = deque(maxlen=BEEN)
        self._taken: set[Bee] = set()
        self._boosted: dict | None = None
        self._reset_at = None                   # of the last reset we were told to do
        self._warned: set[str] = set()

    @classmethod
    def for_settings(cls, cfg: Config) -> Team:
        """The one team of this window. It outlives Stop and Start."""
        if cls._shared is None:
            cls._shared = cls()
        team = cls._shared
        team.cfg = cfg
        team.relay = Relay.for_settings(cfg.relay, team.card)
        return team

    def begin(self, game: Game, playing: Callable[[], bool]) -> None:
        """The macro starts: what the last run found is old by now."""
        self.game, self.playing = game, playing
        self._bee = self._mondo = self._boosted = None
        self._been.clear()
        self._taken.clear()
        self._warned.clear()

    # ------------------------------------------------------------ our card
    def role(self, job: str) -> str:
        return roles_of(self.cfg).get(job, "") if self.cfg is not None else ""

    def card(self) -> dict:
        """Must stay the same while nothing changes: each change is sent to everyone."""
        cfg, game = self.cfg, self.game
        running = game is not None and self.playing()
        card = {"roles": roles_of(cfg), "bees": cfg.character.hive_bees, "running": running}
        if running:
            line, where = doing(game.stats.current_task)
            card |= {"doing": where if line == "Now" else f"{line} {where}",
                     "field": game.current_field, "server": game.server(),
                     "boost": self._boost(), "bee": self._bee, "mondo": self._mondo,
                     "been": list(self._been)}
        if MAIN in (self.role("tad sync"), self.role("robo bear")):
            card["orders"] = {name: dict(order) for name, order in list(self.orders.items())}
        return {k: v for k, v in card.items() if v is not None}

    def _boost(self) -> dict | None:
        """The field we have boosted, and until when by our clock."""
        if self.role("tad sync") != MAIN:
            return None
        field, left = self.game.boost()
        until, last = time.time() + left, self._boosted
        if not field:
            self._boosted = None
        elif not last or last["field"] != field or abs(last["until"] - until) > 5:
            self._boosted = {"field": field, "until": until}
        return self._boosted

    # ------------------------------------------------------------ the others
    def people(self) -> list[Person]:
        return self.relay.people() if self.relay is not None else []

    def _with(self, job: str, role: str, running: bool = True) -> list[Person]:
        return [p for p in self.people() if _dict(p.card.get("roles")).get(job) == role
                and (p.card.get("running") or not running)]

    def helpers(self, job: str = "") -> list[Person]:
        """Those that can be sent to a field: of this job, or of both."""
        jobs = (job,) if job else ("tad sync", "robo bear")
        return [p for p in self.people()
                if any(_dict(p.card.get("roles")).get(j) == HELPER for j in jobs)]

    def main_of(self, job: str) -> Person | None:
        return next(iter(self._with(job, MAIN)), None)

    # ------------------------------------------------------------ searching
    def went_to(self, server: str) -> None:
        self._been.append(server)

    def been(self) -> set[str]:
        """Servers that somebody else has been to."""
        return {s for p in self.people() if isinstance(p.card.get("been"), list)
                for s in p.card["been"] if server_id(s)}

    def found_bee(self, server: str, field: str) -> None:
        self._bee = {"server": server, "field": field, "at": time.time()}

    def next_bee(self) -> Bee | None:
        """The one found last, unless we've been there or it's too late."""
        found = []
        for p in self._with("vic hop", SEARCHER) if self.role("vic hop") == MAIN else ():
            told = _dict(p.card.get("bee"))
            bee = Bee(server_id(told.get("server")), str(told.get("field")))
            ago = p.ago(told.get("at"))
            if bee.server and bee.field in self.cfg.vichop.fields and ago <= BEE_FRESH \
                    and bee not in self._taken:
                found.append((ago, bee))
        return min(found)[1] if found else None

    def take_bee(self, bee: Bee) -> None:
        self._taken.add(bee)

    def met_mondo(self, server: str | None) -> None:
        """We're fighting him on this server (None: not any more)."""
        self._mondo = {"server": server, "at": time.time()} if server else None

    def next_mondo(self, visited: set[str]) -> str | None:
        """Where a searcher has been fighting him the longest."""
        fights = [(-p.ago(m.get("at")), m["server"]) for p in self._with("mondo hop", SEARCHER)
                  if server_id((m := _dict(p.card.get("mondo"))).get("server"))]
        return next((s for _, s in sorted(fights) if s not in visited), None) \
            if self.role("mondo hop") == MAIN else None

    # ------------------------------------------------------------ helping
    def job(self) -> str:
        """What we help the main account with, if anything."""
        return next((j for j in ("tad sync", "robo bear") if self.role(j) == HELPER), "")

    def _main(self) -> Person | None:
        return self.main_of(self.job()) if self.job() else None

    def _order(self) -> dict:
        main = self._main()
        return _dict(_dict(main.card.get("orders")).get(self.cfg.relay.name.strip())) if main else {}

    def field(self) -> str | None:
        """Where the main account wants us, or None to gather in our own fields."""
        main = self._main()
        if main is None:
            return None
        wanted = self._order().get("field")
        boost = _dict(main.card.get("boost"))
        if not wanted and self.job() == "tad sync" and main.ago(boost.get("until")) < 0:
            wanted = boost.get("field")
        if not isinstance(wanted, str) or wanted not in constants.FIELDS:
            return None
        if not constants.is_open(wanted, self.cfg.character.hive_bees):
            self._warn(f"{main.name} wants us in {nice(wanted)}, which needs more bees.")
            return None
        return wanted

    def told_to_reset(self) -> bool:
        at, main = self._order().get("reset"), self._main()
        return at is not None and at != self._reset_at and main.ago(at) < RESET_FRESH

    def was_reset(self) -> None:
        self._reset_at = self._order().get("reset")

    def server_wanted(self) -> dict | None:
        """The main account's server if it isn't ours: {"id": ...}, or {"link": ...} for the
        private one that we have the link of too."""
        main = self._main()
        theirs = _dict(main.card.get("server")) if main else {}
        ours = self.game.server() or {}
        if server_id(theirs.get("id")):
            return None if theirs["id"] == ours.get("id") else {"id": theirs["id"]}
        if not theirs.get("link") or theirs["link"] == ours.get("link"):
            return None
        code = self.game.private_code()
        if code and same_link(code) == theirs["link"]:
            return {"link": theirs["link"]}
        self._warn(f"{main.name} is on a private server. Set the same private server link here, "
                   "under Reconnect, to follow it.")
        return None

    def _warn(self, what: str) -> None:
        if what not in self._warned:
            self._warned.add(what)
            log.warning("%s", what)
            self.game.notify("Helper accounts", what, "warn")

    # ------------------------------------------------------------ leading
    def tell(self, name: str, **order) -> None:
        """Change what a helper is told to do. An empty field is its own choice."""
        self.orders = {**self.orders, name: {**self.orders.get(name, {}), **order}}

    def send(self, name: str, field: str) -> None:
        log.info("Sending %s to %s.", name, nice(field) if field else "its own fields")
        self.tell(name, field=field)

    def reset(self, name: str) -> None:
        self.tell(name, reset=time.time())

    def move_on(self, nth: int) -> None:
        """Send a helper, by its place on the list, to the field picked as its next."""
        helpers = self.helpers()
        if nth < len(helpers) and (after := self.orders.get(helpers[nth].name, {}).get("next")):
            self.send(helpers[nth].name, after)
            self.tell(helpers[nth].name, next="")

    def lead(self) -> None:
        """Share the helpers out over the fields of Robo Bear's quests."""
        c = self.cfg.robo_bear
        helpers = self.helpers("robo bear")
        now = {p.name: self.orders.get(p.name, {}).get("field", "") for p in helpers}
        bees = {p.name: b if isinstance(b := p.card.get("bees"), int) else 0 for p in helpers}
        for name, field in share_out(wanted(self.robo_quests, c.order, c.threshold), now, bees,
                                     c.helpers_per_field).items():
            if field != now[name]:
                self.send(name, field)


def wanted(quests: list[tuple[str, float]], order: str, threshold: int) -> list[str]:
    """The fields to send helpers to, first things first: hard fields are those that need
    more bees. One that's nearly done is left, unless all of them are."""
    going = [(f, part) for f, part in quests if part * 100 < threshold] or quests
    fields = list(dict.fromkeys(f for f, _ in going))
    return sorted(fields, key=lambda f: constants.FIELDS[f]["zone"], reverse=order == "hard first")


def share_out(fields: list[str], now: dict[str, str], bees: dict[str, int], most: int
              ) -> dict[str, str]:
    """A field for each helper: up to ``most`` in the first, then the next. Who's in one of
    the right ones stays. One without any keeps doing what it does."""
    room = [f for f in fields if any(constants.is_open(f, b) for b in bees.values())
            for _ in range(most)][:len(now)]
    out = {}
    for name, field in now.items():
        if field in room:
            room.remove(field)
            out[name] = field
    for name in [n for n in now if n not in out]:
        field = next((f for f in room if constants.is_open(f, bees[name])), None)
        if field:
            room.remove(field)
        out[name] = field or now[name]
    return out
