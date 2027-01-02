"""The pages of the settings window: Home, Gather, Log and the generic
settings pages."""

from __future__ import annotations

import copy
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFontMetrics, QGuiApplication, QPainterPath, QPen
from PySide6.QtWidgets import QPlainTextEdit, QSizePolicy, QWidget

from .. import __version__, constants, experimental, materials
from ..checkup import DISPLAY_SETTINGS
from ..config import WALKSPEEDS, Config, FieldSlot, PatternCard
from ..questdata import GIVERS, OTHERS, Quest, switched_off
from ..relay import new_code, own_ip
from ..team import MAIN
from ..words import doing as _doing
from ..words import nice
from . import help as helping
from . import scenery
from . import theme as T
from . import widgets as W
from .finding import Thing
from .forms import Form, ListForm, label_for, light_up, option
from .patterns import PatternBox, Plan, grid, number

if TYPE_CHECKING:
    from .app import App, Spec

HIVES = {"blue": T.FLOWERS["blue"], "red": T.FLOWERS["red"], "white": "#D8CFAE",
         "mixed": "#FFC038"}
WIDE = 1240         # pages stop growing here
NARROW = 960        # ... and forms here, where a line is still easy to follow


# --------------------------------------------------------------------- base
class Page:
    """Something shown in the main area. ``commit`` writes widget values
    into the config; ``refresh`` runs about once a second while visible."""

    title = ""
    subtitle = ""

    def __init__(self, app: App):
        self.app = app
        self.widget = QWidget()
        self.box = W.column(self.widget)
        self.scroll: W.Scroll | None = None
        self.form: Form | None = None

    def scrolling(self, widest: int = NARROW) -> W.QVBoxLayout:
        self.scroll = W.Scroll(widest)
        self.box.addWidget(self.scroll)
        return self.scroll.box

    def commit(self) -> None:
        if self.form is not None:
            self.form.commit()

    def refresh(self) -> None:
        pass

    def make_way(self, thing: Thing) -> QWidget | None:
        """Open the tab or fold something is in; which widget it is, if its name won't do."""

    def reveal(self, thing: Thing) -> None:
        """Show what the search found, and light it up."""
        form = self.form
        if form is not None and thing.key.split(".")[0] in {k.split(".")[0] for k in form.rows}:
            form.reveal(thing.key, self.scroll)
            return
        way = self.make_way(thing)
        # What was just opened only shows once Qt has laid it out.
        QTimer.singleShot(30, lambda: self._light(thing, way))

    def _light(self, thing: Thing, w: QWidget | None) -> None:
        w = w or self.named(thing.key)
        if w is None and thing.instead:
            w = self.named(thing.instead)
            self.app.toast.put(thing.hint, ms=5000)
        if w is not None:
            light_up(w, self.scroll)

    def named(self, text: str) -> QWidget | None:
        """What has this written on it (or is called that), as far as it's on the page."""
        text = text.lower()
        there = [(w, w.accessibleName() or (w.text() if isinstance(w, (W.QLabel, W.QAbstractButton))
                                            else "")) for w in self.widget.findChildren(QWidget)
                 if not w.isHidden() and w.isVisibleTo(self.widget)]
        return next((w for w, name in there if name.lower() == text), None) or \
            next((w for w, name in there if name.lower().startswith(text)), None)


class SettingsPage(Page):
    """The settings of a page in ``app.PAGES``, made from ``config.py``."""

    def __init__(self, app, key: str, spec: Spec):
        super().__init__(app)
        self.title, self.subtitle, self.attrs = spec.title, spec.about, spec.attrs
        box = self.scrolling()
        if key in experimental.PAGES:
            notice = W.frame()
            W.column(notice, W.row(None, W.tag(experimental.TAG), None),
                     W.label(experimental.PAGES[key], "soft", wrap=True), gap=6,
                     margins=(16, 12, 16, 12))
            box.addWidget(notice)
            box.addSpacing(16)
        values = [getattr(app.cfg, a) for a in spec.attrs]
        if isinstance(values[0], list):
            self.form = ListForm(app.cfg, spec.attrs[0], app.mark_dirty)
        else:
            self.form = Form(values, app.mark_dirty, key)
        box.addWidget(self.form.widget)


# --------------------------------------------------------------- your hive
class HivePage(SettingsPage):
    """What the macro has to know about you: the color of your bees comes first."""

    def __init__(self, app, *args):
        super().__init__(app, *args)
        card = W.frame()
        self.hive = W.Segmented(app.cfg.ai.hive_color, [(c, c.title()) for c in HIVES], HIVES)
        self.hive.setAccessibleName("Color")
        self.hive.changed.connect(self._use)
        text = W.column(None, W.label("Color", "strong"), W.label(
            "What most of your bees are. It sets which tokens to go for, how to move about, when "
            "to go home and which nectars to grow.", "small", wrap=True), gap=1)
        line = W.row(card, gap=24, margins=(16, 14, 16, 14))
        line.addLayout(text, 1)
        line.addWidget(self.hive)
        self.new = W.label("", "small", wrap=True)
        self.scroll.box.insertWidget(0, card)
        self.scroll.box.insertWidget(1, self.new)
        self.scroll.box.insertSpacing(2, 8)
        self._tell()

    def _use(self, *_) -> None:
        if not self.app.use_hive(self.hive.value()):
            self.hive.set_value(self.app.cfg.ai.hive_color)
        self._tell()

    def _tell(self) -> None:
        note = experimental.HIVES.get(self.app.cfg.ai.hive_color, "")
        self.new.setText(note)
        self.new.setVisible(bool(note))


# --------------------------------------------------------- farming a material
class MaterialPage(SettingsPage):
    """The one material to go for before anything else, and where that takes us."""

    def __init__(self, app, *args):
        super().__init__(app, *args)
        self.cfg, box = app.cfg.material, self.scroll.box
        at = box.indexOf(self.form.widget)
        self.tiles = {}
        for name, m in materials.MATERIALS.items():
            tile = W.Tile(nice(name), name == self.cfg.first, art=m.art, note=" ")
            tile.changed.connect(lambda on, name=name: self._pick(name if on else materials.NONE))
            self.tiles[name] = tile
        self.card = W.frame()
        self.where, self.more = W.label("", "strong", wrap=True), W.label("", "small", wrap=True)
        W.column(self.card, self.where, self.more, gap=4, margins=(16, 14, 16, 14))
        self.line = W.frame()
        self.field = W.Select(self.cfg.field, [], 250)
        self.field.setAccessibleName("Where to farm it")
        self.field.changed.connect(self._go_to)
        line = W.row(self.line, gap=24, margins=(16, 12, 16, 12))
        line.addLayout(W.column(None, W.label("Where to farm it", "strong"), W.label(
            "Auto takes the fields on your own list that drop it, or else the best one for your hive.",
            "small", wrap=True), gap=1), 1)
        line.addWidget(self.field)
        for i, part in enumerate((
                W.label("What to farm first", "h2"),
                W.label("Pick one. Click it again to go back to your own fields.", "muted", wrap=True),
                10, W.TileGrid(self.tiles.values(), 250), 14, self.card, 10, self.line, 10)):
            if isinstance(part, int):
                box.insertSpacing(at + i, part)
            else:
                box.insertWidget(at + i, part)
        self._told: tuple | None = None
        self.refresh()

    def _pick(self, name: str) -> None:
        self.cfg.first, self.cfg.field = name, materials.AUTO
        for key, tile in self.tiles.items():
            tile.set_value(key == name)
        self.app.mark_dirty()
        self.refresh()

    def _go_to(self, field: str) -> None:
        self.cfg.field = field
        self.app.mark_dirty()
        self.refresh()

    def refresh(self) -> None:
        cfg = self.app.cfg
        bees = cfg.character.hive_bees
        now = (*vars(self.cfg).values(), bees, cfg.ai.hive_color, cfg.gather.rotate_fields,
               tuple(f.name for f in cfg.gather.fields))
        if now == self._told:
            return
        self._told = now
        for name, tile in self.tiles.items():
            m = materials.MATERIALS[name]
            tile.note = "Seldom drops" if m.rare else and_so_on([nice(f) for f in m.fields])
            tile.setAccessibleDescription(tile.note)
            tile.update()
        m = materials.farmed(cfg)
        self.line.setVisible(m is not None)
        if m is None:
            self.where.setText("Nothing picked, so it gathers in your own fields.")
            self.more.setText("Once you pick one, it goes to a field that drops it, picks up those tokens "
                              "before most others, and collects from the free dispensers that have it.")
            return
        auto = materials.where(replace(cfg, material=replace(self.cfg, field=materials.AUTO)))
        self.field.options = [(materials.AUTO, f"Auto ({and_so_on([nice(f) for f in auto])})" if auto else "Auto")]
        self.field.options += [(f, nice(f) + ("" if constants.is_open(f, bees) else
                                              f" ({constants.FIELDS[f]['zone']} bees)")) for f in m.fields]
        self.field.set_value(self.cfg.field if self.cfg.field in m.fields else materials.AUTO)
        self.where.setText(farming(cfg))
        self.more.setText(" ".join(filter(None, (
            "It comes before field boosts and quests: those only get their turn in a field that drops it too."
            if materials.where(cfg) else "",
            "Fields seldom drop it, so this takes a while." if m.rare else "", also_for(cfg), m.note))))


def and_so_on(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{names[0]} and {len(names) - 1} more"


def also_for(cfg: Config) -> str:
    """The stops and fights that the material we farm adds."""
    m = materials.farmed(cfg)
    names = [f"the {nice(s)}" for s in m.stops if cfg.material.stops]
    names += [f"the {nice(mob)}" for mob in m.bugs + m.bosses if cfg.material.fights]
    return f"It also goes to {_all(names)} whenever {'they are' if len(names) > 1 else 'it is'} ready." \
        if names else ""


def _all(names: list[str]) -> str:
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def farming(cfg: Config) -> str:
    """What farming a material does to where it gathers, in a sentence."""
    fields, name = [nice(f) for f in materials.where(cfg)], nice(cfg.material.first)
    if not fields:
        return (f"{name} can't be farmed yet: no field that drops it is open to {cfg.character.hive_bees} "
                "bees. It gathers in your own fields.")
    return f"{name} first: it gathers in {_all(fields)}."


def round_of(cfg: Config) -> list[FieldSlot]:
    """The fields it goes to: your own, or those for the material it farms."""
    own = {f.name: f for f in cfg.gather.fields}
    return [own.get(name) or replace(cfg.gather.fields[0], name=name, walk=PatternCard())
            for name in materials.where(cfg) if own] or cfg.gather.fields


# -------------------------------------------------- pages that lead to others
class Doors:
    """The ways in to the pages under a page, in their sections."""

    def __init__(self, app, key: str, box: W.QVBoxLayout, wide: int = 370):
        self.app, self.doors = app, {}
        for section, pages in app.under(key).items():
            if section:
                if box.count():
                    box.addSpacing(8)
                box.addWidget(W.label(section, "h2"))
            doors = []
            for k, page in pages.items():
                door = W.Door(page.title, page.icon, page.about, art=page.art,
                              tag=experimental.TAG if k in experimental.PAGES else "")
                door.clicked.connect(lambda _=False, k=k: app.show(k))
                self.doors[k] = door
                doors.append(door)
            box.addWidget(W.TileGrid(doors, wide, 10))

    def refresh(self) -> None:
        on = switched_on(self.app.cfg)
        for key, door in self.doors.items():
            door.put(on.get(key) or self.app.spec(key).about, key in on)


class HubPage(Page):
    """A way in to each of the pages under this one."""

    def __init__(self, app, key: str, spec: Spec):
        super().__init__(app)
        self.title, self.subtitle = spec.title, spec.about
        self.scrolling(WIDE)
        self._first()
        self.ways = Doors(app, key, self.scroll.box)
        self.doors = self.ways.doors

    def _first(self) -> None:
        """What comes above the doors."""

    def refresh(self) -> None:
        self.ways.refresh()

    def _card(self, *lines: tuple[str, str, QWidget]) -> None:
        card = W.frame()
        box = W.column(card)
        for i, (name, about, control) in enumerate(lines):
            if i:
                box.addLayout(W.row(None, W.line(), margins=(16, 0, 16, 0)))
            text = W.column(None, W.label(name, "strong"), gap=1)
            if about:
                text.addWidget(W.label(about, "small", wrap=True))
            line = W.row(None, gap=24, margins=(16, 13, 16, 13))
            line.addLayout(text, 1)
            line.addWidget(control)
            box.addLayout(line)
        self.scroll.box.addWidget(card)


class MorePage(HubPage):
    """Settings: the window's own choices, and the pages few people need."""

    def _first(self) -> None:
        app = self.app
        self.look = W.Segmented(app.cfg.capture.theme, [("dark", "Dark"), ("light", "Light")])
        self.look.changed.connect(lambda v: v == T.name or app._other_theme())
        self.look.setAccessibleName("Colors")
        self.top = W.Toggle(app.cfg.capture.always_on_top, "Keep this window above the game")
        self.top.changed.connect(app.apply_topmost)
        self.own = W.Toggle(app.cfg.capture.own_pictures, "Field pictures from your own game")
        self.own.changed.connect(app.own_pictures)
        self._card(("Colors", "", self.look), ("Keep this window above the game", "", self.top),
                   ("Field pictures from your own game", "The macro keeps the best 6 of each field "
                    "it gathers in, 25 MB at most. They stay on this PC.", self.own))

    def refresh(self) -> None:
        super().refresh()
        self.look.set_value(T.name)


class HelpPage(HubPage):
    """What to do when something doesn't work. It was under Settings, where few looked."""

    def _first(self) -> None:
        app = self.app
        self._card(
            ("Check my setup", "Can the macro read the game on this PC? Have the game open.",
             W.Button("Check", lambda: helping.check_setup(app), "primary")),
            ("Report a problem", "Saves a file that you can send to somebody who can help.",
             W.Button("Make a report", lambda: helping.save_report(app))),
            ("Our Discord", "News about the macro, your ideas, and other people who use it.",
             W.Button("Join", helping.join_discord, tip="Join our Discord")),
            ("Updates", f"You have version {__version__}.",
             W.Button("Check for updates", app.check_updates)),
            ("First steps", "The questions from the first time you opened it.",
             W.Button("Go through them", lambda: app.show("setup"))))


# -------------------------------------------------------------- first steps
class SetupPage(Page):
    """The few things the macro can't guess, one question at a time. Shown when
    there are no settings yet, and from Settings after that."""

    STEPS = 4

    def __init__(self, app):
        super().__init__(app)
        cfg = app.cfg
        self.at = 0
        self.colour = cfg.ai.hive_color
        self.bees = W.whole_numbers(W.Entry(str(cfg.character.hive_bees), 100), 1, 50)
        self.speed = W.Entry(f"{cfg.character.walkspeed:g}", 150, "studs/s")
        self.sprinkler = W.Select(cfg.gather.sprinkler, [
            (o, option(o)) for o in constants.SPRINKLER_COUNTS])
        self.slot = W.whole_numbers(W.Entry(str(cfg.gather.sprinkler_slot), 100), 1, 7)
        self.glides = W.Segmented(cfg.character.move_method, [("cannon", "Yes"), ("walk", "No")])
        self.fields = [f.name for f in cfg.gather.fields]
        self.suggested = cfg.ai.hive_color      # the color those fields are for
        self.scrolling(760)
        self.inside = self.scroll.box
        self.scroll.widget().layout().setContentsMargins(40, 54, 40, 24)
        foot = QWidget()
        self.back = W.Button("Back", lambda: self.go(self.at - 1), "ghost", "chevron-left")
        self.skip = W.Button("Skip the rest", self._skip, "ghost")
        self.next = W.Button("Next", self._next, "primary")
        self.wrong = W.label("", "bad")
        self.box.addWidget(W.line())
        W.row(foot, self.back, None, self.wrong, self.skip, self.next, margins=(28, 16, 28, 18))
        self.box.addWidget(foot)
        self.go(0)

    # --------------------------------------------------------------
    def go(self, step: int) -> None:
        self.at = step
        for w in (self.bees, self.speed, self.sprinkler, self.slot, self.glides):
            w.hide()
            w.setParent(None)               # clearing the step would delete it
        W.clear(self.inside)
        self.wrong.setText("")
        self.back.setVisible(step > 0)
        self.skip.setVisible(step < self.STEPS - 1)
        self.next.put(text="Done" if step == self.STEPS - 1 else "Next")
        self.inside.addWidget(Progress(step, self.STEPS))
        self.inside.addSpacing(10)
        (self._hive, self._you, self._where, self._ready)[step]()
        self.scroll.verticalScrollBar().setValue(0)

    def _say(self, title: str, text: str) -> None:
        self.inside.addWidget(W.label(title, "display", wrap=True))
        self.inside.addWidget(W.label(text, "soft", wrap=True))
        self.inside.addSpacing(10)

    def _ask(self, *lines: tuple[str, str, QWidget]) -> None:
        card = W.frame()
        box = W.column(card)
        for i, (name, about, control) in enumerate(lines):
            if i:
                box.addLayout(W.row(None, W.line(), margins=(18, 0, 18, 0)))
            control.setAccessibleName(name)
            line = W.row(None, gap=24, margins=(18, 14, 18, 14))
            line.addLayout(W.column(None, W.label(name, "strong"),
                                    W.label(about, "small", wrap=True), gap=1), 1)
            line.addWidget(control)
            control.show()
            box.addLayout(line)
        self.inside.addWidget(card)

    def _hive(self) -> None:
        self._say("What color is your hive?", "Go by what most of your bees are. The macro "
                  "goes for the tokens that suit them.")
        tiles = []
        for colour in HIVES:
            tile = HiveTile(colour, colour == self.colour)
            tile.clicked.connect(lambda _=False, c=colour: self._pick_hive(c))
            tiles.append(tile)
        self.hives = tiles
        self.inside.addWidget(W.TileGrid(tiles, 150, 10))
        self.new = W.label("", "small", wrap=True)
        self.inside.addWidget(self.new)
        self._pick_hive(self.colour)
        self._ask(("How many bees do you have?", "Some fields only open up with enough bees.",
                   self.bees))

    def _pick_hive(self, colour: str) -> None:
        self.colour = colour
        for tile in self.hives:
            tile.put(tile.colour == colour)
        self.new.setText(experimental.HIVES.get(colour, ""))
        self.new.setVisible(colour in experimental.HIVES)

    def _you(self) -> None:
        self._say("How fast do you walk?", "The macro times every path from your walk speed, so "
                  "this number matters most.")
        self._ask(("Walk speed", "The game's own settings show it, near the bottom. Read it while you have no haste, "
                    "decimals too. 28 is a common one.", self.speed),
                  ("Sprinkler", "The best one you have.", self.sprinkler),
                  ("Its hotbar slot", "The number to press for it, 1 to 7.", self.slot),
                  ("Do you have a parachute or a glider?", "With one it flies to far fields with the red cannon. "
                   "Without, it walks there.", self.glides))

    def _where(self) -> None:
        self._say("Where should it gather?", "Pick one or more. It takes one field per trip, in "
                  "the order you pick them.")
        open_now = self._suggest()
        # Those of your own color first, then the ones that take the most bees. For a mixed
        # hive blue ones make the most honey (Earlygame guide 101, for hives still mixed).
        own = "blue" if self.colour == "mixed" else self.colour
        open_now.sort(key=lambda n: (constants.FIELDS[n]["color"] != own,
                                     -constants.FIELDS[n]["zone"], n))
        tiles = [FieldTile(n, n in self.fields) for n in open_now]
        for tile in tiles:
            tile.clicked.connect(lambda _=False, t=tile: self._pick_field(t))
        self.tiles = tiles
        self._number()
        self.inside.addWidget(W.TileGrid(tiles, 130, 10))

    def _suggest(self) -> list[str]:
        """Put fields in that suit the answers so far. The fields these bees can get into."""
        bees = self._number_of_bees()
        open_now = [n for n in constants.FIELDS if constants.is_open(n, bees)]
        had, self.fields = self.fields, [n for n in self.fields if n in open_now]
        # Start from the fields of the color just picked, or when the bees leave none of them.
        if self.colour != self.suggested or had and not self.fields:
            self.suggested = self.colour
            trial = copy.deepcopy(self.app.cfg)
            trial.character.hive_bees = bees
            trial.gather.fields[:] = [FieldSlot(name=n) for n in self.fields]
            trial.use_hive(self.colour)
            self.fields = [f.name for f in trial.gather.fields]
        return open_now

    def _number_of_bees(self) -> int:
        return int(self.bees.text()) if self.bees.hasAcceptableInput() else self.app.cfg.character.hive_bees

    def _pick_field(self, tile: FieldTile) -> None:
        if tile.name in self.fields:
            self.fields.remove(tile.name)
        else:
            self.fields.append(tile.name)
        self.wrong.setText("")
        self._number()

    def _number(self) -> None:
        for tile in self.tiles:
            tile.used = tile.name in self.fields
            tile.note = (f"Number {self.fields.index(tile.name) + 1}"
                         if tile.used and len(self.fields) > 1 else "Picked" if tile.used else "")
            tile.update()

    def _ready(self) -> None:
        hk = self.app.cfg.hotkeys
        self._say("You're ready", "Everything else is optional. Add dispensers, quests or "
                  "planters under Extra jobs whenever you like.")
        percent = display_scale(self.widget)
        if percent != 100:
            note = W.frame()
            line = W.row(note, helping.Mark(False), gap=14, margins=(20, 14, 20, 14))
            line.addLayout(W.column(None, W.label(f"Windows shows everything at {percent}%", "strong"), W.label(
                "The macro can only read the game at 100%. Set Scale to 100%, then open Roblox again.",
                "small", wrap=True), gap=1), 1)
            line.addWidget(W.Button("Open setting", lambda: QDesktopServices.openUrl(QUrl(DISPLAY_SETTINGS)),
                                    small=True))
            self.inside.addWidget(note)
            self.inside.addSpacing(10)
        card = W.frame()
        box = W.column(card, gap=16, margins=(20, 18, 20, 18))
        for i, (name, about) in enumerate((
                ("Open Bee Swarm Simulator", "Maximize its window. Windows' display scale has to be "
                 "100%, and Shift Lock off."),
                (f"Press {hk.start.upper()} in the game, or Start on the next page",
                 "This window makes way for a small bar at the bottom of the screen. Some laptops want Fn "
                 f"held down for {hk.start.upper()}."),
                (f"{hk.pause.upper()} pauses and {hk.stop.upper()} stops",
                 "Leave the mouse and keyboard alone while it plays."))):
            box.addLayout(W.row(None, Number(i + 1), W.column(
                None, W.label(name, "strong"), W.label(about, "small", wrap=True), gap=1),
                gap=14))
        self.inside.addWidget(card)
        self.inside.addSpacing(10)
        self.inside.addLayout(W.row(None, W.Button("Check my setup", self._check), W.label(
            "Can the macro read the game on this PC? Have the game open.", "small", wrap=True), gap=14))

    def _check(self) -> None:
        trial = copy.deepcopy(self.app.cfg)     # nothing is kept until it's done
        self._keep(trial)
        helping.check_setup(self.app, trial)

    # --------------------------------------------------------------
    def _walkspeed(self) -> float | None:
        try:
            n = W.to_number(self.speed.text())
        except ValueError:
            return None
        return n if WALKSPEEDS[0] <= n <= WALKSPEEDS[1] else None

    def _next(self) -> None:
        wrong = ""
        if self.at == 0 and not self.bees.hasAcceptableInput():
            wrong = "Fill in how many bees you have, 1 to 50."
        elif self.at == 1:
            if self._walkspeed() is None:
                wrong = "Fill in your walk speed, like 28 or 31.5."
            if not self.slot.hasAcceptableInput():
                wrong = wrong or "The hotbar slot is 1 to 7."
        elif self.at == 2 and not self.fields:
            wrong = "Pick at least one field."
        if wrong:
            self.wrong.setText(wrong)
        elif self.at < self.STEPS - 1:
            self.go(self.at + 1)
        else:
            self.finish()

    def finish(self) -> bool:
        """Keep the answers and go to Home. Not before the last step: False then."""
        if self.at < self.STEPS - 1:
            self.wrong.setText("Finish these questions first.")
            return False
        self._keep(self.app.cfg)
        self.app.end_setup()
        return True

    def _skip(self) -> None:
        if self.app.fresh and self.at < 2 and not W.ask(
                self.app.window, "Skip your walk speed?", f"It's {self.speed.text() or 28} now. If that isn't "
                "yours, the macro walks past fields and never finds your hive.", "Skip it", "Fill it in"):
            if self.at == 0:
                self._next()
            return
        self._suggest()
        self._keep(self.app.cfg)
        self.app.end_setup()

    def _keep(self, cfg: Config) -> None:
        """Put the answers in the settings, as far as they can be right."""
        cfg.character.hive_bees = self._number_of_bees()    # first: it says which fields are open
        if self.colour != cfg.ai.hive_color or self.app.fresh:
            cfg.use_hive(self.colour)
        cfg.character.walkspeed = self._walkspeed() or cfg.character.walkspeed
        cfg.character.move_method = self.glides.value()
        cfg.gather.sprinkler = self.sprinkler.value()
        if self.slot.hasAcceptableInput():
            cfg.gather.sprinkler_slot = int(self.slot.text())
        had = {f.name: f for f in cfg.gather.fields}
        cfg.gather.fields[:] = [had.get(n) or FieldSlot(name=n) for n in self.fields]


def display_scale(w: QWidget) -> int:
    """Windows' display scale in percent, where this is shown."""
    return round(w.window().devicePixelRatioF() * 100)


class Progress(QWidget):
    """How far along the first steps are."""

    def __init__(self, at: int, steps: int):
        super().__init__()
        self.at, self.steps = at, steps
        self.setFixedHeight(18)
        self.setAccessibleName(f"Step {at + 1} of {steps}")

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        for i in range(self.steps):
            p.setPen(QPen(QColor(c.honey if i <= self.at else c.edge), 1.6))
            p.setBrush(QColor(c.honey) if i < self.at else T.color(c.honey, 0.25)
                       if i == self.at else Qt.BrushStyle.NoBrush)
            p.drawPolygon(T.hexagon(9 + i * 22, 9, 7.5))


class Number(QWidget):
    def __init__(self, n: int):
        super().__init__()
        self.n = n
        self.setFixedSize(30, 34)

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        p.setPen(QPen(QColor(c.honey_lo), 1.4))
        p.setBrush(QColor(c.tint))
        p.drawPolygon(T.hexagon(15, 17, 14))
        p.setFont(T.font(15, 700))
        p.setPen(QColor(c.accent))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, str(self.n))


class HiveTile(W.Press):
    """A hive color to pick, by its boost token."""

    def __init__(self, colour: str, on: bool):
        super().__init__()
        self.colour, self.on = colour, on
        self.setAccessibleName(f"{colour.title()} hive")

    def put(self, on: bool) -> None:
        self.on = on
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(150, 128)

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        _picked_box(p, self, self.on)
        cx, side = self.width() / 2, 62
        kinds = ["blue", "red", "white"] if self.colour == "mixed" else [self.colour]
        if len(kinds) > 1:
            side = 38
        for (dx, dy), kind in zip(((0, -15 if len(kinds) > 1 else 0), (-22, 17), (22, 17)), kinds):
            scenery.draw_item(p, f"token_{kind}_boost",
                              QRectF(cx + dx - side / 2, 48 + dy - side / 2, side, side))
        p.setFont(T.font(16, 600))
        p.setPen(QColor(c.text))
        p.drawText(QRectF(0, 90, self.width(), 26), Qt.AlignmentFlag.AlignCenter,
                   self.colour.title())
        W._focus_ring(p, self, 12)


def _picked_box(p, w: W.Press, on: bool) -> None:
    c = T.C
    p.setPen(QPen(QColor(c.honey) if on else T.mix(c.line, c.edge, w.hover.at), 2 if on else 1))
    p.setBrush(QColor(c.tint) if on else T.mix(c.card, c.hover, 0.6 * w.hover.at))
    p.drawRoundedRect(QRectF(w.rect()).adjusted(1, 1, -1, -1), 12, 12)


# ------------------------------------------------------------------- quests
class QuestsPage(SettingsPage):
    """The settings, under what the quest log said when it was last read."""

    def __init__(self, app, *args):
        super().__init__(app, *args)
        self.now = W.frame()
        self.lines = W.column(self.now, gap=5, margins=(18, 16, 18, 16))
        self.scroll.box.insertWidget(0, self.now)
        self.scroll.box.insertSpacing(1, 12)
        self._shown: list[str] | None = None

    def refresh(self) -> None:
        game = getattr(self.app.engine, "game", None) if self.app.engine else None
        lines = quest_lines(game.quests, game.cfg, game.quest_pace, game.quest_waits) \
            if game else quest_lines(None)
        if lines == self._shown:
            return
        self._shown = lines
        W.clear(self.lines)
        self.lines.addWidget(W.label("Your quests now", "h2"))
        for line in lines:
            self.lines.addWidget(W.label(line, "muted" if line.startswith("   ") else "soft",
                                         wrap=True))


def quest_lines(quests: dict[str, Quest] | None, cfg: Config | None = None,
                pace: dict[str, str] | None = None, waits: str = "") -> list[str]:
    if not quests:
        return ["What your quests ask for shows here while the macro runs. Pick whose to do below."]
    out = [f"Waiting for {waits}. Gathering in your own field until then."] if waits else []
    for quest in quests.values():
        ours = quest.giver != OTHERS
        who = nice(quest.giver.replace("_", " ")) if ours else "One-time quest"
        done = "handing it in" if ours else \
            f"hand it in yourself, at {quest.hand_in}" if quest.hand_in else "hand it in yourself"
        out.append(f"{who}: {nice(quest.name)}" + (f" · done, {done}" if quest.finished else ""))
        if pace and quest.giver in pace and not quest.extra:
            out.append(f"   {pace[quest.giver]}")
        needs = switched_off(cfg, quest) if cfg else ""
        if needs:
            out.append(f"   Needs {needs}, which you haven't switched on below.")
        out += [f"   {'✓' if o.done else '○'}  {str(o)[:1].upper()}{str(o)[1:]}"
                for o in quest.objectives]
    return out


# ---------------------------------------------------------------- live view
TRACKER = ("What the macro does now and a report of every hour: honey, buffs, planters and "
           "what went wrong.")


def open_tracker(app) -> None:
    page = getattr(app.engine, "dashboard", None)
    if page:
        QDesktopServices.openUrl(QUrl(page.address()))
    elif app.engine is None:
        app.toast.put("Still loading. Try again in a moment")
    else:
        app.toast.put("It couldn't start. Try another port under Settings > Live tracker")


class LivePage(SettingsPage):
    """The live tracker: ways to open it, here and on other devices, over its settings."""

    def __init__(self, app, *args):
        super().__init__(app, *args)
        here = W.frame()
        self.open = W.Button("Open", lambda: open_tracker(app), "primary", "monitor-play")
        self.phone = W.label("", "soft", wrap=True)
        self.phone_copy = self._copy(lambda: self._page.address(phone=True))
        phone = W.row(None, self.phone, self.phone_copy, gap=8)
        phone.setStretch(0, 1)
        W.column(here, W.row(None, W.label("On this PC", "h2"), None, self.open), 2,
                 W.label(TRACKER, "soft", wrap=True), 8, phone, margins=(18, 16, 18, 16))

        away = W.frame()
        self.use = W.Button("Turn it on", self._use, "primary", "smartphone")
        self.off = W.label("On your phone or any computer, also when you're not at home. You get "
                           "a QR code to scan and a passcode to type in.", "soft", wrap=True)
        self.qr, self.how = W.QR(), W.label(
            "Scan the code with your phone's camera. Or open this address on any device and type in "
            "the passcode:", "soft", wrap=True)
        self.where = W.label("", "strong")
        self.code, self.state = W.label("", "display"), W.label("", "small", wrap=True)
        self.code.setAccessibleName("Passcode")
        for text in (self.where, self.code):
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.away_copy = self._copy(lambda: self._sender.keys.link(self._sender.site))
        self.new = W.Button("New passcode", self._renew, "ghost")
        self.on = QWidget()
        side = W.column(None, self.how, 4, self.where, 4, self.code, 6, self.state, 12,
                        W.row(None, self.away_copy, self.new, None, gap=8), None)
        line = W.row(self.on, self.qr, gap=20, margins=(0, 10, 0, 0))
        line.addLayout(side, 1)
        W.column(away, W.row(None, W.label("On any device", "h2"), None, self.use), 2, self.off,
                 self.on, margins=(18, 16, 18, 16))
        for n, card in enumerate((here, away)):
            self.scroll.box.insertWidget(2 * n, card)
            self.scroll.box.insertSpacing(2 * n + 1, 12)

    def _copy(self, link) -> W.Button:
        def copy() -> None:
            QGuiApplication.clipboard().setText(link())
            self.app.toast.put("Link copied")

        return W.Button("Copy the link", copy, icon="copy")

    @property
    def _page(self):
        return getattr(self.app.engine, "dashboard", None)

    @property
    def _sender(self):
        return getattr(self.app.engine, "sender", None)

    def refresh(self) -> None:
        page, sender = self._page, self._sender
        self.open.setVisible(self.app.cfg.dashboard.enabled)
        phone = bool(page and page.lan)
        if phone:
            self.phone.setText(f"On your phone, on the same Wi-Fi: {page.address(phone=True)}")
        for w in (self.phone, self.phone_copy):
            w.setVisible(phone)
        self.on.setVisible(bool(sender))
        for w in (self.off, self.use):
            w.setVisible(not sender)
        if not sender:
            return
        self.qr.put(sender.keys.link(sender.site))
        self.code.setText(sender.keys.shown)
        self.where.setText(sender.site.partition("://")[2])
        self.state.setText(
            f"Not connected: {sender.problem}. It keeps trying." if sender.problem
            else "Connecting…" if not sender.sent
            else ("Somebody is looking now. " if sender.watched else "")
            + "Whoever has the passcode can look, but not change anything.")

    def _use(self) -> None:
        self.form.rows["remote"].findChild(W.Toggle).click()
        if self.app.save():
            self.refresh()

    def _renew(self) -> None:
        box = W.Dialog(self.app.window, "Make a new passcode?",
                       "Whoever looks with the one you have now is out at once, also your own phone.",
                       "New passcode", "Keep this one")
        if box.exec() == W.QDialog.DialogCode.Accepted:
            self._sender.renew()


class HelperRow(QWidget):
    """Another account: what it is and does and, on the main one, where to send it."""

    FIELDS = [("", "Its own choice"), *((f, nice(f)) for f in sorted(constants.FIELDS))]

    def __init__(self, page: TeamPage, name: str, nth: int | None):
        super().__init__()
        self.dot = W.Dot("good")
        self.about = W.label("", "small", wrap=True)
        text = W.column(None, W.label(name if nth is None else f"{nth + 1}. {name}", "strong"),
                        self.about, gap=1)
        line = W.row(self, self.dot, gap=12, margins=(16, 10, 16, 10))
        line.addLayout(text, 1)
        self.now: W.Select | None = None
        if nth is None:
            return
        self.now, after = W.Select("", self.FIELDS, 160), W.Select("", [
            ("", "None"), *self.FIELDS[1:]], 150)
        self.now.setAccessibleName(f"{name}'s field")
        after.setAccessibleName(f"{name}'s next field")
        after.set_value(page.team.orders.get(name, {}).get("next", ""))
        self.now.changed.connect(lambda field: page.team.send(name, field))
        after.changed.connect(lambda field: page.team.tell(name, next=field))
        for title, w in (("Now", self.now), ("Next", after)):
            line.addLayout(W.column(None, W.label(title, "small"), w, gap=3))
        line.addWidget(W.Button("", lambda: page.team.reset(name), "ghost", "refresh-cw", small=True,
                                tip="Reset its character"))


class TeamPage(SettingsPage):
    """The settings of working together, under who's connected."""

    def __init__(self, app, key: str, spec: Spec):
        super().__init__(app, key, spec)
        self.dot, self.state = W.Dot(), W.label("", "soft", wrap=True)
        self.copy = W.Button("Copy the address and code", self._copy, icon="copy", small=True)
        head = W.row(None, self.dot, gap=12, margins=(16, 14, 16, 14))
        head.addWidget(self.state, 1)
        head.addWidget(self.copy)
        self.rows: dict[str, HelperRow] = {}
        self.list = QWidget()
        self.lines = W.column(self.list)
        card = W.frame()
        W.column(card, head, self.list)
        self.scroll.box.insertWidget(0, card)
        self.scroll.box.insertSpacing(1, 16)
        self._drawn = None
        if key == "team":
            self.code = self.form.rows["code"].findChild(W.Entry)
            self.form.rows["mode"].findChild(W.Segmented).changed.connect(self._mode)
            W.add(self.form.rows["code"].layout(), W.Button("New code", self._new_code, "ghost",
                                                            small=True))

    @property
    def team(self):
        return getattr(self.app.engine, "team", None)

    def _mode(self, mode: str) -> None:
        if mode == "host" and not self.code.value().strip():
            self._new_code()

    def _new_code(self) -> None:
        self.code.set_value(new_code())
        self.app.mark_dirty()

    def _copy(self) -> None:
        r = self.app.cfg.relay
        QGuiApplication.clipboard().setText(f"{self._address()}  {r.code}")
        self.app.toast.put("Copied")

    def _address(self) -> str:
        r = self.app.cfg.relay
        return r.site if r.mode == "website" else f"{own_ip()}:{r.port}"

    def refresh(self) -> None:
        team, r = self.team, self.app.cfg.relay
        line = team.relay if team is not None else None
        people = team.people() if team is not None else []
        good = line is not None and line.connected and not line.problem
        self.dot.put("good" if good else "muted" if line is None else "warn")
        self.copy.setVisible(good and r.mode != "join")
        where = f" The others join at {self._address()}, with the code." if r.mode == "host" else ""
        self.state.setText(
            "Not connected. " + ("Pick how to connect below." if "relay" in self.attrs
                                 else "Set that up under Helper accounts.") if line is None
            else line.problem if line.problem else "Connecting…" if not good
            else (f"{len(people)} other account{'s' * (len(people) > 1)} connected." if people
                  else "Connected, but none of your other accounts is yet.") + where)
        self._draw(team, people)

    def _draw(self, team, people) -> None:
        leads = team is not None and MAIN in (team.role("tad sync"), team.role("robo bear"))
        helpers = [p.name for p in team.helpers()] if leads else []
        drawn = [(p.name, helpers.index(p.name) if p.name in helpers else None) for p in people]
        if drawn != self._drawn:
            self._drawn = drawn
            W.clear(self.lines)
            self.rows = {name: HelperRow(self, name, nth) for name, nth in drawn}
            for row in self.rows.values():
                self.lines.addLayout(W.row(None, W.line(), margins=(16, 0, 16, 0)))
                self.lines.addWidget(row)
        by_hand = self.app.cfg.robo_bear.order == "by hand" or not team or not team.role("robo bear")
        for p in people:
            row, card = self.rows[p.name], p.card
            running = bool(card.get("running"))
            row.dot.put("good" if running else "muted")
            roles = card.get("roles") if isinstance(card.get("roles"), dict) else {}
            jobs = [f"{role} for {str(job).title()}" for job, role in roles.items()]
            jobs[:1] = [job[:1].upper() + job[1:] for job in jobs[:1]]
            row.about.setText(", ".join(jobs) + ". " * bool(jobs)
                              + (str(card.get("doing", "")) if running else "Not running"))
            if row.now is not None:
                row.now.set_value(team.orders.get(p.name, {}).get("field", ""))
                row.now.setEnabled(by_hand)


# --------------------------------------------------------------------- home
class Hero(QWidget):
    """What the macro does now, in front of the field it's in."""

    def __init__(self):
        super().__init__()
        self.field, self.tint, self.turns = "", W.Glide(self, 0, ms=500), W.Turns(self)
        self.setFixedHeight(238)
        self.dot = W.Dot()
        self.state = W.label("", "strong")
        self.where = W.label("", "display", wrap=True)
        self.how = W.label("", "soft")
        self.comb = W.Comb()
        self.bag = W.label("", "strong")
        self.limit = W.label("", "muted")
        self.hint = W.label("", "strong")
        self.meter = QWidget()
        W.column(self.meter, self.comb, W.row(None, self.bag, self.limit, None, gap=8), gap=8)
        left = QWidget()
        left.setFixedWidth(440)
        W.column(left, W.row(None, self.dot, self.state, None, gap=4), None, self.where, 4,
                 self.how, None, self.meter, self.hint)
        W.row(self, left, None, margins=(26, 18, 26, 20))

    def put(self, field: str) -> None:
        if field != self.field:
            self.field = field
            self.turns.put(field)

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(box, 14, 14)
        p.setPen(Qt.PenStyle.NoPen)
        p.fillPath(path, T.mix(c.card, scenery.hue(self.field) if self.field else c.honey,
                               0.07 if T.name == "dark" else 0.10))
        p.save()
        p.setClipPath(path)
        w = min(self.width() * 0.62, 760)
        self.turns.paint(p, scenery.draw_ground, QRectF(self.width() - w, 0, w, self.height()),
                         solid=False)
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(c.line), 1))
        p.drawPath(path)


class FieldRow(QWidget):
    """A field on the round, on the line that joins it to the next."""

    def __init__(self, name: str, note: str, now: bool, first: bool, last: bool):
        super().__init__()
        self.now, self.first, self.last = now, first, last
        self.setFixedHeight(54)
        W.row(self, W.Swatch(name, 38), W.label(nice(name), "strong"), None,
              W.label("Here now" if now else note, "strong" if now else "small"),
              margins=(10, 0, 12, 0), gap=12)

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        if self.now:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.tint))
            p.drawRoundedRect(QRectF(self.rect()), 9, 9)
        p.setPen(QPen(QColor(c.edge), 2, Qt.PenStyle.DotLine))
        if not self.first:
            p.drawLine(29, 0, 29, 7)
        if not self.last:
            p.drawLine(29, 47, 29, 54)


class HomePage(Page):
    title = "Home"

    def __init__(self, app):
        super().__init__(app)
        box = self.scrolling(WIDE)
        self.hero = Hero()
        box.addWidget(self.hero)

        # The session in four numbers, on one strip. Only while there is one.
        self.strip = W.frame()
        cells = W.row(self.strip, gap=0, margins=(8, 14, 8, 14))
        self.figures: dict[str, tuple] = {}
        for i, (key, name) in enumerate([("runtime", "Running for"), ("gather trips", "Trips"),
                                         ("conversions", "Honey made"), ("resets", "Resets")]):
            if i:
                rule = W.frame("line")
                rule.setFixedWidth(1)
                cells.addWidget(rule)
            value, sub = W.label("0", "figure"), W.label("", "small")
            cell = QWidget()
            W.column(cell, W.label(name, "small"), value, sub, gap=1, margins=(16, 0, 10, 0))
            cells.addWidget(cell, 1)
            self.figures[key] = (value, sub)
        box.addWidget(self.strip)

        below = W.row(None, gap=14)
        self.round, self.also = W.column(gap=0), W.column(gap=2)
        for title, inside, text, page in (
                ("Where it gathers", self.round, "Change", "gather"),
                ("What else it does", self.also, "Change", "jobs")):
            card = W.frame()
            W.column(card, W.row(None, W.label(title, "h2"), None,
                                 W.Button(text, lambda page=page: app.show(page), small=True,
                                          tip=f"{text}: {title.lower()}")),
                     8, inside, None, margins=(16, 12, 12, 14))
            below.addWidget(card, 1)
        box.addLayout(below)

        self.tracker = W.frame()
        W.row(self.tracker, W.column(None, W.label("Live tracker", "h2"),
                                     W.label("What it does now and a report of every hour, in "
                                             "your browser", "soft"), gap=2),
              None, W.Button("Open", lambda: open_tracker(app), icon="monitor-play", small=True,
                             tip="Open the live tracker in your browser"),
              W.Button("On your phone", lambda: app.show("dashboard"), "ghost", "smartphone", small=True,
                       tip="Open the live tracker on your phone or any other device"),
              gap=12, margins=(16, 12, 12, 14))
        box.addWidget(self.tracker)

        self.log = W.frame()
        self.activity = Activity()
        W.column(self.log, W.row(None, W.label("What happened", "h2"), None,
                                 W.Button("Full log", lambda: app.show("log"), "ghost",
                                          small=True)), 6, self.activity,
                 margins=(16, 12, 12, 12))
        box.addWidget(self.log)
        self._round_sig = self._also_sig = None
        self.refresh()

    # --------------------------------------------------------------
    def refresh(self) -> None:
        app, h = self.app, self.hero
        eng = app.engine
        game = getattr(eng, "game", None) if eng else None
        running = bool(eng and eng.running)
        paused = running and eng.control.paused
        stats = game.stats if game is not None and running else None
        fields = round_of(app.cfg)
        task = (stats.current_task if stats else "") or ""
        runtime = _hm(stats.runtime()) if stats else ""

        h.dot.put("warn" if paused else "good" if running else "muted", running and not paused)
        cur = _current_field(fields, task) if running else (fields[0] if fields else None)
        field = cur.name if cur else next((f for f in constants.FIELDS if f in task.lower()), "")
        h.put(field)
        idle = app.cfg.gather.disable_gathering
        if running:
            doing, where = _doing(task)
            h.state.setText("Paused" if paused else doing)
            h.where.setText(where)
        elif idle or not fields:
            h.state.setText("Ready" if idle else "One thing left to do")
            h.where.setText("No gathering" if idle else "Pick a field")
        else:
            h.state.setText("Ready. First up")
            h.where.setText(nice(fields[0].name))
        W.set_role(h.where, "display" if len(h.where.text()) < 22 else "h1")
        h.how.setText(_field_summary(cur, app.cfg, long=True) if cur else "")
        h.meter.setVisible(running)
        h.hint.setVisible(not running)
        h.hint.setText(f"Press Start, or {app.cfg.hotkeys.start.upper()} in the game."
                       if fields or idle else "Then you can start.")
        pct = getattr(stats, "backpack", None) if stats else None
        mark = _bag_limit(cur, app.cfg) if cur else None
        h.comb.put((pct or 0) / 100, mark / 100 if mark else None)
        h.bag.setText(f"Backpack {pct}%" if pct is not None else "Backpack")
        h.limit.setText(f"goes home at {mark}%" if mark else "")

        self.strip.setVisible(running)
        if stats:
            counters = stats.counters
            field_min = int(sum(stats.field_seconds.values()) // 60)
            rc = counters.get("reconnects", 0)
            n = len(fields)
            for key, value, sub in (
                    ("runtime", runtime or "0m", f"{field_min} min in fields"),
                    ("gather trips", counters.get("gather trips", 0),
                     f"{n} field{'s' if n != 1 else ''} in turn"),
                    ("conversions", counters.get("conversions", 0),
                     "with the balloon" if app.cfg.convert.convert_balloon
                     else "without the balloon"),
                    ("resets", counters.get("resets", 0),
                     f"{rc} reconnect{'s' if rc != 1 else ''}")):
                self.figures[key][0].setText(str(value))
                self.figures[key][1].setText(sub)

        self._draw_round(fields, cur if running else None)
        self._draw_also()
        self.tracker.setVisible(app.cfg.dashboard.enabled)
        self.log.setVisible(running or bool(app.log_lines))
        self.activity.put(app.log_lines[-60:])

    def _draw_round(self, fields: list[FieldSlot], cur) -> None:
        cfg = self.app.cfg
        farmed = cfg.material.first if fields is not cfg.gather.fields else ""
        sig = [(f.name, _field_summary(f, cfg)) for f in fields], cur.name if cur else None, farmed
        if sig == self._round_sig:
            return
        self._round_sig = sig
        W.clear(self.round)
        if not fields:
            self.round.addWidget(W.label("No fields yet.", "muted"))
        if farmed:
            self.round.addWidget(W.label(f"{nice(farmed)} first, so it goes here:", "muted", wrap=True))
        for i, f in enumerate(fields):
            self.round.addWidget(FieldRow(f.name, _field_summary(f, self.app.cfg), f is cur,
                                          i == 0, i == len(fields) - 1))

    def _draw_also(self) -> None:
        on = switched_on(self.app.cfg)
        jobs = {k: spec for pages in self.app.under("jobs").values() for k, spec in pages.items()
                if k in on}
        sig = [(k, on[k]) for k in jobs]
        if sig == self._also_sig:
            return
        self._also_sig = sig
        W.clear(self.also)
        if not jobs:
            self.also.addWidget(W.label("Only gathering and making honey. It can also visit "
                                        "dispensers, do quests, grow planters and more.",
                                        "muted", wrap=True))
        for k, spec in jobs.items():
            door = W.Door(spec.title, spec.icon, on[k], True, small=True, art=spec.art)
            door.clicked.connect(lambda _=False, k=k: self.app.show(k))
            self.also.addWidget(door)


class Activity(QWidget):
    """The last lines of the log, newest first, as many as fit."""

    LINE = 27

    def __init__(self):
        super().__init__()
        self.lines: list = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(8 * self.LINE)

    def put(self, lines: list) -> None:
        if lines != self.lines:
            self.lines = list(lines)
            self.update()

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        if not self.lines:
            p.setFont(T.font(15))
            p.setPen(QColor(c.muted))
            p.drawText(QRectF(self.rect()).adjusted(0, 4, 0, 0), Qt.AlignmentFlag.AlignTop,
                       "Nothing yet.")
            return
        clock, f = T.font(14, family=T.MONO), T.font(15)
        room = self.width() - 88
        m = QFontMetrics(f)
        for i, line in enumerate(reversed(self.lines)):
            y = i * self.LINE
            if y + self.LINE > self.height():
                break
            p.setOpacity(1 if i == 0 else 0.88)
            p.setFont(clock)
            p.setPen(QColor(c.muted))
            p.drawText(QRectF(0, y, 80, self.LINE), Qt.AlignmentFlag.AlignVCenter, line.time)
            p.setFont(f)
            p.setPen(QColor(c.bad if line.level >= 40 else c.warn if line.level >= 30
                            else c.text if i == 0 else c.soft))
            p.drawText(QRectF(82, y, room, self.LINE), Qt.AlignmentFlag.AlignVCenter,
                       m.elidedText(line.text.split("\n")[0], Qt.TextElideMode.ElideRight, room))


# ------------------------------------------------------------------- gather
class FieldTile(W.Press):
    """A field in the picker, with its picture."""

    def __init__(self, name: str, used: bool):
        super().__init__()
        self.name, self.used, self.note = name, used, ""
        self.setAccessibleName(nice(name))

    def sizeHint(self) -> QSize:
        return QSize(118, 136)

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        _picked_box(p, self, bool(self.note))
        scenery.draw_field(p, self.name, QRectF(7, 7, self.width() - 14, 80), 8)
        p.setFont(T.font(15, 600))
        p.setPen(QColor(c.text))
        p.drawText(QRectF(0, 91, self.width(), 20), Qt.AlignmentFlag.AlignCenter, nice(self.name))
        p.setFont(T.font(13))
        p.setPen(QColor(c.muted))
        zone = constants.FIELDS[self.name].get("zone", 0)
        p.drawText(QRectF(0, 111, self.width(), 18), Qt.AlignmentFlag.AlignCenter,
                   self.note or ("Already picked" if self.used else f"{zone} bees" if zone
                                 else "Open to all"))
        W._focus_ring(p, self, 10)


def pick_field(parent: QWidget, used: set[str]) -> str:
    """Ask for a field, by its picture. "" when none was picked."""
    box = W.Dialog(parent, "Pick a field", yes="")
    box.card.setFixedWidth(780)
    picked: list[str] = []
    tiles = []
    for name in sorted(constants.FIELDS, key=lambda n: (constants.FIELDS[n]["zone"], n)):
        tile = FieldTile(name, name in used)
        tile.clicked.connect(lambda _=False, n=name: (picked.append(n), box.accept()))
        tiles.append(tile)
    box.inside.addWidget(W.TileGrid(tiles, 114))
    box.exec()
    return picked[0] if picked else ""


class RoundRow(QWidget):
    """A field in the list on the Fields page."""

    def __init__(self, page: GatherPage, i: int, f: FieldSlot, on: bool):
        super().__init__()
        self.on = on
        self.hot = W.Glide(self, 0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.name, self.note = W.label(nice(f.name), "strong"), W.label("", "small", wrap=True)
        self.swatch = W.Swatch(f.name, 42)
        self.put(f, page.app.cfg)
        text = W.column(None, None, self.name, self.note, None, gap=1)
        line = W.row(self, self.swatch, margins=(12, 0, 8, 0), gap=12)
        line.addLayout(text, 1)
        n = len(page.app.cfg.gather.fields)
        if n > 1:
            arrows = W.column(gap=0)
            for icon, d in (("chevron-up", -1), ("chevron-down", 1)):
                b = W.Button("", lambda d=d: page.move(i, i + d), "ghost", icon, small=True,
                             tip="Earlier" if d < 0 else "Later")
                b.setFixedSize(34, 30)
                b.setEnabled(0 <= i + d < n)
                arrows.addWidget(b)
            line.addLayout(W.column(None, None, arrows, None))

    def put(self, f: FieldSlot, cfg: Config) -> None:
        self.name.setText(nice(f.name))
        self.note.setText(_field_summary(f, cfg))
        self.swatch.put(f.name)

    def enterEvent(self, _event) -> None:
        self.hot.to(1)

    def leaveEvent(self, _event) -> None:
        self.hot.to(0)

    def paintEvent(self, _event) -> None:
        c, p = T.C, W._painter(self)
        p.setPen(QPen(QColor(c.honey_lo) if self.on else T.mix(c.line, c.edge, self.hot.at), 1))
        p.setBrush(QColor(c.tint) if self.on else T.mix(c.card, c.hover, self.hot.at))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 11, 11)


class GatherPage(Page):
    title = "Fields"
    subtitle = "One field per trip, from top to bottom."

    def __init__(self, app):
        super().__init__(app)
        self.selected = 0
        self.more = False           # the picked field's rarely used options, open or not
        box = self.scrolling(WIDE)

        self.farm, self.farm_text = W.frame(), W.label("", "strong", wrap=True)
        line = W.row(self.farm, gap=16, margins=(16, 12, 12, 12))
        line.addWidget(self.farm_text, 1)
        line.addWidget(W.Button("Change", lambda: app.show("material"), small=True,
                                tip="Change what it farms first"))
        box.addWidget(self.farm)
        main = W.row(None, gap=14)
        side = QWidget()
        side.setFixedWidth(264)
        self.list_box = W.column(gap=0)
        add = W.Button("Add a field", self.add_field, icon="plus")
        add.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        W.column(side, self.list_box, add, None, gap=8)
        self.detail = W.frame()
        self.detail_box = W.column(self.detail, margins=(20, 20, 20, 20))
        main.addWidget(side)
        main.addWidget(self.detail, 1)
        box.addLayout(main)

        # The rest of GatherSettings, as ordinary settings.
        self.form = Form([app.cfg.gather], app.mark_dirty, "gather")
        box.addSpacing(12)
        box.addWidget(self.form.widget)
        box.addSpacing(12)
        self.ways = Doors(app, "gather", box, 280)
        self.rows: list[RoundRow] = []
        self._say_farm()
        self.render_all()

    # the round ------------------------------------------------------
    def render_all(self) -> None:
        self.most = self.app.cfg.convert.max_backpack
        fields = self.app.cfg.gather.fields
        self.selected = max(0, min(self.selected, len(fields) - 1))
        W.clear(self.list_box)
        self.rows = [RoundRow(self, i, f, i == self.selected) for i, f in enumerate(fields)]
        if self.rows:
            order = W.Reorder(self.rows, 70)
            order.picked.connect(self.select)
            order.moved.connect(self.move)
            self.list_box.addWidget(order)
        self.render_detail()

    def select(self, i: int) -> None:
        self.selected = i
        for j, r in enumerate(self.rows):
            r.on = j == i
            r.update()
        self.render_detail()

    def move(self, i: int, to: int) -> None:
        fields = self.app.cfg.gather.fields
        fields.insert(to, fields.pop(i))
        self.selected = to
        self.app.mark_dirty()
        self.render_all()

    def add_field(self, name: str = "") -> None:
        fields = self.app.cfg.gather.fields
        name = name or pick_field(self.widget, {f.name for f in fields})
        if not name:
            return
        fields.append(FieldSlot(name=name))
        self.selected = len(fields) - 1
        self.app.mark_dirty()
        self.render_all()

    def remove_field(self) -> None:
        fields = self.app.cfg.gather.fields
        if fields:
            del fields[self.selected]
            self.app.mark_dirty()
            self.render_all()

    def change_field(self) -> None:
        fields = self.app.cfg.gather.fields
        name = pick_field(self.widget, {f.name for f in fields})
        if name:
            fields[self.selected].name = name
            self.app.mark_dirty()
            self.render_all()

    def make_way(self, thing: Thing) -> QWidget | None:
        names = [f.name for f in self.app.cfg.gather.fields]
        if thing.key in names:
            self.select(names.index(thing.key))
            return self.rows[self.selected]
        if thing.part and names and not self.more:
            self.more = True
            self.render_detail()
        return None

    def refresh(self) -> None:
        self.ways.refresh()
        self._say_farm()
        if self.most != self.app.cfg.convert.max_backpack:      # changed under Going home
            self.render_all()

    def _say_farm(self) -> None:
        cfg = self.app.cfg
        on = materials.farmed(cfg) is not None
        self.farm.setVisible(on)
        if on:
            self.farm_text.setText(farming(cfg))

    # selected field -------------------------------------------------
    def render_detail(self) -> None:
        W.clear(self.detail_box)
        fields = self.app.cfg.gather.fields
        if not fields:
            self.detail_box.addWidget(W.label("No fields yet", "h1"))
            self.detail_box.addSpacing(4)
            self.detail_box.addWidget(W.label("Add one to choose where to gather.", "muted"))
            self.detail_box.addStretch(1)
            return
        f = fields[self.selected]
        info = constants.FIELDS.get(f.name, {"size": (0, 0)})

        zone = info.get("zone", 0)
        about = (f"{nice(scenery.colour_of(f.name))} field, {info['size'][0]} by "
                 f"{info['size'][1]} flowers" + (f", for {zone} bees or more" if zone else ""))
        head = W.row(None, W.column(None, W.label(nice(f.name), "h1"),
                                    W.label(about, "muted", wrap=True), gap=2),
                     W.Button("Change", self.change_field, small=True),
                     W.Button("Remove", self.remove_field, "ghost", "trash-2", small=True,
                              tip="Remove this field"), gap=6)

        def put(**values) -> None:
            for k, v in values.items():
                setattr(f, k, v)
            self.app.mark_dirty()
            self.rows[self.selected].put(f, self.app.cfg)

        mins = number(f.gather_minutes or None, lambda n: put(gather_minutes=n or 0.0), 0, 600, "min",
                      "No limit")
        mins.setToolTip("Leave it empty to stay until the bag is full")
        bag = number(f.max_backpack, lambda n: put(max_backpack=int(n)), 10, 100, "%", whole=True)
        same = _style_name(FieldSlot(), self.app.cfg)
        style = W.Segmented(f.style, [("", f"As set ({same})"), ("smart", "Smart"),
                                      ("hop", "Hop")])
        style.setAccessibleName("How the AI moves")
        style.changed.connect(lambda v: put(style=v))
        home = W.Select(f.return_method, [("walk", "Walk"), ("reset", "Reset")])
        home.changed.connect(lambda v: put(return_method=v))
        turns = W.Slider("Turn the camera on arrival", f.turn_camera, -4, 4, 1,
                         lambda v: "No" if not v else f"{abs(v) * 45:g}° "
                         + ("right" if v > 0 else "left"), zero=0)
        turns.changed.connect(lambda v: put(turn_camera=int(v)))
        always = constants.goes_home_by(f.name, "walk") == "reset"
        # A bag limit above the one for every field would never be reached.
        most = self.most
        limit = W.label(f"It goes home at {most}% from every field. That's set under Going home, below.", "small",
                        wrap=True)
        limit.setVisible(f.max_backpack > most)
        bag.textEdited.connect(lambda _t: limit.setVisible(f.max_backpack > most))
        more = W.Fold("More options", "How the AI moves, the camera", self.more)
        more.head.toggled.connect(lambda on: setattr(self, "more", on))
        moves = QWidget()
        W.column(moves, W.label("How the AI moves", "soft"), 6, W.row(None, style, None), 18)

        photo, plan = W.Picture(f.name, 210), Plan()
        W.row(photo, None, plan, margins=(10, 10, 10, 10))

        def patterned() -> None:
            self.app.mark_dirty()
            self.rows[self.selected].put(f, self.app.cfg)

        def pasted() -> None:
            patterned()
            self.render_detail()
        self.pattern = PatternBox(f, self.app.cfg, moves, patterned, pasted, self.app.toast.put, plan)
        turns.changed.connect(lambda _v: self.pattern.render_all())
        for item in (moves, turns):
            W.add(more.box, item)
        right = W.column(None, head, 20, self.pattern, 14, grid(
                             [("Leave after", mins), ("Or with a bag of", bag), ("Way home", home)]),
                         8, limit, W.label(
                             f"From {nice(f.name)} it always resets." if always else
                             "Walking keeps your pollen. A reset empties the bag.", "small",
                             wrap=True), 14, more, None)
        self.detail_box.addWidget(photo)
        self.detail_box.addSpacing(18)
        self.detail_box.addLayout(right)


# ---------------------------------------------------------------------- log
class LogPage(Page):
    title = "Log"
    subtitle = "Everything the macro did since you opened it."

    def __init__(self, app):
        super().__init__(app)
        inner = QWidget()
        self.box.addWidget(inner)
        self.find = W.Entry("", 300, hint="Show only lines with…")
        self.find.setAccessibleName("Show only lines with…")
        self.find.unit = None
        self.find.textChanged.connect(self._again)
        self.copied = W.Button("Copy", self._copy, icon="copy")
        card = W.frame()
        self.text = QPlainTextEdit(readOnly=True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.text.setMaximumBlockCount(4000)
        W.column(card, self.text, margins=(12, 10, 6, 10))
        W.column(inner, W.row(None, self.find, None, self.copied), card, gap=12,
                 margins=(28, 4, 28, 28))
        self.last = None

    def _again(self) -> None:
        self.text.clear()
        self.last = None
        self.refresh()

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        self.app.toast.put("Copied the log")

    def refresh(self) -> None:
        lines = self.app.log_lines
        if not lines or lines[-1] is self.last:
            return
        at = next((i + 1 for i in range(len(lines) - 1, -1, -1) if lines[i] is self.last), 0)
        self.last = lines[-1]
        want = self.find.text().lower()
        bar = self.text.verticalScrollBar()
        stay = bar.value() < bar.maximum() - 4      # scrolled up to read something
        was = bar.value()
        for line in lines[at:]:
            if want in line.text.lower():
                self.text.appendPlainText(f"{line.time}  {line.text}")
        bar.setValue(was if stay else bar.maximum())


# ------------------------------------------------------------------ helpers
def _hm(seconds: float) -> str:
    h, rem = divmod(int(seconds), 3600)
    return f"{h}h {rem // 60}m" if h else f"{rem // 60}m"


def _style_name(f: FieldSlot, cfg: Config) -> str:
    return (f.style or cfg.ai.style).capitalize()


def _bag_limit(f: FieldSlot, cfg: Config) -> int:
    """Convert's own limit ends a trip too, so the lower of the two counts."""
    return min(f.max_backpack, cfg.convert.max_backpack)


def _field_summary(f: FieldSlot, cfg: Config, long: bool = False) -> str:
    if long:
        way = constants.goes_home_by(f.name, f.return_method)
        until = f"For up to {f.gather_minutes:g} minutes" if f.gather_minutes else "Until the bag is full"
        return (f"{until}, then "
                f"{'it walks home' if way == 'walk' else 'it resets to go home'}")
    return ((f"{f.gather_minutes:g} min or " if f.gather_minutes else "")
            + f"{_bag_limit(f, cfg)}% full"
            + (", by a pattern" if f.walk.name else ""))


def _current_field(fields: list[FieldSlot], task: str) -> FieldSlot | None:
    task = (task or "").lower()
    for f in sorted(fields, key=lambda f: -len(f.name)):
        if f.name in task:
            return f
    return None


def switched_on(cfg: Config) -> dict[str, str]:
    """What's on, in a few words, by the page it's on. A page without a word is off."""
    c, out = cfg.collect, {}

    def some(values: dict[str, bool]) -> list[str]:
        return [nice(k) for k, v in values.items() if v]

    def few(names: list[str], most: int = 3) -> str:
        return ", ".join(names[:most]) + (f" and {len(names) - most} more"
                                          if len(names) > most else "")
    out["material"] = nice(cfg.material.first) if materials.farmed(cfg) else ""
    out["stops"] = few(some(c.dispensers) + some(c.extras)
                       + ["Ant Challenge"] * c.ant_challenge)
    out["bugs"] = few(some(c.bug_runs) + some(c.bosses) + ["Mondo Chick"] * (c.mondo != "off"))
    out["planters"] = "On" if cfg.planters.enabled else ""
    out["quests"] = few([label_for(k).title() for k in (*GIVERS, "one_time") if getattr(cfg.quests, k)])
    out["boosters"] = few(some(c.field_boosters))
    out["fieldboost"] = "On" if cfg.field_boost.enabled else ""
    out["fielditems"] = few([nice(i.item) for i in cfg.field_items.items if i.item != "none"]) \
        if cfg.field_items.enabled else ""
    out["memory"] = few(some(c.memory_match))
    out["machines"] = few([name for name, on in (
        ("Blender", any(s.item != "none" for s in c.blender)),
        ("Wind Shrine", any(s.item != "none" for s in c.wind_shrine)),
        ("Sticker Printer", c.sticker_printer != "off"),
        ("Sticker Stack", c.sticker_stack != "off")) if on])
    out["beesmas"] = few(some(c.beesmas)) if c.beesmas_time != "off" else ""
    out["vichop"] = "On" if cfg.vichop.enabled else ""
    out["mondohop"] = "On" if cfg.mondo_hop.enabled else ""
    out["serverhop"] = "On" if cfg.server_hop.enabled else ""
    out["team"] = {"host": "Hosting", "join": "Joining", "website": "On your website"}.get(
        cfg.relay.mode, "")
    out["tadsync"] = cfg.tad_sync.role.title() if cfg.tad_sync.enabled else ""
    out["robobear"] = cfg.robo_bear.role.title() if cfg.robo_bear.enabled else ""
    slots = [s.name or f"Slot {s.slot}" for s in cfg.hotbar if s.enabled]
    out["hotbar"] = few(slots)
    out["reconnect"] = "On" if cfg.reconnect.enabled else ""
    out["discord"] = "On" if cfg.discord.webhook_url or cfg.discord.bot_token else ""
    out["dashboard"] = "On" if cfg.dashboard.enabled else ""
    return {k: v for k, v in out.items() if v}
