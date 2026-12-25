"""Vic Hop: hop between public servers at night hunting Vicious Bees.

Experimental. Detecting the Vicious Bee itself needs a captured template
(``data/templates/vicious.png``, capture it with ``bssmacro calibrate``).
Without one, the macro patrols each spawn field for a short time instead.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .. import constants
from ..core import vision
from ..core.patterns import build_pattern
from ..game import choose_server, fetch_public_servers
from .base import Task

if TYPE_CHECKING:
    from ..game import Game

log = logging.getLogger(__name__)


class VicHopTask(Task):
    name = "vic hop"
    priority = 10

    def __init__(self):
        self.visited: set[str] = set()
        self.servers_tried = 0

    def enabled(self, game: "Game") -> bool:
        return game.cfg.vichop.enabled

    def due(self, game: "Game") -> bool:
        return self.servers_tried < game.cfg.vichop.max_servers

    def run(self, game: "Game") -> None:
        v = game.cfg.vichop
        if game.night():
            game.status("Night server: hunting Vicious Bee")
            self.hunt(game)
        self.hop(game)
        self.servers_tried += 1
        if self.servers_tried >= v.max_servers:
            game.notify("Vic Hop finished", f"Tried {self.servers_tried} servers.")
            self.servers_tried = 0
            self.visited.clear()
            if game.cfg.reconnect.private_server_link:
                game.rejoin()

    def hunt(self, game: "Game") -> None:
        v = game.cfg.vichop
        template = vision.has_template("vicious")
        for field_name in v.fields:
            if not game.go_to_field(field_name):
                continue
            if template:
                frame = game.grab()
                if not vision.template_visible(frame, "vicious", 0.75):
                    continue
                game.notify("Vicious Bee found", f"In {field_name}.", "good",
                            screenshot=True)
                fight(game, field_name, v.fight_seconds)
                collect_loot(game, field_name)
                game.stats.add("vicious bees fought")
                return
            # No template: patrol and fight briefly in every spawn field.
            fight(game, field_name, 8)

    def hop(self, game: "Game") -> None:
        try:
            servers, _ = fetch_public_servers()
        except Exception as exc:
            log.warning("Could not list servers: %s", exc)
            game.control.sleep(10)
            return
        server = choose_server(servers, self.visited)
        if server is None:
            self.visited.clear()
            return
        self.visited.add(server)
        game.status("Hopping server")
        game.rejoin(instance_id=server, load_seconds=game.cfg.vichop.server_wait_seconds)


def fight(game: "Game", field_name: str, seconds: float) -> None:
    """Keep moving in small circles and jumping so mobs miss while bees attack."""
    size = constants.field_extent(field_name)
    circle = build_pattern("orbit", size, width=1)
    end = game.control.now() + seconds
    while game.control.now() < end:
        for x, z in circle:
            game.mover.walk_to(x, z)
            if game.control.now() >= end:
                break
        game.mover.jump()


def collect_loot(game: "Game", field_name: str) -> None:
    """Sweep the field once so dropped tokens get picked up."""
    size = constants.field_extent(field_name)
    for x, z in build_pattern("snake", size, width=2, size=0.8)[:12]:
        game.mover.walk_to(x, z)
    game.mover.walk_to(0, 0)
