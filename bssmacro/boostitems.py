"""The items to use during a field boost, and how long each one's buff lasts.

From the items' own pages on the Bee Swarm wiki (fandom) and op.gg's item list, read on
Jan 2, 2027. Dice and Glitter aren't here: they make the boost (tasks/fieldboost.py).

The window reads this too, so nothing that takes long to load may be imported here.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    lasts: float                        # seconds of its buff
    gives: str
    wait: float = 0.0                   # s until it can be used again, if that's longer
    covers: tuple[str, ...] = ()        # whose buffs it takes away, as it has them itself

    @property
    def again(self) -> float:
        return max(self.lasts, self.wait)


MINUTE = 60.0
_POTION = ("blue extract", "red extract", "glue")
# What covers others comes first. That a smoothie takes oil's and glue's buff away too is
# our guess: their own pages couldn't be opened, and it has better ones of both.
ITEMS: dict[str, Item] = {
    "super smoothie": Item(20 * MINUTE, "most of the other items' buffs, but better",
                           covers=(*_POTION, "purple potion", "enzymes", "oil", "tropical drink")),
    "purple potion": Item(15 * MINUTE, "red and blue pollen, capacity", covers=_POTION),
    "blue extract": Item(10 * MINUTE, "blue pollen"),
    "red extract": Item(10 * MINUTE, "red pollen"),
    "tropical drink": Item(10 * MINUTE, "white pollen, critical chance"),
    "glue": Item(10 * MINUTE, "pollen from bees and tools"),
    "enzymes": Item(10 * MINUTE, "faster honey"),
    "oil": Item(10 * MINUTE, "speed"),
    "marshmallow bee": Item(30 * MINUTE, "white pollen, capacity, faster honey"),
    "jelly beans": Item(1 * MINUTE, "a buff for each color"),
    "stinger": Item(30.0, "bee attack"),
    "cloud vial": Item(3 * MINUTE, "a cloud over the field"),
    "white balloon": Item(5 * MINUTE, "a field balloon", wait=7 * MINUTE),
    "red balloon": Item(3 * MINUTE, "a field balloon", wait=5 * MINUTE),
    "pink balloon": Item(3 * MINUTE, "a field balloon", wait=5 * MINUTE),
    **{f"{nectar} vial": Item(4 * 60 * MINUTE, f"{nectar} nectar")
       for nectar in ("comforting", "invigorating", "motivating", "refreshing", "satisfying")},
}


def lasts(name: str) -> str:
    """How long its buff lasts, as people say it."""
    s = ITEMS[name].lasts
    return f"{s / 3600:g} h" if s >= 3600 else f"{s / 60:g} min" if s >= 60 else f"{s:g} s"
