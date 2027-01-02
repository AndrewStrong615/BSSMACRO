"""What works in our own tests but was never tried in Roblox, so the window can say so.

Take a feature out of here once it has worked in the game.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .words import nice

if TYPE_CHECKING:
    from .config import Config

TAG = "Experimental"
NOTE = "Tested offline, but not tried in Roblox yet. Stay near for its first run."

# Whole pages of the window (gui/app.PAGES), with what to say on top of them.
PAGES = {
    "beesmas": NOTE,
    "fieldboost": NOTE,
    "fielditems": NOTE,
    "material": NOTE,
    "machines": "The macro opens and reads these in Roblox, but hasn't used one's items yet. Stay "
                "near for its first run.",
    "mondohop": NOTE,
    "robobear": NOTE,
    "serverhop": NOTE,
    "tadsync": NOTE,
    "team": "Tested between macros on one PC, but not between two PCs or in Roblox yet. Stay near "
            "for its first run.",
    "vichop": "It joins servers and looks for the bee in Roblox, but hasn't met one yet. Stay near "
              "for its first run.",
}
# Hive colors, with what to say beside them.
HIVES = {
    "red": "Red hives are tested offline, but not tried in Roblox yet. Stay near for the first run.",
    "mixed": "Mixed hives are tested offline, but not tried in Roblox yet. Stay near for the first "
             "run. Your fields and nectars stay as they are.",
}
# Single settings, as "Class.name" or "Class.name.key" for one of a set of switches.
SETTINGS = {
    "CollectSettings.dispensers.glue dispenser",
    "CollectSettings.dispensers.honey dispenser",
    "CollectSettings.dispensers.coconut dispenser",
    "CollectSettings.extras.robo pass",
    "CollectSettings.bug_runs.scorpion",
    "CollectSettings.bug_runs.werewolf",
    "CollectSettings.bosses.coconut crab",      # tried 14 times, never beaten
    "QuestSettings.black_bear", "QuestSettings.brown_bear", "QuestSettings.riley_bee",
    "QuestSettings.honey_bee", "QuestSettings.one_time",
    "PlanterSettings.where_gathering", "PlanterSettings.follow_clock", "PlanterTrack.glitter",
    "DiscordSettings.bot_token",
    "FieldSlot.walk",
    "CollectSettings.memory_normal", "CollectSettings.memory_mega", "CollectSettings.memory_extreme",
    "CollectSettings.memory_winter",
}


def is_new(cls: type, name: str, key: str = "") -> bool:
    return ".".join(filter(None, (cls.__name__, name, key))) in SETTINGS


def switched_on(cfg: Config) -> list[str]:
    """What of this is on, for the log: it's the first thing to look at when something
    goes wrong."""
    c = cfg.collect
    out = [name for name, on in (
        (f"Farming {cfg.material.first}", cfg.material.first != "none"),
        ("Auto Field Boost", cfg.field_boost.enabled),
        ("Items while gathering", cfg.field_items.enabled), ("Mondo Hop", cfg.mondo_hop.enabled),
        ("Server Hop", cfg.server_hop.enabled), ("Vic Hop", cfg.vichop.enabled),
        ("Tad Sync", cfg.tad_sync.enabled), ("Robo Bear helpers", cfg.robo_bear.enabled),
        ("Helper accounts", cfg.relay.mode != "off"),
        ("Blender", any(s.item != "none" for s in c.blender)),
        ("Wind Shrine", any(s.item != "none" for s in c.wind_shrine)),
        ("Sticker Printer", c.sticker_printer != "off"),
        ("Sticker Stack", c.sticker_stack != "off"),
        (f"{nice(cfg.ai.hive_color)} hive", cfg.ai.hive_color in HIVES),
        ("Fixed gathering patterns", any(f.walk.name for f in cfg.gather.fields))) if on]
    if c.beesmas_time != "off" and any(c.beesmas.values()):
        out.append("Beesmas stops")
    parts = [c, cfg.quests, cfg.discord]
    if cfg.planters.enabled:
        manual = cfg.planters.mode == "manual"
        out += [name for name, on in (
            ("Planters by the clock", manual and cfg.planters.follow_clock),
            ("Planter Glitter", manual and any(
                t.glitter for cycle in cfg.planters.cycles for t in cycle.tracks)),
            ("Planters where you gather", not manual and cfg.planters.where_gathering)) if on]
    for part in parts:
        for name, value in vars(part).items():
            if isinstance(value, dict):
                out += [nice(k) for k, on in value.items() if on and is_new(type(part), name, k)]
            elif value and is_new(type(part), name):
                out.append(nice(name.replace("_", " ")))
    return out
