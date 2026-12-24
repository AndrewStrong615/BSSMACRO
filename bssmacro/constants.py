"""Game facts the macro relies on."""

from __future__ import annotations

PLACE_ID = 1537690962  # Bee Swarm Simulator

# Base walk speed in studs per second before haste, gear and buffs.
BASE_WALKSPEED = 16.0

# Every field the macro knows about. ``size`` is the size in
# flowers (1 flower = 4 studs), across and up as the camera sees it when we get
# there. ``color`` is the dominant pollen color.
# ``arrive`` is where the route there usually ends, in studs right of and up from
# the field's middle as the camera sees it: the median of 5 to 10 live trips each
# (Dec 22-23), good to some 4 studs. The way home is worked out from there. When
# the end of a route into a field is moved, so must this be.
FIELDS: dict[str, dict] = {
    "sunflower":    {"size": (33, 20), "color": "white", "zone": 0, "arrive": (7, 8)},
    "dandelion":    {"size": (18, 36), "color": "white", "zone": 0, "arrive": (14, 1)},
    "mushroom":     {"size": (32, 23), "color": "red",   "zone": 0, "arrive": (-11, -4)},
    "blue flower":  {"size": (17, 43), "color": "blue",  "zone": 0, "arrive": (-23, 23)},
    "clover":       {"size": (26, 29), "color": "mixed", "zone": 0, "arrive": (-22, -2)},
    "strawberry":   {"size": (26, 22), "color": "red",   "zone": 5, "arrive": (22, -3)},
    "spider":       {"size": (28, 26), "color": "white", "zone": 5, "arrive": (-15, 1)},
    "bamboo":       {"size": (18, 39), "color": "blue",  "zone": 5, "arrive": (-27, 50)},
    "pineapple":    {"size": (33, 23), "color": "white", "zone": 10, "arrive": (37, 21)},
    "stump":        {"size": (27, 27), "color": "mixed", "zone": 10, "arrive": (-17, 24)},
    "cactus":       {"size": (33, 18), "color": "mixed", "zone": 15, "arrive": (-3, -36)},
    "pumpkin":      {"size": (33, 17), "color": "white", "zone": 15, "arrive": (1, 14)},
    "pine tree":    {"size": (23, 31), "color": "blue",  "zone": 15, "arrive": (0, 43)},
    "rose":         {"size": (20, 31), "color": "red",   "zone": 15, "arrive": (10, 8)},
    "mountain top": {"size": (24, 28), "color": "mixed", "zone": 25, "arrive": (8, 4)},
    "pepper":       {"size": (27, 21), "color": "red",   "zone": 35, "arrive": (5, 5)},
    "coconut":      {"size": (30, 21), "color": "white", "zone": 35},
}

# Cooldowns (seconds) of collectibles. Approximate: check them in game and
# edit here if the game changes them.
DISPENSER_COOLDOWNS: dict[str, int] = {
    "wealth clock":        60 * 60,
    "glue dispenser":      22 * 60 * 60,
    "honey dispenser":     60 * 60,
    "treat dispenser":     60 * 60,
    "blueberry dispenser": 4 * 60 * 60,
    "strawberry dispenser": 4 * 60 * 60,
    "coconut dispenser":   4 * 60 * 60,
    "royal jelly dispenser": 22 * 60 * 60,
    "ant pass dispenser":  2 * 60 * 60,
    "stockings":           60 * 60,
    "honey wreath":        30 * 60,
    "samovar":             6 * 60 * 60,
}

# Mob respawn cooldowns (seconds) for bug runs. Also approximate.
MOB_COOLDOWNS: dict[str, int] = {
    "ladybug":  5 * 60,      # strawberry, mushroom, clover
    "rhino beetle": 5 * 60,  # blue flower, clover, bamboo
    "spider":   30 * 60,     # spider field
    "mantis":   20 * 60,     # pineapple, pine tree
    "scorpion": 20 * 60,     # rose
    "werewolf": 60 * 60,     # cactus, pumpkin, pine tree
    "king beetle": 24 * 60 * 60,
    "tunnel bear": 48 * 60 * 60,
    "stump snail": 96 * 60 * 60,
    "coconut crab": 36 * 60 * 60,
    "commando chick": 30 * 60,
}

BUG_FIELDS: dict[str, list[str]] = {
    "ladybug": ["strawberry", "mushroom", "clover"],
    "rhino beetle": ["blue flower", "clover", "bamboo"],
    "spider": ["spider"],
    "mantis": ["pineapple", "pine tree"],
    "scorpion": ["rose"],
    "werewolf": ["cactus"],
}

# Fields where a Vicious Bee may spawn at night.
VICIOUS_FIELDS = ["pepper", "mountain top", "rose", "cactus", "spider", "clover"]

FIELD_BOOSTERS: dict[str, int] = {
    "blue field booster":  45 * 60,
    "red field booster":   45 * 60,
    "mountain top booster": 45 * 60,
}

# Other collectables with their own routes ("collect_<name>").
EXTRA_COOLDOWNS: dict[str, int] = {
    "honeystorm": 4 * 60 * 60,
}

PLANTER_GROWTH_HOURS: dict[str, float] = {
    "paper": 1.0, "ticket": 2.0, "plastic": 2.0, "candy": 4.0,
    "red clay": 6.0, "blue clay": 6.0, "tacky": 8.0, "pesticide": 10.0,
    "heat-treated": 12.0, "hydroponic": 12.0, "petal": 14.0,
    "planter of plenty": 16.0, "festive": 4.0,
}

SPRINKLER_COUNTS: dict[str, int] = {
    "none": 0, "basic": 1, "silver": 2, "golden": 3, "diamond": 4, "supreme": 1,
}


STUDS_PER_FLOWER = 4.0

# Where Natro Macro gathers, and so where its walks home start: studs right of
# and up from where the route into the field ends, as the camera sees it then.
# From nm_setSprinkler with the sprinkler place and distance of its FieldDefault
# (natro_macro.ahk, GPL-3.0): dandelion's "Upper Left" at 10 is 2500 ms up and
# 1000 ms left at 18 studs a second. The fields that aren't here it gathers in
# where it lands. Its walks home are made for these spots: from where we land in
# dandelion, 45 studs nearer, the walk went past the hives to Black Bear (live,
# lap 3, Dec 23).
NATRO_SPOTS: dict[str, tuple[float, float]] = {
    "sunflower":    (-28.8, 18.0),
    "dandelion":    (-18.0, 45.0),
    "mushroom":     (-25.2, 18.0),
    "spider":       (-21.6, 21.6),
    "strawberry":   (21.6, 16.2),
    "bamboo":       (-9.0, 21.6),
    "pineapple":    (-43.2, 25.2),
    "pumpkin":      (36.0, 0.0),
    "pine tree":    (-22.05, 31.5),
    "rose":         (27.0, -45.0),
    "mountain top": (-13.5, -20.25),
    "pepper":       (28.35, 18.9),
    "coconut":      (24.3, 0.0),
}
SPOT_MARGIN = 6.0       # studs kept from the field's edge at those spots


def walk_home_start(field: str, arrive: tuple[float, float] | None) -> tuple[float, float]:
    """Where the walk home starts, in studs right of and up from where the
    route into ``field`` ends; ``arrive`` is that end, from the field's middle.

    Natro walks to its spot blind and on some fields up against the edge (pine
    tree's lies 12 studs past it), so keep it on the flowers.
    """
    spot = NATRO_SPOTS.get(field)
    if spot is None:
        return 0.0, 0.0
    if arrive is None:
        return spot
    held = []
    for a, off, flowers in zip(arrive, spot, FIELDS[field]["size"]):
        side = flowers * STUDS_PER_FLOWER / 2 - SPOT_MARGIN
        held.append(min(max(a + off, -side), side) - a)
    return held[0], held[1]


def field_extent(name: str) -> tuple[float, float]:
    """Safe gathering area in studs, centered where the route stops.

    Routes leave the camera at different angles per field, so we cannot be
    sure which way the long side runs. Using the short side both ways keeps
    patterns and AI gathering inside the field in any orientation.
    """
    w, d = FIELDS[name]["size"]
    side = min(w, d) * STUDS_PER_FLOWER
    return side, side
