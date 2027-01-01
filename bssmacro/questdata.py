"""The quests we can do: who gives them, and what each one asks.

The quest log only shows a quest's name and a bar per objective, so the name
tells most. What each quest asks is Natro Macro's list (GPL-3.0, nm_PolarBear and
the others), from the top bar down. Quests that aren't on it, and those of the
Brown Bear, who makes them up, are understood by their words.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher, get_close_matches

from . import constants

# In Natro's order: whose quests are followed first.
GIVERS = ["polar_bear", "black_bear", "bucko_bee", "riley_bee", "brown_bear", "honey_bee"]

HOUR = 3600
# These two only have a new quest an hour after we got the last one (nm_BlackQuest, nm_BrownQuest).
NEXT_QUEST: dict[str, int] = {"black_bear": HOUR, "brown_bear": HOUR}

QUESTS: dict[str, dict[str, str]] = {
    "polar_bear": {
        "aromatic pie": "collect rose, collect pine tree, kill mantis, kill ladybug",
        "beetle brew": "collect pineapple, collect dandelion, kill ladybug, kill rhino beetle",
        "candied beetles": "collect strawberry, collect blue flower, kill rhino beetle",
        "exotic salad": "collect cactus, collect rose, collect blue flower, collect clover",
        "extreme stir-fry": "collect cactus, collect bamboo, collect dandelion, kill spider, "
            "kill scorpion, kill werewolf",
        "high protein": "collect sunflower, kill mantis, kill scorpion, kill spider",
        "ladybug poppers": "collect blue flower, kill ladybug",
        "mantis meatballs": "collect pine tree, kill mantis",
        "prickly pears": "collect cactus",
        "pumpkin pie": "collect pumpkin, collect sunflower, kill mantis",
        "scorpion salad": "collect rose, kill scorpion",
        "spiced kebab": "collect clover, collect bamboo, kill werewolf",
        "spider pot-pie": "collect mushroom, kill spider",
        "spooky stew": "collect spider, collect mushroom, kill spider, kill werewolf",
        "strawberry skewers": "collect strawberry, collect bamboo, kill scorpion",
        "teriyaki jerky": "collect pineapple, collect spider, kill werewolf",
        "thick smoothie": "collect strawberry, collect pumpkin",
        "trail mix": "collect sunflower, collect pineapple",
        "petal tabbouleh": "collect pineapple, collect strawberry, kill rhino beetle",
        "mashed blooms": "collect pumpkin, collect spider, collect bamboo, kill spider",
    },
    "black_bear": {
        "just white": "collect white",
        "just red": "collect red",
        "just blue": "collect blue",
        "a bit of both": "collect red, collect blue",
        "any pollen": "collect any",
        "the whole lot": "collect red, collect blue, collect white",
        "between the bamboo": "collect blue, collect bamboo",
        "play in the pumpkins": "collect white, collect pumpkin",
        "plundering pineapples": "collect any, collect pineapple",
        "stroll in the strawberries": "collect red, collect strawberry",
        "mid-level mission": "collect spider, collect strawberry, collect bamboo",
        "blue flower bliss": "collect blue flower",
        "delve into dandelions": "collect dandelion",
        "fun in the sunflowers": "collect sunflower",
        "mission for mushrooms": "collect mushroom",
        "leisurely lowlands": "collect sunflower, collect dandelion, "
            "collect mushroom, collect blue flower",
        "triple trek": "collect mountain top, collect pepper, collect coconut",
        "pepper patrol": "collect pepper",
    },
    "bucko_bee": {
        "abilities": "collect any",
        "bamboo": "collect bamboo",
        "bombard": "collect any, kill rhino beetle, ants, ants",
        "booster": "collect any, boost blue",
        "clean-up": "collect blue flower, collect bamboo, collect pine tree",
        "extraction": "collect clover, collect cactus, collect pumpkin",
        "flowers": "collect blue flower",
        "goo": "collect blue",
        "medley": "collect any, collect bamboo, collect pine tree",
        "picnic": "collect blue flower, collect blue, feed blueberry, ants, ants",
        "pine trees": "collect pine tree",
        "pollen": "collect blue",
        "scavenge": "collect blue, collect any, collect blue",
        "skirmish": "collect blue flower, kill rhino beetle",
        "tango": "collect blue, collect any, kill mantis",
        "tour": "collect blue flower, collect bamboo, collect pine tree, "
            "kill rhino beetle, kill mantis",
        # Natro has Pine Tree for the first, but it asks for blue ones of any field: those
        # caught in Clover and Pineapple count for it too, so it comes after them.
        "petals": "petals blue, petals clover, petals pineapple",
    },
    "riley_bee": {
        "abilities": "collect any",
        "booster": "collect any, boost red",
        "clean-up": "collect mushroom, collect strawberry, collect rose",
        "extraction": "collect clover, collect cactus, collect pumpkin",
        "goo": "collect red",
        "medley": "collect any, collect strawberry, collect rose",
        "mushrooms": "collect mushroom",
        "picnic": "collect mushroom, collect strawberry, feed strawberry, ants",
        "pollen": "collect red",
        # Natro has "Defeat ... Mobs" for the first, a newer list (bssmeta.org, Dec 31) Rage Tokens.
        # Where it's pinned its own words say.
        "rampage": "collect any, kill ladybug, ants",
        "roses": "collect rose",
        "scavenge": "collect red, collect any, collect strawberry",
        "skirmish": "collect mushroom, kill ladybug",
        "strawberries": "collect strawberry",
        "tango": "collect red, collect any, kill scorpion",
        "tour": "collect mushroom, collect strawberry, collect rose, kill ladybug, kill scorpion",
        # As with Bucko Bee's: "Catch 340 Red Bloom Petals" is of any field (andrew's log, Dec 25).
        "petals": "petals red, petals clover, petals spider",
    },
    "honey_bee": {"honey hunt": "collect any"},
}

# The Black Bear's line of one-time quests, which goes before those above (the wiki,
# Dec 28). Their titles don't say whose they are. Without numbers ("Pollen Fetcher 5"),
# since _plain drops those; what each asks comes from the words of its bars.
STORY_QUESTS = frozenset("""
sunflower start, dandelion deed, pollen fetcher, red request, into the blue, variety fetcher,
bamboo boogie, cobweb sweeper, leisure loot, white pollen wrangler, pineapple picking,
weed wacker, red blue gold, colorless collection, spirit of springtime, lucky landscaping,
azure adventure, pink pineapples, blue mushrooms, rojo-a-go-go, pumpkin plower,
bouncing around biomes, blue pineapples, rose request, search for the white clover,
stomping grounds, collecting cliffside, mountain meandering, quest of legends, high altitude,
blissfully blue, rouge round-up, white as snow, solo on the stump, colorful craving,
pumpkins please, smorgasbord, white clover redux, strawberry field forever, tasting the sky,
whispy and crispy, walk through the woods, get red-y, one stop on the tip top, pretty pumpkins,
black bear why, bee a star, bamboo boogie bamboo boogaloo, rocky red mountain,
can t without ants, the bee zone, bubble trouble, sweet and sour, rare red clover,
low tier treck, okey-pokey, capsaicin collector, mountain mix, you blue it, getting stumped,
all-whitey then, red delicacy, boss battles, myth in the making
""".replace("\n", " ").strip().split(", "))
# Whose quests we do but can't hand in: one-time quests of givers without a known path.
OTHERS = "others"

# How the Brown Bear shortens fields: "Brown Bear: Sun-Rose-Spide-Pump".
SHORT_FIELDS: dict[str, str] = {
    "sun": "sunflower", "sunf": "sunflower", "dand": "dandelion", "mush": "mushroom",
    "bluf": "blue flower", "clove": "clover", "straw": "strawberry", "spide": "spider",
    "bamb": "bamboo", "pinap": "pineapple", "stump": "stump", "cact": "cactus",
    "pump": "pumpkin", "pine": "pine tree", "rose": "rose", "mount": "mountain top",
    "pepp": "pepper", "coco": "coconut", "red": "red", "blue": "blue", "white": "white",
}
COLOURS = ("red", "blue", "white")
# Where to gather a colour, by how many bees let us in there (Natro).
COLOUR_FIELDS: dict[str, list[tuple[int, str]]] = {
    "red": [(35, "pepper"), (15, "rose"), (5, "strawberry"), (0, "mushroom")],
    "blue": [(15, "pine tree"), (5, "bamboo"), (0, "blue flower")],
    "white": [(10, "pineapple"), (5, "spider"), (0, "sunflower")],
}
# Words in an objective that name a mob.
MOB_WORDS = {"ladybug": "ladybug", "rhino": "rhino beetle", "mantis": "mantis",
             "scorpion": "scorpion", "werewol": "werewolf", "spider": "spider"}
FRUITS = {"blueberr": "blueberry", "strawberr": "strawberry"}


@dataclass
class Objective:
    """``what`` is a field, a colour or "any" to collect; a field whose blooms drop
    petals; a mob or "all" to kill;
    a booster's colour; or a fruit to feed the bees."""

    do: str                     # collect, petals, kill, ants, boost, feed or unknown
    what: str = ""
    done: bool = False
    count: int | None = None    # how much to feed, if the bar says so
    so_far: str = ""            # of bugs or petals: "3/10"
    part: float = 0.0           # how much of it is done, by its bar
    goo: bool = False           # pollen of goo, which gumdrops make
    tokens: str = ""            # not pollen but these: "blue boost", "ability", "blue petal"

    def __str__(self) -> str:
        what = f"{self.what} petals" if self.do == "petals" and self.what in COLOURS else \
            f"{self.tokens} tokens" if self.tokens else \
            "any pollen" if self.what == "any" else self.what
        part = f" ({self.part:.0%})" if 0.005 <= self.part < 1 else ""
        return {"collect": (f"gather in {what}" if what in constants.FIELDS
                            else what if self.what == "any" or self.tokens else f"{what} pollen") + part,
                "petals": (f"catch {what}" if self.what in COLOURS else f"catch petals in {self.what}")
                          + (f" ({self.so_far})" if self.so_far else ""),
                "kill": ("defeat bugs" if what == "all" else f"defeat {what}")
                        + (f" ({self.so_far})" if self.so_far else ""),
                "ants": f"ant challenge{part}", "boost": f"use the {what} field booster",
                "feed": f"feed {what}"}.get(self.do, "something we can't do")


@dataclass
class Quest:
    giver: str
    name: str
    objectives: list[Objective] = field(default_factory=list)
    extra: bool = False         # an event's, next to the one the giver always has
    hand_in: str = ""           # who it goes to, if it's done and one of OTHERS

    @property
    def one_time(self) -> bool:
        return self.giver == OTHERS or self.giver == "black_bear" and self.name in STORY_QUESTS

    @property
    def finished(self) -> bool:
        return all(o.done for o in self.objectives)

    def left_in(self, field: str) -> list[Objective]:
        """What gathering in this field still adds to."""
        colour = constants.FIELDS.get(field, {}).get("color")
        return [o for o in self.left("collect") if o.what in (field, colour, "any")] \
            + [o for o in self.left("petals") if o.what in (field, colour)]

    def left(self, do: str) -> list[Objective]:
        return [o for o in self.objectives if o.do == do and not o.done]


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z\- ]", " ", (text or "").lower()).split())


def read_title(text: str, others: bool = False) -> tuple[str, str] | None:
    """(giver, quest) for "Polar Bear: Aromatic Pie", read by OCR and so with a
    letter wrong here and there. None for a quest of someone else, or with ``others``
    whatever it says."""
    text = " ".join((text or "").split())
    if not text:
        return None
    if _honey_hunt(text):
        return "honey_bee", "honey hunt"
    story = get_close_matches(_plain(text), STORY_QUESTS, n=1, cutoff=0.87)
    if story:
        return "black_bear", story[0]
    # Two words for who gives it, whether or not the colon was read.
    words = re.sub(r"[:;.,]", " ", text).split()
    who = _plain(" ".join(words[:2]))
    known = {g.replace("_", " "): g for g in GIVERS}
    near = get_close_matches(who, known, n=1, cutoff=0.75)
    if not near:
        # With its numbers: nobody tells us when "Part 2" follows, so it needs its own name.
        name = " ".join(re.sub(r"[^a-z0-9\- ]", " ", text.lower()).split())
        return (OTHERS, name) if others and len(name) > 3 else None
    giver, rest = known[near[0]], _plain(" ".join(words[2:]))
    if giver == "brown_bear":       # so that a letter read wrong doesn't make it another quest
        return giver, "-".join(_short_field(part) or part for part in _parts(rest))
    names = QUESTS.get(giver, {})
    quest = get_close_matches(rest, names, n=1, cutoff=0.7)
    return giver, quest[0] if quest else rest


# Quests that count tokens. Live, Dec 26: Booster is "Collect 740 Blue Boost Tokens",
# Medley's first part "Collect 515 Blue Ability Tokens". Bombard is a guess by its name;
# where the quest is pinned its own words say.
TOKENS = {"booster": "boost", "abilities": "ability", "medley": "ability", "bombard": "bomb",
          "rampage": "rage", "honey hunt": "honey"}
COLOUR_OF = {"bucko_bee": "blue", "riley_bee": "red"}
# What a bar may ask us to collect: its words, and our name for the token.
TOKEN_WORDS = r"\b(red boost|blue boost|ability|bomb|focus|haste|melody|inspire|baby love|token link" \
              r"|rage|honey)"


def _honey_hunt(text: str) -> bool:
    return SequenceMatcher(None, "honey hunt", _plain(text)[-10:]).ratio() > 0.8


def of_an_event(text: str) -> bool:
    """"Polar Bear's Beesmas Feast", where the usual ones are "Polar Bear: Trail Mix". Only
    the Honey Bee's usual one may be called that way too: "Honey Bee's Honey Hunt" (the wiki)."""
    return bool(re.match(r"\W*\w+\s+(bear|bee)\W?s\b", (text or "").lower())) and not _honey_hunt(text)


def _parts(name: str) -> list[str]:
    """"blue-mount-bluf", the Brown Bear's short names."""
    return [part for part in re.split(r"[\s\-]+", name) if part]


def _short_field(part: str) -> str | None:
    """The short name that this one is, with a letter wrong; "solo" goes before a single one."""
    return next(iter(get_close_matches(part, [*SHORT_FIELDS, "solo"], n=1, cutoff=0.6)), None)


def from_name(giver: str, name: str) -> list[Objective] | None:
    """What a quest asks by its name alone, or None if that doesn't tell."""
    asked = QUESTS.get(giver, {}).get(name)
    if asked:
        asks = [Objective(*part.split(" ", 1)) for part in asked.split(", ")]
        for ask in asks:
            ask.goo = name == "goo" and ask.do == "collect"
            if ask.do == "collect" and ask.what == "any" and name in TOKENS:
                ask.tokens = f"{COLOUR_OF[giver]} boost" if name == "booster" else TOKENS[name]
            if ask.do == "petals":
                ask.tokens = f"{COLOUR_OF[giver]} petal"
        return asks
    if giver != "brown_bear":
        return None
    out = []
    for part in _parts(name):
        near = _short_field(part)
        if near is None:
            return None
        if near != "solo":
            out.append(Objective("collect", SHORT_FIELDS[near]))
    return out or None


def from_words(text: str) -> Objective:
    """What a bar asks: "Collect 50,000 Pollen from the Sunflower Field.",
    "Collect 250,000,000 Red Pollen.", "Defeat 3 Mantises.", "Feed 25 Blueberries"."""
    t = " ".join((text or "").lower().split())
    fruit = next((f for word, f in FRUITS.items() if word in t), None)
    if "feed" in t and fruit:
        return Objective("feed", fruit)
    boost = re.search(r"\b(red|blue)\b.*\bbooster", t)     # not "Blue Boost Tokens"
    if boost:
        return Objective("boost", boost[1])
    if re.search(r"\bants?\b", t):
        passes = re.search(r"\bpass|\bamulet", t)      # those we can't promise
        return Objective("unknown" if passes else "ants")
    if "petal" in t:
        name = next((f for f in sorted(constants.FIELDS, key=len, reverse=True) if f in t), None)
        colour = re.search(r"\b(red|blue|white)\b", t)
        what = name or (colour[1] if colour else "")
        return Objective("petals", what, tokens=f"{colour[1]} petal" if colour else "petal") \
            if what else Objective("unknown")
    if re.search(r"\b(defeat|kill)", t):
        mob = next((mob for word, mob in MOB_WORDS.items() if word in t), None)
        if not mob and re.search(r"\b(mobs?|monsters?|bugs?|enemies)\b", t):
            mob = "all"
        return Objective("kill", mob) if mob else Objective("unknown")
    token = re.search(TOKEN_WORDS + r" tokens?\b", t)
    if token:
        return Objective("collect", "any", tokens=token[1])
    if fruit and re.search(r"\btokens?\b", t):         # Picnic's; where Natro goes for them
        return Objective("collect", {"blueberry": "blue", "strawberry": "strawberry"}[fruit])
    goo = bool(re.search(r"\bgoo\b", t))
    if "pollen" in t or goo:
        # "Collect 162,500,000 Goo from Blue Flowers" is any blue ones, not that field.
        flowers = re.search(r"\b(red|blue|white) flowers\b", t)
        if flowers and "field" not in t:
            return Objective("collect", flowers[1], goo=goo)
        for name in sorted(constants.FIELDS, key=len, reverse=True):
            if name in t:
                return Objective("collect", name, goo=goo)
        colour = re.search(r"\b(red|blue|white)\b", t)
        where = re.search(r"\bfrom (?:the )?([a-z ]+)", t)
        if where and (not colour or re.search(r"\b(field|patch|forest)\b", t)):
            # A field whose name was read wrong isn't any field.
            name = re.sub(r" (field|patch|forest)\b.*", "", where[1].strip())
            near = get_close_matches(name, constants.FIELDS, n=1, cutoff=0.75)
            return Objective("collect", near[0], goo=goo) if near else Objective("unknown")
        return Objective("collect", colour[1] if colour else "any", goo=goo)
    return Objective("unknown")


def so_far(text: str) -> str:
    """"3/10" of "Defeat 10 Ladybugs. 3/10"."""
    t = digits(text)
    of = re.search(r"(\d+)\s*/\s*(\d+)", t)
    if not of:
        return ""
    asked = re.search(r"\d+", t[:of.end(1)])
    # Live, "5/10" was read as "5/110"; the number it starts with is easier to read.
    return f"{of[1]}/{asked[0] if len(re.findall(r'[0-9]+', t)) > 2 else of[2]}"


def still_going(text: str, part: float) -> float | None:
    """How far "Catch 380 Blue Bloom Petals. 377/380" is, if it surely isn't done yet.
    Live, Dec 26: that bar looked full, and we left with three to go (andrew)."""
    t = digits(text)
    of = re.search(r"(\d+)\s*/\s*(\d+)", t)
    if not of:
        return None
    asked = re.search(r"\d+", t[:of.end(1)])
    have, all_ = int(of[1]), int(of[2])
    if len(re.findall(r"\d+", t)) > 2 and int(asked[0]) != all_:
        return None
    return have / all_ if have < all_ and abs(have / all_ - part) <= 0.05 else None


def says_complete(text: str) -> bool:
    """Whether a pinned bar says that all of the quest is done, and not "Complete 2 Ant
    Challenges"."""
    return not re.search(r"\d", text or "") and from_words(text).do == "unknown" \
        and bool(re.search(r"(?i)\b(completed?|finished|done|return|talk)\b", text or ""))


def hand_in(text: str) -> str:
    """"Black Bear" of "Collect 250,000,000 Blue Pollen. Complete! Talk to Black Bear."."""
    who = re.search(r"(?i)\btalk to (?:the )?([a-z][a-z \-]*[a-z])", " ".join((text or "").split()))
    return who[1].title() if who else ""


def digits(text: str) -> str:
    """With its numbers as digits only: Windows reads "380,000,000" as "380.000.OOO"."""
    return re.sub(r"(?<=\d)[.,]?[\dOo.,]*[\dOo]", lambda m: re.sub("[.,]", "", m[0])
                  .replace("O", "0").replace("o", "0"), text or "")


def amount(text: str, part: float) -> int | None:
    """How many are still to go: "Feed 25 Blueberries to your bees. 5/25" is 20. None
    unless all of it agrees, also with the bar (``part``): what we feed is gone."""
    t = digits(text)
    asked, of = re.search(r"\d+", t), re.search(r"(\d+)\s*/\s*(\d+)", t)
    if not asked or not of:
        return None
    fed, all_ = int(of[1]), int(of[2])
    if int(asked[0]) != all_ or not 0 <= fed < all_ or abs(fed / all_ - part) > 0.05:
        return None
    return all_ - fed


def colour_field(colour: str, bees: int) -> str:
    return next(name for least, name in COLOUR_FIELDS[colour] if bees >= least)


def switched_off(cfg, quest: Quest) -> str:
    """What this quest needs that we may not use, so that it can't be finished."""
    q = cfg.quests
    needs = ["ant passes"] * bool(quest.left("ants") and not q.use_ant_passes) \
        + ["fruit for the bees"] * bool(quest.left("feed") and not q.feed_bees)
    return " and ".join(needs)
