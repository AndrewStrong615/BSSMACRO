"""Game facts the macro relies on."""

from __future__ import annotations

PLACE_ID = 1537690962  # Bee Swarm Simulator

# Base walk speed in studs per second before haste, gear and buffs.
BASE_WALKSPEED = 16.0

# Every field the macro knows about. ``size`` is the approximate size in
# flowers (1 flower = 4 studs). ``color`` is the dominant pollen color.
FIELDS: dict[str, dict] = {
    "sunflower":    {"size": (34, 20), "color": "white", "zone": 0},
    "dandelion":    {"size": (36, 18), "color": "white", "zone": 0},
    "mushroom":     {"size": (32, 24), "color": "red",   "zone": 0},
    "blue flower":  {"size": (40, 16), "color": "blue",  "zone": 0},
    "clover":       {"size": (30, 26), "color": "mixed", "zone": 0},
    "strawberry":   {"size": (24, 26), "color": "red",   "zone": 5},
    "spider":       {"size": (30, 26), "color": "white", "zone": 5},
    "bamboo":       {"size": (38, 22), "color": "blue",  "zone": 5},
    "pineapple":    {"size": (32, 24), "color": "white", "zone": 10},
    "stump":        {"size": (26, 26), "color": "mixed", "zone": 10},
    "cactus":       {"size": (36, 18), "color": "mixed", "zone": 15},
    "pumpkin":      {"size": (34, 18), "color": "white", "zone": 15},
    "pine tree":    {"size": (28, 34), "color": "blue",  "zone": 15},
    "rose":         {"size": (32, 22), "color": "red",   "zone": 15},
    "mountain top": {"size": (26, 26), "color": "mixed", "zone": 25},
    "pepper":       {"size": (26, 30), "color": "red",   "zone": 35},
    "coconut":      {"size": (32, 24), "color": "white", "zone": 35},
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


def field_extent(name: str) -> tuple[float, float]:
    """Safe gathering area in studs, centered where the route stops.

    Routes leave the camera at different angles per field, so we cannot be
    sure which way the long side runs. Using the short side both ways keeps
    patterns and AI gathering inside the field in any orientation.
    """
    w, d = FIELDS[name]["size"]
    side = min(w, d) * STUDS_PER_FLOWER
    return side, side
