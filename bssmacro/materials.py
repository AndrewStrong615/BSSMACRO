"""Farming one material first: which fields, tokens, stops and fights give it, and what the
macro does for the one you pick (``Config.material``).

What a field drops is from the wiki's pages of the fields (Dec 2026), which agree with
TechWiser's list. Nothing here costs an item: the glue dispenser takes a gumdrop and the
blender takes fruit, so those stay your own choice under Dispensers and Machines.

The window reads this too, so nothing that takes long to load may be imported here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import constants

if TYPE_CHECKING:
    from .config import Config

# Item tokens we know by their face (core/tokens.look_again). Any other is an "item".
FACES = ("blueberry", "strawberry", "pineapple")
# A wanted token comes after the Precise Bee's rings and Token Links (andrew's order), and
# before everything else. One that may be it, before all but the best abilities.
WANTED, MAYBE, NOT_IT = 145, 110, 35


@dataclass(frozen=True)
class Material:
    fields: tuple[str, ...]             # that drop it, the best first
    tokens: tuple[str, ...]             # what to pick up for it, by the names of core/tokens.py
    stops: tuple[str, ...] = ()         # dispensers that give it and cost nothing
    bugs: tuple[str, ...] = ()          # what drops it, other than the bosses:
    bosses: tuple[str, ...] = ()
    art: str = ""                       # its picture in web/game
    rare: bool = False                  # fields hardly ever drop it
    note: str = ""                      # what else to know about it


BLENDER = "The Blender makes {0} from 50 {1} and 10 royal jelly, so it picks up {1} too."

MATERIALS: dict[str, Material] = {
    "blueberries": Material(("pine tree", "bamboo", "blue flower", "cactus"), ("blueberry",),
                            ("blueberry dispenser",), bosses=("king beetle",), art="blueberry"),
    "strawberries": Material(("pepper", "rose", "strawberry", "mushroom", "cactus"), ("strawberry",),
                             ("strawberry dispenser",), bosses=("king beetle",), art="strawberry"),
    "pineapples": Material(("pineapple",), ("pineapple",), bugs=("spider",),
                           bosses=("king beetle", "tunnel bear"), art="pineapple"),
    "sunflower seeds": Material(("sunflower",), ("item",), bosses=("king beetle", "tunnel bear"),
                                art="sunflower_seed"),
    "treats": Material(("spider", "clover", "mushroom", "dandelion", "pumpkin", "coconut", "cactus",
                        "stump"), ("treat",), ("treat dispenser",), art="treat"),
    "coconuts": Material(("coconut",), ("item",), ("coconut dispenser",), art="coconut",
                         note="The Coconut Crab lives in this field, and its dispenser only opens "
                              "to who has beaten it."),
    "gumdrops": Material(("stump",), ("item",), bugs=("spider",), bosses=("king beetle", "tunnel bear"),
                         art="gumdrops"),
    "royal jelly": Material(("pepper", "strawberry", "mushroom", "clover"), ("item",),
                            ("royal jelly dispenser",), bosses=("king beetle",), art="royal_jelly",
                            rare=True),
    "bitterberries": Material(("pepper", "rose", "spider", "strawberry", "pineapple", "mountain top",
                               "mushroom", "cactus"), ("item",), bugs=("spider",), art="bitterberry",
                              rare=True),
    "neonberries": Material(("pine tree", "pineapple", "blue flower", "mountain top"), ("item",),
                            bosses=("king beetle",), art="pine_tree_s", rare=True),
    "glue": Material(("pineapple", "pumpkin", "dandelion", "stump"), ("item",), bugs=("spider",),
                     bosses=("king beetle",), art="glue", rare=True,
                     note="The Glue Dispenser is left out, as it costs a gumdrop. You can switch it "
                          "on under Dispensers."),
    "oil": Material(("sunflower",), ("item",), bosses=("king beetle", "tunnel bear"), art="oil", rare=True,
                    note=BLENDER.format("oil", "sunflower seeds")),
    "enzymes": Material(("pineapple", "spider"), ("item", "pineapple"), bugs=("spider",),
                        bosses=("king beetle", "tunnel bear"), art="enzymes", rare=True,
                        note=BLENDER.format("enzymes", "pineapples")),
    "red extract": Material(("pepper", "rose", "strawberry", "mushroom"), ("item", "strawberry"),
                            ("strawberry dispenser",), bosses=("king beetle",), art="red_extract",
                            rare=True, note=BLENDER.format("red extract", "strawberries")),
    "blue extract": Material(("pine tree", "bamboo", "blue flower", "stump"), ("item", "blueberry"),
                             ("blueberry dispenser",), bosses=("king beetle",), art="blue_extract",
                             rare=True, note=BLENDER.format("blue extract", "blueberries")),
}
NONE, AUTO = "none", "auto"


def farmed(cfg: Config) -> Material | None:
    """The one picked, if any."""
    return MATERIALS.get(cfg.material.first)


def open_fields(cfg: Config) -> tuple[str, ...]:
    """The fields to farm it in: the one picked, or all that drop it, that let your bees in."""
    material = farmed(cfg)
    if material is None:
        return ()
    fields = (cfg.material.field,) if cfg.material.field in material.fields else material.fields
    return tuple(f for f in fields if constants.is_open(f, cfg.character.hive_bees))


def where(cfg: Config, can_go: Callable[[str], bool] = lambda field: True) -> tuple[str, ...]:
    """Where we gather for it: the fields on your own list that drop it, or else the first
    that does, one of your hive's color if there is one."""
    fields = [f for f in open_fields(cfg) if can_go(f)]
    own = tuple(dict.fromkeys(s.name for s in cfg.gather.fields if s.name in fields))
    if own:
        return own if cfg.gather.rotate_fields else own[:1]
    fields.sort(key=lambda f: constants.FIELDS[f]["color"] != cfg.ai.hive_color)
    return tuple(fields[:1])


def farms_in(cfg: Config, field: str) -> bool:
    """Whether this field drops what we farm."""
    material = farmed(cfg)
    return material is not None and field in material.fields


def priorities(cfg: Config, field: str) -> dict[str, int]:
    """What item tokens are worth in this field, on top of what the others are."""
    if not farms_in(cfg, field):
        return {}
    wanted = farmed(cfg).tokens
    return {**dict.fromkeys(FACES, NOT_IT), "item": MAYBE, **dict.fromkeys(wanted, WANTED)}


def wants_stop(cfg: Config, dispenser: str) -> bool:
    material = farmed(cfg)
    return material is not None and cfg.material.stops and dispenser in material.stops


def wants_fight(cfg: Config, mob: str) -> bool:
    material = farmed(cfg)
    return material is not None and cfg.material.fights and mob in material.bugs + material.bosses
