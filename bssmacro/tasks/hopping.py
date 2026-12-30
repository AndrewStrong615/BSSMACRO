"""From one public server to the next, for whoever looks for something there: Vic Hop,
Mondo Hop, and Server Hop, which only does that.

As Revolution Macro does it: public servers, none twice, and none that's full.
"""

from __future__ import annotations

import logging
from collections import Counter
from typing import TYPE_CHECKING

from ..game import FREE_SPOTS, GROWN, choose_server, fetch_public_servers
from .base import Task

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)

LIST_SECONDS = 120.0        # the list of servers is out of date after that
PAGES = 8                   # of 100 servers, to look through in one go
ENOUGH = 10                 # servers of the right size on a page
HOME_TRIES = 5              # servers, to find a free hive at the end


class Hopper:
    """The list of servers, and joining one after the other. Call ``start_over`` first."""

    empty = False               # rather the emptiest than those with a few players
    server = ""                 # the one we joined last

    def hop_timeout(self, game: "Game") -> float:
        """How long a server may take to load."""
        raise NotImplementedError

    def start_over(self) -> None:
        """Forget the list, and where we've been."""
        self._servers: list[dict] = []
        self._listed = float("-inf")        # when we got them
        self._cursors = {"Desc": "", "Asc": ""}     # how far we got in the list, from each end
        self._pages = {"Desc": 0, "Asc": 0}
        self._visited: set[str] = set()

    def hop(self, game: "Game", server: str | None = None) -> bool:
        """Join a server that neither we nor our other accounts have been on, one with
        room to spare; or the one that's named."""
        if server is None:
            been = self._visited | game.team.been()
            if (game.control.now() - self._listed >= LIST_SECONDS
                    or choose_server(self._servers, been, empty=self.empty) is None):
                self.list_servers(game)
            server = choose_server(self._servers, been, empty=self.empty)
        if server is None:
            log.warning("No server with room that we haven't been on.")
            self._visited.clear()
            game.control.sleep(15)          # the list is only given out so often
            return False
        self._visited.add(server)
        self.server = server
        game.team.went_to(server)
        return game.join_server(server, self.hop_timeout(game))

    def list_servers(self, game: "Game") -> None:
        """Look for servers with a few players and room to spare. It's night for 2.5
        minutes after 10 to 30 of day (wiki), and the emptiest have likely just
        started: by day (live, Dec 25: 0 of 7). Those we want are somewhere in the
        middle of a long list, so go in from both ends, and from where we were."""
        self._listed, self._servers = game.control.now(), []
        for page in range(PAGES):
            order = "Asc" if self.empty else min(self._cursors, key=lambda o: self._pages[o])
            try:
                servers, self._cursors[order] = fetch_public_servers(
                    order=order, cursor=self._cursors[order])
            except (OSError, ValueError) as exc:
                log.warning("Couldn't get the list of servers: %s", exc)
                break
            self._pages[order] += 1
            self._servers += servers
            good = [s for s in servers if (0 if self.empty else GROWN) <= s.get("playing", 0)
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


class ServerHopTask(Hopper, Task):
    """Server Hop: go through public servers and pause the macro on the one you want: the
    first where it's night, or every one of them, or after so many. Resume the
    macro to go on from there. Nothing else runs meanwhile but reconnecting."""

    name = "server hop"
    priority = 1

    def __init__(self) -> None:
        self.start_over()
        self._looked = False        # at the server we began on
        self._hops = 0              # since we last paused

    def enabled(self, game: "Game") -> bool:
        return game.cfg.server_hop.enabled

    def due(self, game: "Game") -> bool:
        return True

    def hop_timeout(self, game: "Game") -> float:
        return game.cfg.server_hop.hop_timeout_seconds

    def run(self, game: "Game") -> None:
        """One server. The scheduler comes back for the next."""
        cfg = game.cfg.server_hop
        self.empty = cfg.join_empty
        first, self._looked = not self._looked, True
        if first and cfg.stop_at_night and game.night():
            return self.pause(game, "It's night here.")
        if not self.hop(game):
            return None
        self._hops += 1
        game.stats.add(self.name)
        if not cfg.stop_at_night:
            return self.pause(game, "Joined another server.")
        if game.night():
            return self.pause(game, f"It's night here, after {self._hops} servers.")
        log.info("Server %d: it's day.", self._hops)
        if cfg.max_hops and self._hops >= cfg.max_hops:
            return self.pause(game, f"No night on {self._hops} servers.")
        return None

    def pause(self, game: "Game", why: str) -> None:
        self._hops = 0
        log.info("%s Pausing; resume to hop on.", why)
        game.status(f"Server Hop: {why}")
        game.notify("Server Hop paused", f"{why} Resume to go on to the next server.", "good",
                    screenshot=True)
        game.control.pause()
        game.control.check()        # wait here, so nothing else begins
