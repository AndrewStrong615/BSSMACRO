"""What the search over the window finds: every page, setting, button and thing to pick.

Settings come by themselves from the forms. What a page draws by hand is listed in
``BY_HAND``, by the words it has on the screen; ``tests/test_gui.py`` goes over every page
for something that can't be found.
"""

from __future__ import annotations

import dataclasses
import difflib
import re
from collections.abc import Iterable
from dataclasses import dataclass

from .. import constants, materials
from ..planterdata import FIELD_PLANTERS, NECTAR_FIELDS, PLANTERS
from ..words import nice
from . import forms, patterns


@dataclass(frozen=True)
class Thing:
    """Something to find. ``key`` is a setting's (see ``Form.rows``), or what's written on
    the screen. ``part`` is the fold or tab it's in."""

    name: str
    page: str
    key: str = ""
    about: str = ""
    also: str = ""                  # other words for it
    options: tuple[str, ...] = ()
    where: str = ""                 # the fold or tab it's in, to say in the list
    part: str = ""                  # the same, for the page to open
    instead: str = ""               # what to show while it isn't on the page ...
    hint: str = ""                  # ... and what to do to get it there


# Words people look for that aren't on the screen, by a setting's name.
ALSO = {
    "walkspeed": "movespeed movement speed run faster slow ws",
    "hive_bees": "bee count number of bees zone gate",
    "sprinkler": "basic silver golden diamond supreme saturator",
    "sprinkler_slot": "saturator hotbar",
    "move_method": "transport cannon red",
    "return_method": "go back",
    "max_backpack": "backpack full pollen capacity container convert percent",
    "convert_balloon": "blessing hive balloon",
    "balloon_wait": "blessing hive balloon",
    "use_dipper": "tool scooper wand click autoclick",
    "disable_gathering": "stop farming only jobs",
    "style": "smart hop pathing movement",
    "precise": "precision crosshair target mark",
    "token_priority": "tokens abilities link focus haste inspire",
    "color_priorities": "colour tokens",
    "blooms": "petals flowers",
    "model_path": "onnx detector",
    "auto_tune": "learning machine train",
    "reset_wait": "die respawn",
    "camera_pitch": "zoom view angle",
    "private_server_link": "vip server join url",
    "enabled": "switch on enable",
    "scheduled_restart_hours": "restart daily",
    "hive_slot": "claim my hive number",
    "webhook_url": "discord messages notifications",
    "ping_user_id": "mention notify me",
    "pings": "mention notify notifications alerts",
    "hourly_report": "stats honey per hour",
    "send_screenshots": "images pictures",
    "bot_token": "remote control commands",
    "lan": "mobile phone tablet wifi",
    "remote": "mobile phone internet away anywhere remotely qr code passcode",
    "port": "localhost 8765",
    "start": "key shortcut keybind f1",
    "pause": "key shortcut keybind f2",
    "stop": "key shortcut keybind f3",
    "window_title": "roblox client",
    "backend": "screenshot capture black screen",
    "dispensers": "collect free items",
    "bug_runs": "mobs monsters kill",
    "bosses": "kill",
    "mondo": "chicken",
    "monster_respawn_percent": "vicious gifted mob",
    "field_boosters": "boost",
    "dice_slot": "dice boost",
    "glitter_slot": "boost",
    "fields": "vicious bee fields",
    "items": "buff duration extract oil enzymes glue smoothie potion drink stinger balloon vial",
    "hotbar": "items timer gumdrops jelly beans",
    "mode": "alts multi account",
}


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9%+]+", " ", text.lower().replace("’", "").replace("'", "")).strip()


# ------------------------------------------------------------- what there is
def _of_form(cls: type, page: str) -> Iterable[Thing]:
    obj = cls()
    for title, note, names in forms.groups_for(cls, page):
        folded = title if title in forms.FOLDED else ""
        if title and title != forms.ADVANCED:
            yield Thing(title, page, names[0], note, where=folded)
        for name in names:
            label, value = forms.label_for(name, cls), getattr(obj, name)
            options = forms.options_for(cls, name)
            item = forms.item_type(cls, name)
            if item:
                options += tuple(o for f in dataclasses.fields(item)
                                 for o in forms.options_for(item, f.name))
            yield Thing(label, page, name, forms.help_for(cls, name),
                        f"{name.replace('_', ' ')} {ALSO.get(name, '')} {title}", options, folded)
            if item:
                yield Thing(forms.add_words(item), page, name, "", label, (), folded)
            for f in dataclasses.fields(item) if item else ():
                yield Thing(forms.SHORT.get(f.name, forms.label_for(f.name)), page, name, "",
                            label, forms.options_for(item, f.name), folded)
            if isinstance(value, dict):
                for k in value:
                    yield Thing(nice(k), page, f"{name}.{k}", "", f"{label} {title}", (),
                                folded)


def _hand(page: str, *names: str | tuple[str, str], **same) -> list[Thing]:
    return [Thing(n if isinstance(n, str) else n[0], page, n if isinstance(n, str) else n[0],
                  also="" if isinstance(n, str) else n[1], **same) for n in names]


def by_hand() -> list[Thing]:
    fields = sorted(constants.FIELDS)
    first = dict(instead="Add a field", hint="Add a field first.")
    pattern = dict(instead="Pattern", hint="Pick a pattern to see this. More for it is under the three dots.")
    none = dict(instead="Your planters", hint="Switch on a planter you have, and pick Automatic, "
                "to see this.")
    manual = dict(where="Manual", part="manual", instead="Your planters",
                  hint="Switch on a planter you have, and pick Manual, to see this.")
    track = {**manual, "hint": "Pick Manual, then add a planter or click one, to see this."}
    return [
        *_hand("home", ("Where it gathers", "fields round order"), "What else it does",
               ("Open the live tracker in your browser", "hourly report"),
               ("Open the live tracker on your phone or any other device", "qr code passcode away remotely")),
        *_hand("home", ("What happened", "log activity"), instead="Where it gathers",
               hint="This shows once the macro has done something."),
        *_hand("gather", "Add a field"),
        *_hand("gather", ("Change", "swap another field"), "Remove this field",
               ("Leave after", "gather minutes time how long"),
               ("Or with a bag of", "backpack full percent"),
               ("Way home", "walk reset return go back"), **first),
        *_hand("gather", ("Pattern", "ai path movement who picks the way fixed"), **first),
        *_hand("gather", ("How the AI moves", "style smart hop as set"),
               ("Turn the camera on arrival", "rotate view degrees"),
               where="More options", part="more", **first),
        *_hand("gather", *((n, "movement pattern shape size lua script") for n in patterns.FINDS),
               **pattern),
        *(Thing(nice(f), "gather", f, also="field gather", instead="Add a field",
                hint=f"{nice(f)} isn't on your list. Add it with this button.") for f in fields),
        *_hand("material", "What to farm first"),
        *_hand("material", ("Where to farm it", "field auto"), instead="What to farm first",
               hint="Pick a material first."),
        *(Thing(nice(m), "material", nice(m), also="farm material item gather collect")
          for m in materials.MATERIALS),
        *_hand("hive", "Color", options=("Blue hive", "Red hive", "White hive", "Mixed hive")),
        *_hand("settings", ("Colors", "theme dark light mode look appearance"),
               ("Keep this window above the game", "always on top pin"),
               ("Field pictures from your own game", "photos shots footage screenshots storage")),
        *_hand("help", ("Check my setup", "test scale resolution broken not working stuck"),
               ("Updates", "check for updates version new"), ("Report a problem", "bug error help "
               "make a report crash zip"), ("Our Discord", "join community server chat news ideas"),
               ("First steps", "setup tutorial guide start over "
               "questions go through them")),
        *_hand("log", ("Show only lines with…", "filter search"), ("Copy", "clipboard log")),
        *_hand("quests", ("Your quests now", "progress current")),
        *_hand("presets", ("New preset", "create profile"), ("Import", "load file clipboard")),
        Thing("Rename, copy, export or delete a preset", "presets", "More for",
              also="more duplicate share file clipboard"),
        *_hand("dashboard", ("Open", "live tracker browser")),
        *_hand("dashboard", ("Turn it on", "any device phone away qr code passcode"), instead="New passcode",
               hint="It's on already: this is where its passcode is."),
        *_hand("dashboard", ("Copy the link", "phone address"), ("New passcode", "renew link qr"),
               instead="Turn it on", hint="Turn on “On any device” first."),
        *_hand("team", "New code", ("Copy the address and code", "host join"),
               ("Now", "helper field send"), ("Next", "helper field send"),
               ("Reset its character", "helper"), instead="This account's name",
               hint="This shows once your other accounts are connected."),
        # planters
        *_hand("planters", "Your planters", ("Use planters", "enable switch on")),
        *(Thing(nice(p), "planters", nice(p), also="planter pot") for p in PLANTERS),
        *_hand("planters", ("Automatic or manual", "mode"), "Schedule",
               ("Hours to show", "timeline zoom 12 24 48"),
               ("Bring planters home", "harvest all collect pick up"),
               ("Clear", "forget schedule planters"), instead="Your planters",
               hint="Switch on a planter you have first."),
        *_hand("planters", ("What to set", "tabs nectar goals harvest fields planter fields"), **none),
        *_hand("planters", ("Nectar goals", "percent"), "Blue hive", "Red hive", "White hive",
               where="Nectar goals", part="goals", **none),
        *(Thing(nice(n), "planters", nice(n), also="nectar goal percent keep at", part="goals",
                where="Nectar goals", **none) for n in NECTAR_FIELDS),
        *_hand("planters", ("When to harvest", "fully grown between set hours automatic"),
               ("Build nectars", "how many"), ("Maintain nectars", "how many"),
               ("Plant in the field you gather in", "sip nectar"),
               ("Collect what a harvested planter drops", "loot"),
               where="Harvest", part="harvest", **none),
        *_hand("planters", ("At least", "harvest hours"), ("At most", "harvest hours"),
               where="Harvest", part="harvest", instead="When to harvest",
               hint="Pick “Between set hours” to see this."),
        *(Thing(nice(f), "planters", f, also="field allow planter", where="Fields",
                part="fields", **none) for f in FIELD_PLANTERS),
        *_hand("planters", ("Planter fields", "pairs which planter in which field nectar"),
               part="planters", where="Planter fields", **none),
        Thing("Which planters go in a field", "planters", "Planters for", also="pairs best for",
              part="fields", where="Fields", **none),
        Thing("Which fields a planter goes in", "planters", "Fields for", also="pairs best for "
              + " ".join(PLANTERS), part="planters", where="Planter fields", **none),
        *_hand("planters", ("One after another, or by the clock", "time of day order schedule"),
               ("Add", "planter cycle"), "Cycle 1", "Cycle 2", "Cycle 3", **manual),
        *_hand("planters", "Planter", "Field", "Earlier", "Later", "Remove",
               ("Until it's fully grown", "hours"), "Stop gathering when it's due",
               "Use a Glitter from your bag, so it grows faster", "Plant at", "Harvest after",
               **track),
    ]


def everything(pages: dict, under: dict, cfg) -> list[Thing]:
    """``pages`` and ``under`` as in app.py."""
    out = [Thing(s.title, key, about=s.about, also=s.also) for key, s in pages.items()]
    out += [Thing(section, hub, section, also=" ".join(s.title for s in there.values()))
            for hub, sections in under.items() for section, there in sections.items() if section]
    for key, spec in pages.items():
        for attr in spec.attrs:
            value = getattr(cfg, attr)
            if dataclasses.is_dataclass(value):
                out += _of_form(type(value), key)
            else:                                       # a page that's one list (the hotbar)
                item = forms.item_type(type(cfg), attr)
                out += [Thing(forms.SHORT.get(f.name, forms.label_for(f.name)), key, "",
                              forms.help_for(item, f.name), f"{ALSO.get(attr, '')} {f.name}",
                              forms.options_for(item, f.name))
                        for f in dataclasses.fields(item)]
                out += _hand(key, forms.add_words(item), "Remove", instead=forms.add_words(item),
                             hint="Add one first.")
    return out + by_hand()


# ---------------------------------------------------------------- finding it
SMALL = set("a an the to how do i my is are it its in of for on off or and what where which when "
            "can you with change set setting settings".split())


class Index:
    def __init__(self, things: Iterable[Thing], pages: dict):
        once: dict[tuple, Thing] = {}           # a heading may say the same as what's under it
        for t in things:
            if not t.key or t.name != pages[t.page].title:
                once.setdefault((t.name, t.page, t.where), t)
        self.things = list(once.values())
        self.text = []
        words: set[str] = set()
        for t in self.things:
            name, page = _plain(t.name), _plain(pages[t.page].title)
            near = f"{name} {page} {_plain(t.also)}"
            options = _plain(" ".join(t.options))
            all_of_it = f"{near} {options} {_plain(t.about)} {_plain(t.where)}"
            self.text.append((name, near, options, all_of_it))
            words |= set(all_of_it.split())
        self.words = sorted(w for w in words if len(w) > 2)

    def find(self, text: str) -> tuple[list[Thing], bool]:
        """What fits, best first, and whether it's a guess: nothing has all the words."""
        q = _plain(text)
        words = [w for w in q.split() if w not in SMALL] or q.split()
        if not words:
            return [], False
        hits = self._with(q, [self._forms(w) for w in words])
        if hits:
            return hits, False
        # A typo, or a word we don't use: the nearest we have, then those with most of the words.
        close = [f if any(self._in(f, t[3]) for t in self.text) else
                 self._near(w)
                 for w, f in ((w, self._forms(w)) for w in words)]
        close = [c for c in close if c]
        return (self._with(q, close) or self._most(close)) if close else [], True

    def _near(self, word: str) -> tuple[str, ...]:
        """Our words most like it, if any is."""
        like = [(difflib.SequenceMatcher(None, word, w).ratio(), w)
                for w in difflib.get_close_matches(word, self.words, 4, 0.72)]
        return tuple(w for much, w in like if much > like[0][0] - 0.06)

    @staticmethod
    def _forms(word: str) -> tuple[str, ...]:
        """One bee is found by "bees" too."""
        if len(word) > 4 and word.endswith("ies"):
            return word, word[:-3] + "y"
        return (word, word[:-1]) if len(word) > 3 and word.endswith("s") else (word,)

    @staticmethod
    def _in(forms_: tuple[str, ...], text: str) -> bool:
        """At the start of a word, or anywhere in one for longer bits."""
        return any(f" {f}" in f" {text}" or (len(f) > 3 and f in text) for f in forms_)

    def _with(self, q: str, words: list[tuple[str, ...]]) -> list[Thing]:
        found = []
        for i, (thing, (name, near, options, all_of_it)) in enumerate(zip(self.things, self.text)):
            if not all(self._in(w, all_of_it) for w in words):
                continue
            rank = (0 if name in (q, q + "s") else 1 if name.startswith(q) else
                    2 if all(self._in(w, name) for w in words) else
                    3 if all(self._in(w, near) for w in words) else
                    4 if all(self._in(w, options) for w in words) else 5)
            found.append((rank, bool(thing.key or thing.where), i, thing))
        return [t for *_, t in sorted(found, key=lambda f: f[:3])]

    def _most(self, words: list[tuple[str, ...]]) -> list[Thing]:
        count = [sum(self._in(w, t[3]) + 2 * self._in(w, t[0]) for w in words) for t in self.text]
        best = sorted((-n, i) for i, n in enumerate(count) if n)
        return [self.things[i] for n, i in best]

    @staticmethod
    def option(thing: Thing, text: str) -> str:
        """The option of it that was looked for, if that's why it was found."""
        words = _plain(text).split()
        name = _plain(f"{thing.name} {thing.also}")
        if all(w in name for w in words):
            return ""
        return next((o for o in thing.options if all(w in _plain(o) for w in words)), "")
