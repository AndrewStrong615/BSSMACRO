"""Settings, loaded from and saved to YAML presets.

Every option has a default, so an empty preset is valid. Unknown keys in a
preset are ignored with a warning, so old presets keep loading.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_args, get_origin, get_type_hints

import yaml

from . import constants, materials
from .fielditems import ITEMS
from .core.scripts import POSITIONS
from .planterdata import FIELD_PLANTERS, PLANTERS
from .questdata import GIVERS

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
APP = bool(getattr(sys, "frozen", False))      # the installed program, not the source code
# The program's own folder is replaced by every update, so its settings live beside it.
_HOME = Path(os.environ.get("LOCALAPPDATA") or Path.home())
DATA_DIR = _HOME / "Honeywise Macro" if APP else ROOT / "data"
PRESET_DIR = DATA_DIR / "presets"
ROUTE_DIR = DATA_DIR / "routes"
PATTERN_DIR = DATA_DIR / "patterns"      # the player's own gathering patterns (core/scripts.py)
TEMPLATE_DIR = DATA_DIR / "templates"
STATE_FILE = DATA_DIR / "state.json"


AI_STYLES = ("smart", "hop")
RELAY_MODES = ("off", "host", "join", "website")
HOP_ROLES = ("alone", "main", "searcher")
TEAM_ROLES = ("main", "helper")
ROBO_ORDERS = ("hard first", "easy first", "by hand")
STICKER_STACK = ("off", "stickers", "tickets", "both")
# When a hotbar item is used: Revolution Macro's five moments, and whenever it's due.
HOTBAR_WHEN = ("in a field", "bag full", "making honey", "going home", "travelling", "any time")
# The fields each bug is fought in (tasks/bugs.py, SPOTS).
BUG_FIELDS = ("ladybug in strawberry", "ladybug in mushroom", "ladybug in clover",
              "rhino beetle in clover", "rhino beetle in blue flower", "rhino beetle in bamboo",
              "rhino beetle in pineapple", "mantis in pineapple", "mantis in pine tree",
              "spider in spider", "scorpion in rose", "werewolf in pumpkin")

# Settings from before gathering became AI only (Dec 2026). Old presets still
# name them; they are dropped without a warning.
RETIRED = {
    "FieldSlot": {"pattern", "size", "width", "rotation", "invert", "shift_x",
                  "shift_z", "drift_check"},
    "GatherSettings": {"drift_tilt"},
    "AIGatherSettings": {"base_pattern", "max_detour", "max_detours_per_minute"},
    "TrainingSettings": {"tune_sizes", "tune_patterns"},
    "PlanterSettings": {"planters"},
    "VicHopSettings": {"fight_seconds", "server_wait_seconds", "download_detector"},
    "QuestSettings": {"follow_quests", "gather_minutes"},
}

# Natro Macro's nectar settings per hive colour (nm_NectarPreset, GPL-3.0): the
# nectars by priority with the percent to keep, and the fields to grow them in.
NECTAR_PRESETS: dict[str, tuple[dict[str, int], tuple[str, ...]]] = {
    "blue": ({"comforting": 70, "motivating": 80, "satisfying": 80, "refreshing": 80,
              "invigorating": 40},
             ("dandelion", "pine tree", "spider", "rose", "sunflower", "pineapple",
              "blue flower", "strawberry", "clover", "cactus", "pepper")),
    "red": ({"invigorating": 70, "refreshing": 80, "motivating": 80, "satisfying": 80,
             "comforting": 40},
            ("cactus", "pepper", "blue flower", "strawberry", "spider", "rose", "sunflower",
             "pineapple", "pumpkin", "dandelion", "bamboo", "pine tree")),
    "white": ({"satisfying": 70, "motivating": 80, "refreshing": 80, "comforting": 80,
               "invigorating": 40},
              ("sunflower", "pineapple", "spider", "rose", "blue flower", "strawberry",
               "dandelion", "bamboo", "pine tree", "clover", "cactus", "pepper")),
}


# Bag % to go home at. The fields' own is 95, as Natro's for all of them, but this
# one ends a trip first. On a white hive (Pineapple, live, Dec 24) leaving at 80
# made more honey than staying with a full bag. Blue ones fill balloons too:
# Natro has 95% and 10 minutes for Pine Tree, Revolution's blue setup 98 and 10.
# Red ones turn pollen into honey on the field: Revolution's red setup has 95 and 10.
BAG_LIMIT = {"blue": 95, "red": 95}
OTHER_BAG_LIMIT = 80

# Where a hive of that colour gathers, the best first: the one that's open to it is
# picked if it gathers in none of its own colour yet. The first ones are Revolution's
# (docs, Set up AI Gather, Dec 2026); Rose and Strawberry come next in red hive
# guides. White and mixed hives have no such list, so theirs stay as they are.
HOME_FIELDS = {"blue": ("pine tree", "bamboo", "blue flower"),
               "red": ("pepper", "rose", "strawberry", "mushroom")}
HOME_MINUTES = 10.0
WALKSPEEDS = 10, 100         # studs/s, far beyond what anybody has


def nectar_goals(hive: str) -> list["NectarGoal"]:
    return [NectarGoal(n, p) for n, p in NECTAR_PRESETS[hive][0].items()]


@dataclass
class PatternCard:
    """A fixed pattern to walk in a field instead of the AI's own way, and how to lay it
    out. Everything but ``name`` starts as the pattern itself wants it."""

    name: str = ""                  # a pattern's file, without .lua ("" = the AI gathers)
    length: float = 0.0             # how long its lanes are, or its size (0 = the pattern's own)
    width: float = 0.0              # how many lanes, or how far across (0 = the pattern's own)
    repetitions: int = 0            # how often it goes round (0 = the pattern's own)
    position: str = ""              # the part of the field it's for ("" = the pattern's own)
    distance: float = -1.0          # studs off the side or corner of that part (-1 = the pattern's own)
    rotation: int = 0               # turned to the right, in steps of 45 degrees
    flip_sides: bool = False        # left for right
    flip_ends: bool = False         # up for down


@dataclass
class FieldSlot:
    """One field in the gather rotation. The AI gathers in it, unless it has a pattern."""

    name: str = "pine tree"
    style: str = ""                 # AI style for this field: smart or hop ("" = the AI tab's style)
    gather_minutes: float = 15.0    # leave the field after this long (0 = whenever the bag is full)
    max_backpack: int = 95          # leave the field at this backpack %
    return_method: str = "walk"     # "walk" (keeps pollen) or "reset" (loses it)
    turn_camera: int = 0            # camera turns ("," / ".") after arriving
    walk: PatternCard = field(default_factory=PatternCard)      # a fixed pattern, if you want one


@dataclass
class GatherSettings:
    fields: list[FieldSlot] = field(default_factory=lambda: [FieldSlot()])
    rotate_fields: bool = True      # move to the next field after each trip
    sprinkler: str = "supreme"
    sprinkler_slot: int = 1
    sprinkler_spacing: float = 6.0  # studs between them, if yours is one of which you place several
    use_dipper: bool = True         # hold left click while gathering
    stuck_timeout: int = 180        # leave if the backpack stops changing
    # Leave-the-field guard: if the pollen counter stops moving this many
    # seconds while walking (collector held), step back the way we came.
    # 0 turns it off.
    field_guard_seconds: float = 6.0
    disable_gathering: bool = False
    fast_pine_return: bool = False


@dataclass
class MaterialSettings:
    """One material to farm before anything else (materials.py)."""

    first: str = "none"             # a name from materials.MATERIALS, or none
    field: str = "auto"             # the field to farm it in: one that drops it, or auto
    stops: bool = True              # also visit the free dispensers that give it
    fights: bool = False            # also fight the bugs and bosses that drop it


@dataclass
class AIGatherSettings:
    hive_color: str = "blue"        # blue, red, white, mixed
    max_fps: int = 10
    model_path: str = ""            # your own ONNX token model (empty = the built-in one)
    eco_mode: bool = False
    show_overlay: bool = False
    studs_per_pixel: float = 0.06   # calibrate with `bssmacro calibrate`
    recenter_seconds: int = 45      # walk back to the field center this often
    min_priority: int = 30          # ignore tokens worth less than this
    full_bag_detour: float = 4.0    # with a nearly full bag, only grab tokens this close
    # Without a trained model (model_path) the simple circle detector mistakes
    # trees and walls for tokens (live, Dec 20: 30+ false detours a trip that
    # walked out of Pine Tree), so detours need a model unless you turn this on.
    circle_detours: bool = False
    # Honey and treat tokens are found by colour (no model needed). Live on
    # pine tree (Dec 21) with a 14-stud reach and re-finding the saturator
    # after every detour, 3 of 3 trips stayed on the field and got home.
    coin_detours: bool = True
    camera_tilt: int = 2            # steps to tilt the camera down for the token view
    overview: bool = True           # look straight down while gathering: most of the field in view, no look-arounds
    overview_pitch: int = 10        # PageUp presses for the overview (10 reaches the top-down limit)
    # Walk over the Precise Bee's rings: all three for a stack of Precision, up
    # to ten; then only the purple one, for a Precise Mark.
    precise: bool = True
    # Pop the blooms that stand in the field and catch the petals they let fly,
    # and catch lobs, the tokens that abilities throw through the air. Both are
    # gone once they land. Lobs come right after Token Links. Blooms come after
    # every token with a name: put before most of them, as until Dec 25, they
    # took one token in five from us (simulator) and kept us in one place.
    blooms: bool = True
    lobs: bool = True
    # On a blue hive: gather near the balloons that float over the field. Most of
    # its honey is pollen they took in from the flowers round them. On a mixed one
    # too, half as much, once it has shown that it makes them.
    balloons: bool = True
    # Keep out of the Coconut Crab's reach. Off: live on Dec 22 it still killed
    # us in both trips, once without being seen at all.
    dodge_crab: bool = False
    # In the field the macro decides where to walk itself, unless a field has
    # a fixed pattern (FieldSlot.walk).
    # "hop": move like top boosters do in their videos (see
    # data/pro_footage/report.md): no lanes, short hops between tokens and
    # clusters, a look round every few seconds, some standing still, and a
    # range that depends on hive colour (red stays central, white roams).
    # "smart" (default): no fixed path at all. Each step goes for the best
    # token in reach, or else to the part of the field we've left longest
    # (its flowers have grown back most), within the field guard's safe box.
    style: str = "smart"            # smart (no fixed path) or hop (pro boost movement)
    hop_reach: float = 16.0         # hop: take tokens up to this many studs away
    hop_length: float = 4.0         # hop: studs per step when no token is in reach
    hop_max_per_minute: int = 20    # hop: token grabs per minute at most
    look_every: float = 4.0         # hop: seconds between looks round (0 = never turn)
    look_steps: int = 1             # hop: 45-degree camera steps per look
    # The Precise Bee's come first, then Token Links, then the rest (andrew,
    # Dec 23): all three rings of a Target Practice collect every ability token
    # on the field, as a link does, and give a stack of Precision on top.
    # Baby Love (pollen x2 for 30 s), Melody (+100% crit power, 30 s) and
    # Inspire (pollen x2 and more, 5 s) give far more than a Focus (+3% crit
    # chance). While one still runs the next is passed over (choose.Buffs).
    token_priority: dict[str, int] = field(default_factory=lambda: {
        "target practice": 200, "precise mark": 200, "token link": 150,
        "blue boost": 100, "red boost": 100, "bear morph": 99, "focus": 95, "haste": 90,
        "coconut": 90, "inspire": 110, "baby love": 140, "melody": 120, "bomb": 60, "bubble": 50,
        "lob": 145, "petal": 80, "bloom": 70,
        "honey": 40, "flame": 40, "treat": 35, "generic": 10,
    })
    # Raise what top players of your hive colour go for (tokens.HIVE_PRIORITY),
    # on top of the list above.
    color_priorities: bool = True   # adjust token priorities for your hive colour


# What these were until Dec 23, 24 and 25, 2026. Every saved preset names them,
# so one that has all of a line just as they were gets the new ones.
OLD_PRIORITIES = ({"target practice": 95, "precise mark": 98, "token link": 75},
                  {"inspire": 85, "baby love": 80, "melody": 70}, {"petal": 142, "bloom": 125})


OLD_BALLOON_WAIT = 20       # ... and this until Dec 25: a blue hive's balloon was left half full


@dataclass
class TrainingSettings:
    """Teaching the macro from its own runs (see bssmacro/training)."""

    record_frames: bool = False     # save gather screenshots to label for the token model
    record_every: float = 4.0       # seconds between saved screenshots
    record_scale: float = 0.5       # shrink saved screenshots (0.5 = half size)
    max_frames: int = 3000          # stop saving once this many are on disk
    log_trips: bool = True          # write every gather trip to data/training/trips.jsonl
    auto_tune: bool = False         # learn which AI style makes honey fastest per field
    tune_styles: str = "smart, hop" # AI styles to compare per field
    explore: float = 0.2            # how often to try a setup that isn't the best yet
    min_trials: int = 2             # trips each setup gets before it is judged


@dataclass
class ConvertSettings:
    convert_balloon: bool = True
    min_minutes: float = 0.0
    max_minutes: float = 30.0
    min_backpack: int = 30
    max_backpack: int = BAG_LIMIT["blue"]
    convert_timeout: int = 300      # give up waiting for honey after this
    # At most this many seconds for the balloon over the hive, as Natro. A blue
    # hive has much of its pollen in there; without one we leave in seconds.
    balloon_wait: int = 600


@dataclass
class HotbarSlot:
    slot: int = 2
    enabled: bool = False
    every_seconds: int = 600
    when: str = "in a field"        # the moment to use it at, if its time is up
    name: str = ""


@dataclass
class FieldBoostSettings:
    """Auto Field Boost, which keeps the first field on the list boosted."""

    enabled: bool = False
    dice_slot: int = 0              # hotbar slot with your Field Dice (not Smooth or Loaded). 0: don't use any
    glitter_slot: int = 0           # hotbar slot with your Glitter. 0: don't use any
    use_booster: bool = False       # go to the free field booster for this field first, whenever it's ready
    dice_limit: int = 50            # most dice in a day (0 = no limit)
    glitter_limit: int = 5          # most glitter in a day (0 = no limit)
    reboost_minutes: float = 12.5   # a boost lasts 15 minutes; add the next one this long after the last
    stop_after_hours: float = 0.0   # no more boosts this long after you press Start (0 = keep going)


@dataclass
class FieldItem:
    item: str = "none"              # one of fielditems.ITEMS
    slot: int = 0                   # the hotbar slot it's in
    again: bool = False             # use another each time its buff is over
    a_day: int = 0                  # most of it in a day (0 = no limit)


@dataclass
class FieldItemSettings:
    """Items to use while gathering."""

    enabled: bool = False
    only_boosted: bool = False      # only while the field we gather in is boosted
    items: list[FieldItem] = field(default_factory=list)


@dataclass
class BlenderSlot:
    item: str = "none"
    amount: int = 1                 # how many to blend at a time (5 minutes each)
    repeat: int = 1                 # how many times (0 = keep going)


@dataclass
class ShrineSlot:
    item: str = "none"
    amount: int = 1                 # how many to donate at a time
    repeat: int = 1                 # how many times (0 = keep going)


@dataclass
class CollectSettings:
    dispensers: dict[str, bool] = field(default_factory=lambda: {
        "wealth clock": True, "glue dispenser": False, "honey dispenser": False,
        "treat dispenser": False, "blueberry dispenser": False,
        "strawberry dispenser": False, "coconut dispenser": False,
        "royal jelly dispenser": False, "ant pass dispenser": False,
    })
    bug_runs: dict[str, bool] = field(default_factory=lambda: {
        "ladybug": False, "rhino beetle": False, "spider": False,
        "mantis": False, "scorpion": False, "werewolf": False,
    })
    # Fought as Natro does. They cost nothing but time (and the pollen in the bag).
    bosses: dict[str, bool] = field(default_factory=lambda: {
        "king beetle": False, "tunnel bear": False, "stump snail": False,
        "commando chick": False, "coconut crab": False,
    })
    boss_baby_love: bool = False    # wait up to 30 s for Baby Love before the King Beetle and Tunnel Bear, for more loot
    snail_minutes: int = 15         # longest fight with the Stump Snail; it keeps its damage (0 = until it's dead)
    chick_minutes: int = 15         # longest fight with the Commando Chick (0 = until it's dead)
    monster_respawn_percent: int = 0  # your Monster Respawn Time bonus in %, so bugs and bosses are visited that much sooner
    bug_kill_seconds: int = 20      # longest fight in one field; it ends sooner once the health bars are gone
    collect_loot: bool = True
    bug_skip: list[str] = field(default_factory=list)   # fields to leave a bug alone in, like "mantis in pine tree"
    bug_wait_minutes: int = 0       # go this much later than a bug is back
    field_boosters: dict[str, bool] = field(default_factory=lambda: {
        "blue field booster": False, "red field booster": False,
        "mountain top booster": False,
    })
    # After using a field booster, read which field it boosted (the game's
    # announcement, bottom right) and gather there for boost_minutes.
    gather_boosted_field: bool = True
    boost_minutes: int = 15
    stagger_boosts: bool = False    # use the next booster only when the boost before it is over
    boost_fields: list[str] = field(default_factory=list)   # boosted fields to gather in; empty = any
    extras: dict[str, bool] = field(default_factory=lambda: {
        "honeystorm": False, "robo pass": False,
    })
    ant_challenge: bool = False     # do the Ant Challenge after picking up the ant pass
    # Plays the whole board. Costs honey: 25K normal, 500K mega, 25M extreme.
    memory_match: dict[str, bool] = field(default_factory=lambda: {
        "normal": False, "mega": False, "extreme": False,
    })
    memory_first: list[str] = field(default_factory=lambda: [
        "super smoothies", constants.MEMORY_OTHER])     # known pairs of these go before other pairs
    memory_skip: list[str] = field(default_factory=list)  # prizes you don't want on any board, like treats, oil
    memory_normal: list[str] = field(default_factory=list)      # the only prizes to go for there; empty = any
    memory_mega: list[str] = field(default_factory=list)
    memory_extreme: list[str] = field(default_factory=list)
    memory_winter: list[str] = field(default_factory=list)
    # These use up your own items, so they do nothing until you fill them in.
    blender: list[BlenderSlot] = field(default_factory=list)
    wind_shrine: list[ShrineSlot] = field(default_factory=list)
    sticker_printer: str = "off"    # the egg to print stickers with, every hour
    sticker_stack: str = "off"      # what to stack: stickers, tickets, or tickets once the stickers run out
    # auto asks Natro Macro's page whether it's Beesmas, as Natro does.
    beesmas_time: str = "auto"      # whether to visit the Beesmas stops: auto (only while the event is on), on or off
    beesmas_interrupt: bool = False  # cut a gather trip short when a Beesmas stop is ready
    beesmas: dict[str, bool] = field(default_factory=lambda: {
        "stockings": False, "beesmas feast": False, "gingerbread house": False,
        "snow machine": False, "candles": False, "samovar": False, "lid art": False,
        "gummy beacon": False, "robo party de-level": False, "honey wreath": False,
        "winter memory match": False,
    })
    honeystorm_seconds: int = 30    # how long to collect honey tokens after summoning
    # Mondo Chick, at the top of each hour. "kill" fights until he is dead or leaves;
    # "buff" hits him for mondo_buff_seconds, for a share in the buff if others beat him.
    mondo: str = "off"              # off, buff or kill
    mondo_buff_seconds: int = 60    # how long to hit him for the buff
    mondo_interrupt: bool = True    # leave a field for him
    mondo_window_minutes: int = 10  # only go if it's at most this many minutes past the hour


@dataclass
class NectarGoal:
    nectar: str = "comforting"
    percent: int = 0                # keep this much of it; 0 = don't care


@dataclass
class PlanterTrack:
    """One planter in a schedule made by hand."""

    planter: str = "plastic"
    field: str = "sunflower"
    hours: float = 0.0              # harvest after this long; 0 = when it's fully grown
    interrupt: bool = False         # cut a gather trip short when this one is due
    glitter: bool = False           # use a Glitter on it, from your bag: it grows 25% faster
    start: float = 0.0              # hours after midnight, for a schedule by the clock


@dataclass
class PlanterCycle:
    tracks: list[PlanterTrack] = field(default_factory=list)


@dataclass
class PlanterSettings:
    """As Revolution Macro's Planters page; see planting.py."""

    enabled: bool = False
    mode: str = "auto"              # auto (nectar goals) or manual (your own schedule)
    # Highest priority first.
    goals: list[NectarGoal] = field(default_factory=lambda: nectar_goals("blue"))
    # The ones the player has. None until they say so: nothing else is ever used.
    allowed_planters: dict[str, bool] = field(default_factory=lambda: dict.fromkeys(PLANTERS, False))
    allowed_fields: dict[str, bool] = field(default_factory=lambda: {
        f: f in NECTAR_PRESETS["blue"][1] for f in FIELD_PLANTERS})
    blocked: list[str] = field(default_factory=list)    # "pesticide in spider": never that pair
    harvest: str = "auto"           # auto, full (fully grown) or hours
    min_hours: float = 1.0
    max_hours: float = 4.0
    build_nectars: int = 3          # planters for nectars below their goal
    maintain_nectars: int = 0       # planters to top up nectars that reached it
    # Natro's "Gather Field Nectar Sipping" (automatic only): a nectar of a field we
    # gather in is grown there, allowed or not, so the bees sip more of it.
    where_gathering: bool = False
    auto_loot: bool = True          # walk over what a harvested planter drops
    # Harvest every planter that's out, grown or not, and place none until this is
    # off again. Also works with planters switched off.
    bring_home: bool = False
    # Your own schedule goes by the PC's clock and repeats every day, each planter at its
    # own time. Off: every cycle goes through its planters in order.
    follow_clock: bool = False
    cycles: list[PlanterCycle] = field(default_factory=lambda: [
        PlanterCycle() for _ in range(3)])


@dataclass
class QuestSettings:
    polar_bear: bool = False
    bucko_bee: bool = False
    riley_bee: bool = False
    black_bear: bool = False
    brown_bear: bool = False
    honey_bee: bool = False
    # One-time quests of everyone else, like the Mother and Science Bear. No path to them
    # is known, so those get done but not handed in.
    one_time: bool = False
    do_quests: bool = True          # do what the quests ask: gather, beat bugs, use field boosters. Off: only visit the givers
    gather_interrupt: bool = False  # leave a field early when bugs for a quest are back
    use_ant_passes: bool = False    # do the Ant Challenge for quests that ask for ants. Uses your ant passes
    buy_ant_passes: bool = False    # with no pass left, buy one for such a quest. Costs tickets
    feed_bees: bool = False         # feed the fruit a quest asks for. Uses your blueberries and strawberries
    gumdrop_slot: int = 0           # hotbar slot with your gumdrops, used every 5 seconds while a quest wants goo. 0: don't use any
    read_minutes: float = 5.0       # how often to read the quest log
    visit_minutes: int = 20         # how often to visit the givers when the quest log isn't read
    # Higher goes first.
    priority: dict[str, int] = field(default_factory=lambda: {
        g.replace("_", " "): 0 for g in GIVERS})


@dataclass
class VicHopSettings:
    enabled: bool = False
    # Fields to look for it in. Those your hive is too small for are left out.
    fields: list[str] = field(default_factory=lambda: [
        "pepper", "mountain top", "rose", "cactus", "spider", "clover"])
    max_servers: int = 30           # servers to try, then back to everything else
    every_minutes: int = 60         # from the end of one hunt to the start of the next
    hop_timeout_seconds: int = 45   # try another server if one hasn't loaded by then
    # With more than one account (team.py): searchers find the bee, the main one kills it.
    role: str = "alone"             # alone, main or searcher
    hop_meanwhile: bool = False     # the main account also hops by itself, instead of only when one is found


@dataclass
class MondoHopSettings:
    """Mondo Chick on one public server after the other, in the first 14 minutes of the hour."""

    enabled: bool = False
    loot_seconds: int = 30          # how long to collect what he drops, 15 to 60
    hop_timeout_seconds: int = 45   # try another server if one hasn't loaded by then
    # With more than one account: searchers begin the fights, the main one joins them and loots.
    role: str = "alone"             # alone, main or searcher


@dataclass
class ServerHopSettings:
    """Goes through public servers and pauses the macro on one. Nothing else runs meanwhile."""

    enabled: bool = False
    stop_at_night: bool = True      # pause where it's night; off pauses on every server
    join_empty: bool = False        # the emptiest servers first
    max_hops: int = 0               # pause after this many servers by day (0 = no limit)
    hop_timeout_seconds: int = 45


@dataclass
class RelaySettings:
    """How this account reaches the player's other ones (relay.py)."""

    mode: str = "off"               # off, host, join or website
    name: str = ""                  # what the others see this account as
    code: str = ""                  # who has it is in
    address: str = ""               # of the hosting account, to join it
    site: str = ""                  # a website of your own to meet at
    port: int = 8766


@dataclass
class TadSyncSettings:
    """Helpers gather in the field that the main account has boosted."""

    enabled: bool = False
    role: str = "main"              # main or helper
    reset_to_field: bool = False    # a helper leaves its field by a reset, which loses its bag
    # The main account's Glitter, on fields that a booster picked. Its slot and the most a
    # day are Auto Field Boost's.
    glitter_extend: bool = False
    glitter_fields: list[str] = field(default_factory=list)     # only these; empty = any
    glitter_before: int = 70        # seconds before the boost is over
    glitter_stay: bool = False      # don't leave the field while it's nearly time


@dataclass
class RoboBearSettings:
    """Helpers gather in the fields of Robo Bear's quests, while you play the challenge."""

    enabled: bool = False
    role: str = "main"              # main or helper
    order: str = "hard first"       # hard first, easy first or by hand
    threshold: int = 80             # on to the next field once a quest is this far, in %
    helpers_per_field: int = 2
    any_field: str = "mushroom"     # for quests that take any pollen, or goo
    white_field: str = "dandelion"
    red_field: str = "mushroom"
    blue_field: str = "blue flower"
    reset_to_field: bool = True     # a helper leaves its field by a reset, which loses its bag


def shared_link(link: str) -> str | None:
    """The code in a private server's link as Roblox writes it now: /share?code=...&type=Server."""
    m = re.search(r"/share(?:-links)?/?\?(?=\S*\btype=Server\b)\S*?\bcode=([\w-]+)", link or "", re.I)
    return m[1] if m else None


def private_link_code(link: str) -> str | None:
    """The code in a private server's link, the old kind or the new."""
    m = re.search(r"privateServerLinkCode=([\w-]+)", link or "", re.I)
    return m[1] if m else shared_link(link)


@dataclass
class ReconnectSettings:
    enabled: bool = True
    private_server_link: str = ""
    fallback_public: bool = True    # join a public server when the private one keeps failing
    hive_slot: int = 6              # 1..6, counted from the ramp (1 is closest)
    claim_method: str = "walk"      # "walk" or "any"
    check_seconds: int = 15
    scheduled_restart_hours: float = 0.0


@dataclass
class DiscordSettings:
    webhook_url: str = ""
    hourly_report: bool = True
    ping_user_id: str = ""
    send_screenshots: bool = True
    pings: dict[str, bool] = field(default_factory=lambda: {    # what to ping for
        "disconnect": True, "failed rejoin": True, "too many errors": True,
        "lost planter": False, "death": False})
    # Two-way bot (see bssmacro/discord_bot.py): control the macro from Discord.
    bot_token: str = ""
    bot_channel_id: str = ""
    bot_allowed_users: list[str] = field(default_factory=list)  # plus ping_user_id
    # Channels the bot posts these in; everything else, and these without one, goes
    # to the webhook, or to bot_channel_id if there's none.
    reports_channel_id: str = ""
    problems_channel_id: str = ""


@dataclass
class DashboardSettings:
    enabled: bool = True            # live view at http://localhost:<port>
    port: int = 8765
    lan: bool = False               # allow phones on your Wi-Fi (needs the key from the log)
    remote: bool = False            # show it on our website too, for who has the passcode
    remote_picture: bool = True     # and the game's picture, while somebody looks
    site: str = ""                  # a website of your own instead of ours (see docs/WATCH.md)


@dataclass
class HotkeySettings:
    start: str = "f1"
    pause: str = "f2"
    stop: str = "f3"
    # Send a helper account to the field picked as its next. Empty: no key.
    helper_1: str = ""
    helper_2: str = ""
    helper_3: str = ""


@dataclass
class CharacterSettings:
    walkspeed: float = 28.0         # your speed without buffs, studs/s
    hive_bees: int = 35             # some routes go through bee-gated zones
    reset_wait: float = 8.0         # seconds to respawn after a reset
    reset_turn_offset: int = 0      # extra 45-degree turns after facing the hive
                                    # (set 4 if routes run backwards)
    camera_pitch: int = 6           # PageUp steps from the lowest camera after a reset (-1: leave it)
    haste_compensation: bool = True  # read haste stacks from the buff bar and walk patterns shorter
    move_method: str = "cannon"     # cannon or walk, for far fields that have both
    has_parachute: bool = True
    has_glider: bool = False
    shift_lock: bool = False
    key_delay: float = 0.03
    amulet_popup: str = "keep_old"  # keep_old: close amulet reward popups with Keep Old; leave


@dataclass
class CaptureSettings:
    backend: str = "auto"           # auto, mss, pil
    window_title: str = "Roblox"
    backpack_offset: tuple[int, int] = (62, 6)   # meter pixel: right of center, down
    always_on_top: bool = True      # keep the macro window above Roblox
    theme: str = "dark"             # the window's colours: dark or light
    own_pictures: bool = True       # keep a few of the fields while gathering, for the window
    debug_screenshots: bool = False


@dataclass
class Config:
    gather: GatherSettings = field(default_factory=GatherSettings)
    material: MaterialSettings = field(default_factory=MaterialSettings)
    ai: AIGatherSettings = field(default_factory=AIGatherSettings)
    training: TrainingSettings = field(default_factory=TrainingSettings)
    convert: ConvertSettings = field(default_factory=ConvertSettings)
    hotbar: list[HotbarSlot] = field(default_factory=lambda: [
        HotbarSlot(slot=i) for i in range(2, 8)])
    field_boost: FieldBoostSettings = field(default_factory=FieldBoostSettings)
    field_items: FieldItemSettings = field(default_factory=FieldItemSettings)
    collect: CollectSettings = field(default_factory=CollectSettings)
    planters: PlanterSettings = field(default_factory=PlanterSettings)
    quests: QuestSettings = field(default_factory=QuestSettings)
    vichop: VicHopSettings = field(default_factory=VicHopSettings)
    mondo_hop: MondoHopSettings = field(default_factory=MondoHopSettings)
    server_hop: ServerHopSettings = field(default_factory=ServerHopSettings)
    relay: RelaySettings = field(default_factory=RelaySettings)
    tad_sync: TadSyncSettings = field(default_factory=TadSyncSettings)
    robo_bear: RoboBearSettings = field(default_factory=RoboBearSettings)
    reconnect: ReconnectSettings = field(default_factory=ReconnectSettings)
    discord: DiscordSettings = field(default_factory=DiscordSettings)
    dashboard: DashboardSettings = field(default_factory=DashboardSettings)
    hotkeys: HotkeySettings = field(default_factory=HotkeySettings)
    character: CharacterSettings = field(default_factory=CharacterSettings)
    capture: CaptureSettings = field(default_factory=CaptureSettings)

    def use_hive(self, colour: str) -> None:
        """Set everything that depends on the hive's colour. Fields are only
        changed for a blue or red hive that gathers in none of its colour."""
        self.ai.hive_color = colour
        self.convert.max_backpack = BAG_LIMIT.get(colour, OTHER_BAG_LIMIT)
        if colour in NECTAR_PRESETS:
            self.planters.goals = nectar_goals(colour)
            allowed = NECTAR_PRESETS[colour][1]
            self.planters.allowed_fields = {f: f in allowed for f in FIELD_PLANTERS}
        if colour == "blue":
            self.convert.convert_balloon = True
        if colour in HOME_FIELDS:
            if not any(constants.FIELDS.get(f.name, {}).get("color") == colour
                       for f in self.gather.fields):
                self.gather.fields[:] = [FieldSlot(name=next(
                    n for n in HOME_FIELDS[colour] if constants.is_open(n, self.character.hive_bees)))]
            for f in self.gather.fields:
                if f.name == HOME_FIELDS[colour][0]:
                    f.gather_minutes, f.max_backpack = HOME_MINUTES, BAG_LIMIT[colour]

    # ----------------------------------------------------------------- io
    def to_dict(self) -> dict[str, Any]:
        return _to_plain(dataclasses.asdict(self))

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Config":
        return _build(cls, data or {}, "config")

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Never half a file, also when the PC goes off while it's written.
        part = path.with_name(path.name + ".part")
        part.write_text(yaml.safe_dump(self.to_dict(), sort_keys=False), encoding="utf-8")
        os.replace(part, path)

    @classmethod
    def load(cls, path: str | Path, wrong: list[str] | None = None) -> "Config":
        """The settings in a file. One that can't be what the file says keeps its default,
        and its name goes on ``wrong``."""
        path = Path(path)
        if not path.exists():
            log.info("No preset at %s, using defaults", path)
            return cls()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ValueError("there are no settings in it")
        bad: list[str] = []
        cfg = cls.from_dict(_without_wrong(cls, data, "", bad))
        if bad:
            log.warning("Not right in %s, so back to normal: %s", path.name, ", ".join(bad))
        if wrong is not None:
            wrong += bad
        return cfg

    def out_of_reach(self) -> list[str]:
        """What's switched on but needs more bees than the hive has. It's left out."""
        c = self.collect
        wanted = [("the Stump Snail", "stump", c.bosses.get("stump snail")),
                  ("the Coconut Crab", "coconut", c.bosses.get("coconut crab")),
                  ("Mondo Chick", "mountain top", c.mondo != "off" or self.mondo_hop.enabled),
                  *((f"the {boss}", field, c.field_boosters.get(boss)) for boss, field in
                    (("mountain top booster", "mountain top"),))]
        material = materials.farmed(self)
        if material:
            fields = [self.material.field] if self.material.field in material.fields else material.fields
            lowest = min(fields, key=lambda f: constants.FIELDS[f]["zone"])
            wanted.append((f"Farming {self.material.first}", lowest, True))
        return [f"{what} needs {constants.FIELDS[field]['zone']} bees"
                for what, field, on in wanted
                if on and not constants.is_open(field, self.character.hive_bees)]

    def _team_problems(self) -> list[str]:
        """What's wrong with how several accounts work together."""
        from . import constants

        out = []
        tad, robo = self.tad_sync, self.robo_bear
        if self.relay.mode not in RELAY_MODES:
            out.append(f"relay.mode must be {', '.join(RELAY_MODES)}, not '{self.relay.mode}'.")
        for part, name in ((self.vichop, "Vicious Bee"), (self.mondo_hop, "Mondo Hop")):
            if part.role not in HOP_ROLES:
                out.append(f"The {name} role must be {', '.join(HOP_ROLES)}.")
        if tad.role not in TEAM_ROLES or robo.role not in TEAM_ROLES:
            out.append("The Tad Sync and Robo Bear roles must be main or helper.")
        together = [n for n, on in (("Tad Sync", tad.enabled), ("Robo Bear helpers", robo.enabled),
                                    ("the Vicious Bee hunt", self.vichop.enabled),
                                    ("Mondo Hop", self.mondo_hop.enabled),
                                    ("Server Hop", self.server_hop.enabled)) if on]
        if (tad.enabled or robo.enabled) and len(together) > 1:
            out.append(f"One account can't do {' and '.join(together)} at the same time.")
        if self.relay.mode == "off" and (tad.enabled or robo.enabled or any(
                p.enabled and p.role != "alone" for p in (self.vichop, self.mondo_hop))):
            out.append("Connect your accounts first, under Helper accounts.")
        if tad.enabled and tad.glitter_extend and not self.field_boost.glitter_slot:
            out.append("Extending a boost needs Glitter's hotbar slot, under Auto Field Boost.")
        if not 10 <= tad.glitter_before <= 600:
            out.append("Glitter goes on 10 to 600 seconds before a boost is over.")
        if robo.order not in ROBO_ORDERS:
            out.append(f"The order for Robo Bear must be {', '.join(ROBO_ORDERS)}.")
        if not 1 <= robo.threshold <= 100 or not 1 <= robo.helpers_per_field <= 11:
            out.append("Robo Bear helpers move on at 1 to 100%, with 1 to 11 in a field.")
        for name in (robo.any_field, robo.white_field, robo.red_field, robo.blue_field,
                     *tad.glitter_fields):
            if name not in constants.FIELDS:
                out.append(f"Unknown field '{name}'.")
        return out

    def _field_item_problems(self) -> list[str]:
        out, lines = [], [i for i in self.field_items.items if i.item != "none"]
        out += [f"The macro doesn't know how long '{i.item}' lasts. It knows: {', '.join(ITEMS)}."
                for i in lines if i.item not in ITEMS]
        if not self.field_items.enabled:
            return out
        if not lines:
            out.append("Items while gathering needs at least one item.")
        names = [i.item for i in lines]
        out += [f"{name.capitalize()} is on the list of Items while gathering twice." for name in ITEMS if names.count(name) > 1]
        taken = {i.slot: f"{i.name or 'a timer'} under Hotbar items" for i in self.hotbar if i.enabled}
        if self.quests.gumdrop_slot:
            taken[self.quests.gumdrop_slot] = "gumdrops"
        if self.field_boost.enabled:
            taken |= {self.field_boost.dice_slot: "Field Dice", self.field_boost.glitter_slot: "Glitter"}
        if self.gather.sprinkler != "none":
            taken[self.gather.sprinkler_slot] = "the sprinkler"
        for i in lines:
            if not 1 <= i.slot <= 7:
                out.append(f"Fill in the hotbar slot of your {i.item}, 1 to 7, under Items while gathering.")
            elif i.slot in taken:
                out.append(f"Hotbar slot {i.slot} can't have both {taken[i.slot]} and {i.item}.")
            else:
                taken[i.slot] = i.item
            if i.a_day < 0:
                out.append(f"The most {i.item} in a day can't be below 0.")
        return out

    def validate(self) -> list[str]:
        """Return human-readable problems; empty means the config is usable."""
        problems = []
        if not self.gather.fields and not self.gather.disable_gathering:
            problems.append("Add at least one gather field or disable gathering.")
        for slot in self.gather.fields:
            if slot.name not in constants.FIELDS:
                problems.append(f"Unknown field '{slot.name}'.")
            elif not constants.is_open(slot.name, self.character.hive_bees):
                problems.append(
                    f"{slot.name.title()} opens at {constants.FIELDS[slot.name]['zone']} bees, and "
                    f"you've set {self.character.hive_bees}. Pick another field, or correct your "
                    "bees under Your hive.")
            if slot.style not in ("",) + AI_STYLES:
                problems.append(f"AI style for {slot.name} must be smart or hop, not '{slot.style}'.")
            if slot.return_method not in ("reset", "walk"):
                problems.append(f"Return method for {slot.name} must be reset or walk.")
            card = slot.walk
            if card.position and card.position not in POSITIONS:
                problems.append(f"{slot.name.title()}'s pattern can't be at '{card.position}'.")
            if not (0 <= card.length <= 200 and 0 <= card.width <= 200 and 0 <= card.repetitions <= 50
                    and -1 <= card.distance <= 100 and 0 <= card.rotation <= 7):
                problems.append(f"The pattern of {slot.name.title()} has a size or turn that's out of range.")
            if slot.gather_minutes < 0:
                problems.append(f"The time in {slot.name.title()} can't be below 0.")
        if self.material.first not in (materials.NONE, *materials.MATERIALS):
            problems.append(f"The macro can't farm '{self.material.first}'. It knows: "
                            + ", ".join(materials.MATERIALS) + ".")
        if self.material.field != materials.AUTO and self.material.field not in constants.FIELDS:
            problems.append(f"Unknown field '{self.material.field}'.")
        if not 0 <= self.gather.sprinkler_spacing <= 60:
            problems.append("Sprinklers stand 0 to 60 studs apart.")
        if self.gather.sprinkler not in constants.SPRINKLER_COUNTS:
            problems.append(f"Unknown sprinkler '{self.gather.sprinkler}'.")
        if not 1 <= self.reconnect.hive_slot <= 6:
            problems.append("Hive slot must be 1 to 6.")
        link = self.reconnect.private_server_link.strip()
        if link and not private_link_code(link):
            problems.append("The private server link has no code in it that Roblox would take. Copy it again "
                            "from the server's Configure page, or leave it empty for a public server.")
        low, high = WALKSPEEDS
        if not low <= self.character.walkspeed <= high:
            problems.append(f"Your walk speed can't be {self.character.walkspeed:g}. Look it up in the game's "
                            "settings while you have no haste, and fill it in under Your hive.")
        if not 1 <= self.character.hive_bees <= 50:
            problems.append(f"You can't have {self.character.hive_bees} bees. Fill in 1 to 50 under Your hive.")
        if self.gather.sprinkler != "none" and not 1 <= self.gather.sprinkler_slot <= 7:
            problems.append("The sprinkler's hotbar slot is 1 to 7.")
        if self.collect.mondo not in ("off", "buff", "kill"):
            problems.append(f"collect.mondo must be off, buff or kill, not '{self.collect.mondo}'")
        if self.server_hop.enabled and (self.vichop.enabled or self.mondo_hop.enabled):
            problems.append("Server Hop can't run together with the Vicious Bee hunt or Mondo Hop.")
        if self.server_hop.max_hops < 0:
            problems.append("Server Hop's number of servers can't be below 0.")
        if not 15 <= self.mondo_hop.loot_seconds <= 60:
            problems.append("Mondo Hop collects loot for 15 to 60 seconds.")
        problems += self._team_problems()
        for item in self.hotbar:
            if item.when not in HOTBAR_WHEN:
                problems.append(f"A hotbar item is used {', '.join(HOTBAR_WHEN)}, "
                                f"not '{item.when}'.")
        boost = self.field_boost
        slots = [s for s in (boost.dice_slot, boost.glitter_slot) if s]
        if boost.enabled:
            if not slots and not boost.use_booster:
                problems.append("Auto Field Boost needs a hotbar slot with Field Dice or "
                                "Glitter, or the free booster.")
            if any(not 1 <= s <= 7 for s in slots) or len(set(slots)) < len(slots) \
                    or self.gather.sprinkler_slot in slots:
                problems.append("Auto Field Boost needs hotbar slots of 1 to 7, one each for "
                                "Field Dice and Glitter, and not the sprinkler's.")
            if not 8 <= boost.reboost_minutes <= 15:
                problems.append("Auto Field Boost adds a boost every 8 to 15 minutes.")
            if min(boost.dice_limit, boost.glitter_limit, boost.stop_after_hours) < 0:
                problems.append("Auto Field Boost's limits can't be below 0.")
        problems += self._field_item_problems()
        for name in self.collect.bug_skip:
            if name not in BUG_FIELDS:
                problems.append(f"No bug to skip is called '{name}'.")
        for slots, known, where in (
                (self.collect.blender, constants.BLENDER_ITEMS, "blender"),
                (self.collect.wind_shrine, constants.SHRINE_ITEMS, "wind shrine")):
            for item in slots:
                if item.item != "none" and item.item not in known:
                    problems.append(f"The {where} doesn't take '{item.item}'.")
                elif item.amount < 1 or item.repeat < 0:
                    problems.append(f"The {where} needs an amount of 1 or more, "
                                    "and a repeat of 0 or more.")
        skip = {n.lower() for n in self.collect.memory_skip}
        only = {b: {n.lower() for n in getattr(self.collect, f"memory_{b}")}
                for b in constants.MEMORY_PRIZES}
        first = {n.lower() for n in self.collect.memory_first} - {constants.MEMORY_OTHER}
        for name in sorted(skip.union(first, *only.values()) - set(constants.MEMORY_ITEMS)):
            problems.append(f"Memory match has no '{name}'. It has: "
                            + ", ".join(constants.MEMORY_ITEMS) + ".")
        for board, names in only.items():
            if names and names <= skip:
                problems.append(f"Every prize picked for the {board} memory match is also "
                                "one you never want.")
        if self.collect.sticker_printer not in ("off", *constants.PRINTER_EGGS):
            problems.append(f"The sticker printer takes no '{self.collect.sticker_printer}' egg.")
        if self.collect.beesmas_time not in ("auto", "on", "off"):
            problems.append("collect.beesmas_time must be auto, on or off.")
        if self.collect.sticker_stack not in STICKER_STACK:
            problems.append("collect.sticker_stack must be " + ", ".join(STICKER_STACK) + ".")
        if self.ai.style not in AI_STYLES:
            problems.append(f"AI style must be smart or hop, not '{self.ai.style}'.")
        if self.character.amulet_popup not in ("keep_old", "leave"):
            problems.append("character.amulet_popup must be keep_old or leave.")
        if self.character.move_method not in ("cannon", "walk"):
            problems.append("Move method must be cannon or walk.")
        pl = self.planters
        if pl.mode not in ("auto", "manual") or pl.harvest not in ("auto", "full", "hours"):
            problems.append("planters.mode must be auto or manual, and planters.harvest "
                            "auto, full or hours.")
        if sorted(g.nectar for g in pl.goals) != sorted(NECTAR_PRESETS["white"][0]):
            problems.append("planters.goals must name each of the five nectars once.")
        if not 1 <= pl.build_nectars <= 3 or not 0 <= pl.maintain_nectars <= 3 - pl.build_nectars:
            problems.append("Build (1 to 3) and maintain nectars can't be more than 3 together.")
        for t in (t for c in pl.cycles for t in c.tracks):
            if t.planter not in PLANTERS or t.field not in FIELD_PLANTERS:
                problems.append(f"Unknown planter or field: {t.planter} in {t.field}.")
            if not 0 <= t.start < 24:
                problems.append("A planter's start must be from 0 to 24 hours after midnight.")
        return problems


def _to_plain(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_to_plain(v) for v in value]
    if isinstance(value, list):
        return [_to_plain(v) for v in value]
    if isinstance(value, dict):
        return {k: _to_plain(v) for k, v in value.items()}
    return value


def _without_wrong(tp: Any, value: Any, where: str, bad: list[str]) -> Any:
    """``value`` without the parts that can't be what ``tp`` says, which go on ``bad``: one
    setting edited by hand or cut short mustn't cost the others, or stop a run later."""
    origin, args = get_origin(tp), get_args(tp)
    if dataclasses.is_dataclass(tp):
        hints, out = get_type_hints(tp), {}
        for key, v in value.items():
            at = f"{where}.{key}".strip(".")
            if key not in hints:            # an old name, which _build knows, or nothing
                out[key] = v
            elif _can_be(hints[key], v):
                out[key] = _without_wrong(hints[key], v, at, bad)
            elif v is not None or not _takes_none(hints[key]):
                bad.append(at)
        return out
    if origin is list:
        bad += [f"{where} {i}" for i, v in enumerate(value, 1) if not _can_be(args[0], v)]
        return [_without_wrong(args[0], v, where, bad) for v in value if _can_be(args[0], v)]
    if origin is dict:
        bad += [f"{where}.{k}" for k, v in value.items() if not _can_be(args[1], v)]
        return {k: _without_wrong(args[1], v, where, bad) for k, v in value.items() if _can_be(args[1], v)}
    if tp in (int, float):
        return tp(float(value))
    return value


def _takes_none(tp: Any) -> bool:
    """Whether nothing at all after its name is fine: then it's all defaults, or empty."""
    return dataclasses.is_dataclass(tp) or get_origin(tp) in (list, dict)


def _can_be(tp: Any, value: Any) -> bool:
    origin = get_origin(tp)
    if dataclasses.is_dataclass(tp) or origin is dict:
        return isinstance(value, dict)
    if origin in (list, tuple):
        return isinstance(value, (list, tuple)) and (origin is list or len(value) == len(get_args(tp)))
    if tp is bool:
        return isinstance(value, bool)
    if tp in (int, float):
        try:
            return not isinstance(value, bool) and math.isfinite(float(value))
        except (TypeError, ValueError, OverflowError):
            return False
    return value is not None or tp is not str


def _build(cls: type, data: dict[str, Any], where: str):
    hints = get_type_hints(cls)
    known = {f.name for f in dataclasses.fields(cls)}
    obj = cls()
    retired = RETIRED.get(cls.__name__, ())
    for key, value in data.items():
        if key in retired:
            continue
        if cls is HotbarSlot and key == "only_while_gathering":     # until Dec 28, 2026
            if "when" not in data:
                obj.when = "in a field" if value else "any time"
            continue
        if cls is DiscordSettings and key == "critical_pings":      # until Dec 28, 2026
            if not value and "pings" not in data:
                obj.pings = dict.fromkeys(obj.pings, False)
            continue
        if cls is AIGatherSettings and key == "style" and value == "pattern":
            value = "smart"     # the old pattern-plus-detours style is gone
        if key not in known:
            log.warning("Ignoring unknown setting %s.%s", where, key)
            continue
        coerced = _coerce(hints[key], value, f"{where}.{key}")
        if cls is ConvertSettings and key == "balloon_wait" and coerced == OLD_BALLOON_WAIT:
            continue
        current = getattr(obj, key)
        if isinstance(current, dict) and isinstance(coerced, dict):
            for old in OLD_PRIORITIES if key == "token_priority" else ():
                named = [coerced[k] == v for k, v in old.items() if k in coerced]
                if len(named) > 1 and all(named):
                    coerced = {k: v for k, v in coerced.items() if k not in old}
            # Merge so a preset that names a few keys keeps the other defaults.
            current.update(coerced)
        else:
            setattr(obj, key, coerced)
    return obj


def _coerce(tp: Any, value: Any, where: str) -> Any:
    origin = get_origin(tp)
    if dataclasses.is_dataclass(tp):
        return _build(tp, value or {}, where)
    if origin is list:
        (inner,) = get_args(tp)
        return [_coerce(inner, v, f"{where}[]") for v in (value or [])]
    if origin is tuple:
        # Cast each item to its declared type, so a value saved as 62.0 by
        # the settings window loads back as the int 62.
        args = [a for a in get_args(tp) if a is not Ellipsis]
        if args and len(args) == len(value):
            return tuple(int(round(float(v))) if a is int else a(v)
                         for a, v in zip(args, value))
        return tuple(value)
    if origin is dict:
        return dict(value or {})
    if tp is float and isinstance(value, int):
        return float(value)
    return value
