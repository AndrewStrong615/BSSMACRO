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
# ``home`` is where the way home starts if not there, in studs right of and up from
# ``arrive``. Natro gathers dandelion 45 studs up, and from where we land its 42 tiles
# right come out 15 studs right of hive 1's middle: we then walked in behind it (live,
# laps 7 and 9, Dec 24). Some 20 studs up the fence by the shop stops us before the hives
# (laps 5 and 11). We land up to 7 studs off, so start in the middle of what's left.
# ``looks``: which way the camera looks when we get there, in turns of 45 degrees to the
# right from straight away from the hives (Revolution's SetYaw). Its routes' turns say so.
# ``reset_home``: go home by resetting, whatever the preset says; it empties the bag.
# andrew asked for it on stump (Dec 24), after lap 24's walk home from there went astray.
FIELDS: dict[str, dict] = {
    "sunflower":    {"size": (33, 20), "looks": 6, "color": "white", "zone": 0, "arrive": (7, 8)},
    "dandelion":    {"size": (18, 36), "looks": 2, "color": "white", "zone": 0, "arrive": (14, 1),
                     "home": (0, 8)},
    "mushroom":     {"size": (32, 23), "looks": 0, "color": "red",   "zone": 0, "arrive": (-11, -4)},
    "blue flower":  {"size": (17, 43), "looks": 2, "color": "blue",  "zone": 0, "arrive": (-23, 23)},
    "clover":       {"size": (26, 29), "looks": 4, "color": "mixed", "zone": 0, "arrive": (-22, -2)},
    "strawberry":   {"size": (26, 22), "looks": 6, "color": "red",   "zone": 5, "arrive": (22, -3)},
    "spider":       {"size": (28, 26), "looks": 0, "color": "white", "zone": 5, "arrive": (-15, 1)},
    "bamboo":       {"size": (18, 39), "looks": 2, "color": "blue",  "zone": 5, "arrive": (-27, 50)},
    "pineapple":    {"size": (33, 23), "looks": 0, "color": "white", "zone": 10, "arrive": (37, 21)},
    "stump":        {"size": (27, 27), "looks": 2, "color": "mixed", "zone": 10, "arrive": (-17, 24),
                     "reset_home": True},
    "cactus":       {"size": (33, 18), "looks": 4, "color": "mixed", "zone": 15, "arrive": (-3, -36)},
    "pumpkin":      {"size": (33, 17), "looks": 0, "color": "white", "zone": 15, "arrive": (1, 14)},
    "pine tree":    {"size": (23, 31), "looks": 0, "color": "blue",  "zone": 15, "arrive": (0, 43)},
    "rose":         {"size": (20, 31), "looks": 6, "color": "red",   "zone": 15, "arrive": (10, 8)},
    "mountain top": {"size": (24, 28), "looks": 4, "color": "mixed", "zone": 25, "arrive": (8, 4)},
    "pepper":       {"size": (27, 21), "looks": 6, "color": "red",   "zone": 35, "arrive": (5, 5)},
    "coconut":      {"size": (30, 21), "looks": 4, "color": "white", "zone": 35},
}

def goes_home_by(field: str, method: str) -> str:
    """"walk" or "reset": how to go home from a field, if the preset says ``method``."""
    return "reset" if FIELDS.get(field, {}).get("reset_home") else method


# Routes that go by the red cannon on the walk setting too. On foot Brown Bear was
# reached 1 time in 4, by cannon at the first try; andrew asked for it (Dec 24).
ALWAYS_BY_CANNON = {"quest_brown_bear"}
# ... and that go on foot on the cannon setting too, also by Natro's own path. Home
# from Pine Tree by the Blue Cannon found our hive 3 times in 8 (live, Dec 25), but
# with the walk speed set 15% too high, which spoils any walk. On foot, with the right
# speed, it was 19 of 21 (Dec 23-24); by cannon that hasn't been tried often enough.
ALWAYS_ON_FOOT = {"pine tree_to_hive"}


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
}

# Seconds until a mob is back; for the bugs half a minute more, as Natro.
MOB_COOLDOWNS: dict[str, int] = {
    "ladybug": 330,
    "rhino beetle": 330,
    "spider": 1830,
    "mantis": 1230,
    "scorpion": 1230,
    "werewolf": 3630,
    "king beetle": 24 * 60 * 60,
    "tunnel bear": 48 * 60 * 60,
    "stump snail": 96 * 60 * 60,
    "coconut crab": 36 * 60 * 60,
    "commando chick": 30 * 60,
}

BOSSES = ("king beetle", "tunnel bear", "stump snail", "commando chick", "coconut crab")


def mob_cooldown(mob: str, faster_percent: float = 0.0) -> float:
    """Seconds until a mob is back, with that much off its respawn time."""
    return MOB_COOLDOWNS[mob] * (1.0 - min(90.0, max(0.0, faster_percent)) / 100.0)


# Fields where a Vicious Bee may spawn at night.
VICIOUS_FIELDS = ["pepper", "mountain top", "rose", "cactus", "spider", "clover"]

FIELD_BOOSTERS: dict[str, int] = {
    "blue field booster":  45 * 60,
    "red field booster":   45 * 60,
    "mountain top booster": 45 * 60,
}
# The fields each of them may boost (nm_Boost). None boosts coconut and mountain top.
BOOSTER_FIELDS: dict[str, tuple[str, ...]] = {
    "blue field booster": ("pine tree", "bamboo", "blue flower", "stump"),
    "red field booster": ("rose", "strawberry", "mushroom", "pepper"),
    "mountain top booster": ("sunflower", "dandelion", "spider", "clover", "pineapple",
                             "pumpkin", "cactus"),
}

# Other collectables with their own routes ("collect_<name>").
EXTRA_COOLDOWNS: dict[str, int] = {
    "honeystorm": 4 * 60 * 60,
    "robo pass": 22 * 60 * 60,
}

# Memory match boards ("memory_<name>"). Playing costs 25,000 (normal), 500,000
# (mega) or 25 million honey (extreme), or 100 snowflakes (winter, in Beesmas).
MEMORY_COOLDOWNS: dict[str, int] = {
    "normal": 2 * 60 * 60, "mega": 4 * 60 * 60,
    "extreme": 8 * 60 * 60, "winter": 4 * 60 * 60,
}

# What only stands there during Beesmas ("collect_<name>").
BEESMAS_COOLDOWNS: dict[str, int] = {
    "stockings": 60 * 60,
    "beesmas feast": 90 * 60,
    "gingerbread house": 2 * 60 * 60,
    "snow machine": 2 * 60 * 60,
    "candles": 4 * 60 * 60,
    "samovar": 6 * 60 * 60,
    "lid art": 8 * 60 * 60,
    "gummy beacon": 8 * 60 * 60,
    "robo party de-level": 3 * 60 * 60,
    "honey wreath": 30 * 60,
}

SHRINE_COOLDOWN = 60 * 60
STICKER_PRINTER_COOLDOWN = 60 * 60
BLENDER_SECONDS_EACH = 5 * 60       # the blender takes this long per item

# The game's items by our names, with the names of Natro's pictures of them.
_SHARED_ITEMS: dict[str, str] = {
    "red extract": "RedExtract", "blue extract": "BlueExtract", "enzymes": "Enzymes",
    "oil": "Oil", "glue": "Glue", "tropical drink": "TropicalDrink", "gumdrops": "Gumdrops",
    "moon charms": "MoonCharms", "glitter": "Glitter", "purple potion": "PurplePotion",
    "soft wax": "SoftWax", "hard wax": "HardWax", "swirled wax": "SwirledWax",
    "caustic wax": "CausticWax", "field dice": "FieldDice", "smooth dice": "SmoothDice",
    "loaded dice": "LoadedDice", "turpentine": "Turpentine",
}
BLENDER_ITEMS: dict[str, str] = {
    **_SHARED_ITEMS, "star jelly": "StarJelly", "super smoothie": "SuperSmoothie",
}
SHRINE_ITEMS: dict[str, str] = {
    **_SHARED_ITEMS, "star jelly": "Starjelly", "blueberries": "Blueberry",
    "pineapples": "Pineapple", "strawberries": "Strawberry", "sunflower seeds": "Sunflower",
    "cloud vial": "CloudVial", "ant pass": "AntPass",
}
MEMORY_ITEMS: dict[str, str] = {
    "treats": "Treat", "sunflower seeds": "SunflowerSeed", "blueberries": "Blueberry",
    "strawberries": "Strawberry", "pineapples": "Pineapple", "royal jelly": "RoyalJelly",
    "gumdrops": "Gumdrop", "moon charms": "MoonCharm", "tickets": "Ticket",
    "jelly beans": "JellyBean", "micro-converters": "MicroConverter", "field dice": "FieldDice",
    "magic beans": "MagicBean", "oil": "Oil", "enzymes": "Enzyme", "glitter": "Glitter",
    "night bells": "NightBell", "glue": "Glue", "red extract": "RedExtract",
    "blue extract": "BlueExtract", "stingers": "Stinger", "coconuts": "Coconut",
    "star jelly": "StarJelly", "tropical drink": "TropicalDrink", "cyan sticker": "CyanTrim",
    "cloud vials": "CloudVial", "soft wax": "SoftWax", "hard wax": "HardWax",
    "swirled wax": "SwirledWax", "honeysuckles": "Honeysuckle",
    "super smoothies": "SuperSmoothie", "smooth dice": "SmoothDice", "neonberries": "Neonberry",
    "gingerbread bears": "Gingerbread", "silver eggs": "SilverEgg", "gold eggs": "GoldEgg",
    "diamond eggs": "DiamondEgg",
}
MEMORY_OTHER = "anything else"      # a prize there's no picture of, like a Star Treat
# What each board can have, by Natro's list. Honeysuckles are only on its winter board,
# but one was on the normal board too (live, Dec 24), so they are offered for all.
_EVERY_BOARD = ("treats", "tickets", "jelly beans", "gumdrops", "micro-converters",
                "magic beans", "glitter", "honeysuckles")
_NOT_WINTER = (*_EVERY_BOARD, "sunflower seeds", "blueberries", "strawberries", "pineapples",
               "royal jelly", "oil", "enzymes")
MEMORY_PRIZES: dict[str, tuple[str, ...]] = {
    "normal": (*_NOT_WINTER, "moon charms", "field dice", "night bells", "diamond eggs"),
    "mega": (*_NOT_WINTER, "moon charms", "field dice", "glue", "red extract", "blue extract",
             "stingers", "coconuts", "star jelly", "tropical drink", "cyan sticker"),
    "extreme": (*_NOT_WINTER, "red extract", "blue extract", "stingers", "coconuts",
                "star jelly", "tropical drink", "cloud vials", "gold eggs", "diamond eggs"),
    "winter": (*_EVERY_BOARD, "field dice", "night bells", "glue", "star jelly",
               "tropical drink", "soft wax", "hard wax", "swirled wax", "super smoothies",
               "smooth dice", "neonberries", "gingerbread bears", "silver eggs", "gold eggs",
               "diamond eggs"),
}
PRINTER_EGGS = ("basic", "silver", "gold", "diamond", "mythic")

SPRINKLER_COUNTS: dict[str, int] = {
    "none": 0, "basic": 1, "silver": 2, "golden": 3, "diamond": 4, "supreme": 1,
}


def sprinkler_spots(kind: str, spacing: float) -> list[tuple[float, float]]:
    """Where each of them goes, in studs from the middle of them."""
    count, half = SPRINKLER_COUNTS.get(kind, 0), spacing / 2
    if count == 1:
        return [(0.0, 0.0)]
    return [(x * half, z * half) for x, z in ((-1, -1), (1, -1), (1, 1), (-1, 1))[:count]]


STUDS_PER_FLOWER = 4.0


def is_open(field: str, bees: int) -> bool:
    """Whether a hive of this many bees gets into the field: others end up at its gate."""
    return FIELDS.get(field, {}).get("zone", 0) <= bees


def field_extent(name: str) -> tuple[float, float]:
    """Safe gathering area in studs, centered where the route stops.

    Routes leave the camera at different angles per field, so we cannot be
    sure which way the long side runs. Using the short side both ways keeps
    patterns and AI gathering inside the field in any orientation.
    """
    w, d = FIELDS[name]["size"]
    side = min(w, d) * STUDS_PER_FLOWER
    return side, side
