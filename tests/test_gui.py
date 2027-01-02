"""The settings window: builds every page, edits and saves a preset, and shrinks.

Drawn without a screen, so it runs anywhere PySide6 does."""

from __future__ import annotations

import dataclasses
import os
import time

import cv2
import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)     # OpenCV's on Linux isn't ours
QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QImage, QPixmap  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

import bssmacro.gui.app as gui  # noqa: E402
import bssmacro.gui.pages as pages_module  # noqa: E402
import bssmacro.gui.patterns as patterns_page  # noqa: E402
import bssmacro.gui.planters as planters_page  # noqa: E402
from bssmacro import album, config, experimental, planting, relay  # noqa: E402
from bssmacro.config import AIGatherSettings, FieldItem, FieldItemSettings, Config, FieldSlot, HotbarSlot, PatternCard  # noqa: E402
from bssmacro.constants import FIELDS  # noqa: E402
from bssmacro.core import scripts  # noqa: E402
from bssmacro.gui import forms, scenery  # noqa: E402
from bssmacro.gui import theme as T  # noqa: E402
from bssmacro.gui import widgets as W  # noqa: E402
from bssmacro.state import State  # noqa: E402
from bssmacro.stats import Stats  # noqa: E402
from bssmacro.team import Team  # noqa: E402

LEFT = Qt.MouseButton.LeftButton


class FakeSender:
    """The page from anywhere, without the internet."""

    site, sent, problem = "https://example.com", 1.0, ""
    watched = False

    def __init__(self):
        self.keys = type("Keys", (), {"shown": "K7QM-4X2P", "link": lambda self, site: site + "/#K7QM4X2P"})()

    def renew(self):
        self.keys.shown = "ABCD-EFGH"


class FakePage:
    """The live tracker's page on this PC, without a server."""

    def __init__(self, lan):
        self.lan = lan

    def address(self, phone=False):
        return f"http://{'192.168.1.5' if phone else 'localhost'}:8765/{'?key=k' * self.lan}"


class FakeEngine:
    """Never plays, so no test can press a key."""

    def __init__(self, cfg):
        self.cfg, self.running, self.game, self.on_status = cfg, False, None, None
        self.control = type("Control", (), {"paused": False})()
        self.attach_pages()
        self.team = Team(cfg)

    def attach_team(self):
        self.lines = getattr(self, "lines", 0) + 1

    def attach_discord(self):
        self.bots = getattr(self, "bots", 0) + 1

    def attach_pages(self):
        self.dashboard = FakePage(self.cfg.dashboard.lan)
        self.sender = FakeSender() if self.cfg.dashboard.remote else None

    def start(self):
        problems = self.cfg.validate()
        if problems:
            raise ValueError(problems[0])
        self.running = True
        self.game = type("Game", (), {"stats": Stats(), "quests": {}, "state": State(None)})()

    def pause(self):
        self.control.paused = not self.control.paused

    def stop(self):
        self.running = False


@pytest.fixture(scope="module", autouse=True)
def qt():
    """For every test here, also one that doesn't ask for ``app``: without it Qt crashes on
    loading a font, and takes along the whole worker that happened to start with that test."""
    yield QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def app(qt, tmp_path, monkeypatch):
    monkeypatch.setattr(gui, "start_hotkeys", lambda *a, **k: None)
    monkeypatch.setattr(gui, "Engine", FakeEngine)
    monkeypatch.setattr(album, "FOLDER", tmp_path / "shots")
    scenery.look_again()
    Config().save(tmp_path / "p.yaml")          # not the first time it's opened
    app = gui.App(tmp_path / "p.yaml")
    app.window.show()
    yield app
    app.close()
    # Or every window of every test stays: some thousands of widgets, which hold up a later one.
    for left in qt.topLevelWidgets():
        left.deleteLater()
    qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt.processEvents()


def soon(so, seconds=5):
    """Wait for something, as long as it takes on a busy PC."""
    end = time.monotonic() + seconds
    while not so() and time.monotonic() < end:
        QTest.qWait(10)
    return so()


def test_memory_match_prizes_are_picked_for_each_board(app):
    app.show("memory")
    form, c = app.pages["memory"].form, app.cfg.collect
    fold = form.folds["memory_mega"]
    assert fold.head.note == "Any prize" and form.folds["memory_skip"].head.note == "None picked"
    chips = fold.findChild(W.Chips)
    assert "coconuts" in chips.options and "neonberries" not in chips.options
    fold.open()
    QTest.mouseClick(chips.tiles["coconuts"], LEFT)
    form.commit()
    assert fold.head.note == "1 picked" and c.memory_mega == ["coconuts"]
    assert c.memory_normal == c.memory_skip == []


def pages():
    return list(gui.PAGES)


def test_every_field_and_job_has_its_picture_from_the_game(app):
    names = [scenery.file(f) + end for f in FIELDS for end in ("", "_s")] + ["hive"]
    assert [n for n in names if not (scenery.GAME / f"{n}.jpg").is_file()] == []
    art = [s.art for part in gui.UNDER["jobs"].values() for s in part.values()] + list(forms.ART.values())
    art += [f"token_{c}_boost" for c in ("blue", "red", "white")] 
    art += [planters_page._art(p) for p in planters_page.PLANTERS]
    art += [f"nectar_{n}" for n in planters_page.NECTAR_FIELDS]
    assert all(scenery.has(a) for a in art) and "" not in art
    # A field and an item can share a name: the field shows its field.
    assert not scenery._filled(scenery.shot("coconut"), 96, 54, 0.4).hasAlphaChannel()


def test_a_field_shows_the_players_own_pictures_by_turns(app, tmp_path):
    app.show("gather")
    field = app.cfg.gather.fields[0].name
    built_in = scenery.GAME / f"{scenery.file(field)}.jpg"
    photo = app.pages["gather"].widget.findChild(W.Picture)
    photo.turns.next()
    assert scenery.shots(scenery.file(field)) == [built_in] and photo.turns.turn == 0

    (tmp_path / "shots").mkdir()
    mine = [tmp_path / "shots" / f"{scenery.file(field)}_0{n}00_{n}.jpg" for n in (5, 7, 6)]
    for colour, path in zip(("#ff0000", "#00ff00", "#0000ff"), mine):
        pix = QPixmap(1280, 720)
        pix.fill(QColor(colour))
        pix.save(str(path))
    app.compact(True)                       # it played, and the window comes back
    app.compact(False)
    newest = [mine[1], mine[2], mine[0]]
    assert scenery.shots(scenery.file(field)) == newest
    seen = []
    for turn in range(4):
        assert soon(lambda: photo.turns.fade.at == 1)
        seen.append(photo.grab().toImage().pixelColor(photo.width() // 2, 100).name())
        photo.turns.next()
    assert [c[1:].index("f") // 2 for c in seen] == [1, 2, 0, 1]      # green, blue, red, green
    # The small ones too, and another field keeps the built-in one.
    assert scenery.shot(scenery.file(field) + "_s") in mine
    other = next(f for f in FIELDS if f != field)
    assert scenery.shot(scenery.file(other) + "_s").parent == scenery.GAME
    # One is replaced by a better one while the window shows them.
    newest[0].unlink()
    assert scenery.shots(scenery.file(field)) == newest[1:]

    app.show("settings")
    app.pages["settings"].own.click()
    assert not app.cfg.capture.own_pictures and scenery.shots(scenery.file(field)) == [built_in]
    app.pages["settings"].own.click()
    assert scenery.shots(scenery.file(field)) == newest[1:]


def test_what_was_never_tried_in_roblox_says_so(app):
    app.show("jobs")
    doors = app.pages["jobs"].doors
    assert {k for k, d in doors.items() if d.tag} == set(experimental.PAGES)
    for page in experimental.PAGES:
        app.show(page)
        shown = [x.text() for x in app.pages[page].widget.findChildren(QtWidgets.QLabel)]
        assert experimental.TAG in shown and experimental.PAGES[page] in shown, page
    app.show("stops")
    rows = app.pages["stops"].form.rows
    assert rows["dispensers.glue dispenser"].note == experimental.TAG
    assert rows["dispensers.wealth clock"].note == ""
    assert len({t.sizeHint().height() for k, t in rows.items() if k.startswith("dispensers.")}) == 1
    app.show("quests")
    rows = app.pages["quests"].form.rows
    assert rows["riley_bee"].note and not rows["bucko_bee"].note
    assert experimental.TAG in [x.text() for x in rows["one_time"].findChildren(QtWidgets.QLabel)]


def test_every_page_builds_and_saves(app):
    app.cfg.gather.fields.append(FieldSlot(name="sunflower"))
    for key in pages():
        app.show(key)
        assert not app.window.grab().isNull()
    assert not app.dirty                    # just looking changes nothing
    gather = app.pages["gather"]
    gather.select(1)
    gather.add_field("rose")
    assert len(app.cfg.gather.fields) == 3 and app.dirty
    app.pages["hive"].hive.set_value("red")
    app.pages["hive"]._use()
    assert app.cfg.planters.goals[0].nectar == "invigorating"
    app.show("convert")
    assert app.save() and not app.dirty
    loaded = Config.load(app.preset)
    assert loaded.ai.hive_color == "red" and loaded.convert.max_backpack == 95
    assert [f.name for f in loaded.gather.fields] == ["pine tree", "sunflower", "rose"]


def test_saving_untouched_pages_changes_no_setting(app):
    before = app.cfg.to_dict()
    for key in pages():
        app.show(key)
    assert app.save()
    assert Config.load(app.preset).to_dict() == before == Config().to_dict()


def test_a_wrong_number_is_refused(app, monkeypatch):
    said = []
    monkeypatch.setattr(W, "tell", lambda _w, _title, text: said.append(text))
    app.show("hive")
    box = app.pages["hive"].form.rows["walkspeed"].findChild(W.Entry)
    box.setText("fast")
    assert not app.save() and "walk speed" in said[0] and box.property("bad")
    box.setText("33.35")
    assert app.save() and app.cfg.character.walkspeed == 33.35
    assert not box.property("bad")


def test_switches_tiles_keys_and_lists(app):
    app.show("stops")
    QTest.mouseClick(app.pages["stops"].form.rows["dispensers.glue dispenser"], LEFT)
    assert app.dirty
    app.show("hotkeys")
    key = app.pages["hotkeys"].form.rows["start"].findChild(W.KeyPicker)
    QTest.mouseClick(key, LEFT)
    QTest.keyClick(key, Qt.Key.Key_F6)
    app.show("hotbar")
    editor = app.pages["hotbar"].form.widget
    editor.remove(0)
    editor.add()
    app.show("quests")
    QTest.mouseClick(app.pages["quests"].form.rows["polar_bear"], LEFT)
    assert app.save()
    cfg = Config.load(app.preset)
    assert cfg.collect.dispensers["glue dispenser"] and cfg.collect.dispensers["wealth clock"]
    assert cfg.hotkeys.start == "f6" and cfg.quests.polar_bear
    assert [s.slot for s in cfg.hotbar] == [3, 4, 5, 6, 7, HotbarSlot().slot]


def test_an_item_to_use_is_picked_with_its_time_and_picture(app):
    app.show("fielditems")
    form = app.pages["fielditems"].form
    QTest.mouseClick(form.rows["enabled"].findChild(W.Toggle), LEFT)
    editor = form.rows["items"]
    editor.add()
    pick = editor.findChild(W.Select)
    assert ("blue extract", "Blue extract, 10 min") in pick.options
    assert {v for v, _ in pick.options if not pick.picture(v)} == {     # we have no shot of these
        "none", "purple potion", "marshmallow bee", "white balloon", "red balloon", "pink balloon"}
    pick._pick("blue extract")
    editor.findChild(W.Entry).setText("3")
    again = editor.findChild(W.Toggle)
    QTest.mouseClick(again, LEFT)
    assert app.save()
    assert Config.load(app.preset).field_items == FieldItemSettings(
        True, False, [FieldItem("blue extract", 3, True)])


def test_search_finds_a_setting_and_goes_there(app):
    app.found.find("walk speed")
    assert (app.found.hits[0].page, app.found.hits[0].key) == ("hive", "walkspeed")
    app.found.go()
    assert app.current == "hive"
    app.found.find("studs per pixel")           # folded away under More options
    app.found.go()
    form = app.pages["ai"].form
    assert app.current == "ai" and form.folds["studs_per_pixel"].inside.isVisible()
    for text, page in (("vic hop", "vichop"),       # what it was called before
                       ("dark mode", "settings"),   # words that aren't on the screen
                       ("how do i change my speed", "hive"), ("report", "help"),
                       ("balons", "ai"),            # a typo
                       ("rose", "gather"), ("neonberries", "memory")):
        app.found.find(text)
        assert page in [t.page for t in app.found.hits[:3]], text
    app.found.find("qqqq")
    assert not app.found.hits and "qqqq" in app.found.note.text()
    app.found.find("")
    assert app.found.isHidden()


def on_screen(page):
    """The name of everything on a page that can be pressed, picked or filled in, and its
    headings."""
    out = set()
    for w in page.widget.findChildren(QtWidgets.QWidget):
        if not w.isVisibleTo(page.widget) or isinstance(w, planters_page.TrackChip):
            continue
        name = w.accessibleName()
        if isinstance(w, (QtWidgets.QAbstractButton, QtWidgets.QLineEdit, W.Segmented, W.Slider)):
            out.add(name or getattr(w, "text", str)() or f"a {type(w).__name__} without a name")
        elif isinstance(w, QtWidgets.QLabel) and w.property("role") == "h2":
            out.add(w.text())
        if isinstance(w, W.Segmented):
            out |= {text for _, text in w.options}
    return {n.split(" (")[0] for n in out}      # "Until it's fully grown (4 h)"


def test_the_search_finds_everything_on_every_page(app):
    """andrew, Dec 30: "the search bar also doesn't search for every single thing"."""
    app.cfg.gather.fields.append(FieldSlot(name="rose"))
    app.cfg.gather.fields[0].walk.name = "cornerxsnake"
    app.cfg.planters.allowed_planters.update(candy=True, tacky=True, pesticide=True)
    seen: dict[str, set] = {}

    def look(key):
        page = app.pages[key]
        for fold in page.widget.findChildren(W.Fold):
            fold.open()
        QTest.qWait(5)
        seen.setdefault(key, set()).update(on_screen(page))
    for key in pages():
        app.show(key)
        look(key)
    page = app.pages["gather"]
    page.more = True
    for i in (0, 1):                                # by a pattern, and by the AI
        page.select(i)
        look("gather")
    page = app.pages["planters"]
    app.show("planters")
    app.cfg.planters.harvest = "hours"
    for tab, _ in planters_page.TABS:
        page.tab = tab
        page.rebuild()
        look("planters")
    page.set(rebuild=True, mode="manual")
    for clock in (False, True):
        page.cfg.follow_clock = clock
        page._add_track(0)
        page.cfg.cycles[0].tracks[-1].hours = 2.0
        page.rebuild()
        look("planters")
    # Said of one of a list ("Rose's next field"), of what's in a file, or by pictures.
    ours = {"Default", "P", "Earlier", "Later", "Higher priority", "Lower priority", "None"}
    missing = []
    for key, names_ in seen.items():
        for name in sorted(names_ - ours - {s.title for s in gui.PAGES.values()}):
            hits, guess = app.found.index.find(name)
            if guess or not any(t.page == key for t in hits):
                missing.append(f"{key}: {name}")
    assert not missing, "\n".join(missing)


def test_whatever_is_found_lights_up_on_its_page(app, monkeypatch):
    app.cfg.gather.fields.append(FieldSlot(name="rose"))
    app.cfg.gather.fields[0].walk.name = "cornerxsnake"
    app.cfg.planters.allowed_planters.update(candy=True)
    lit = []
    monkeypatch.setattr(forms, "light_up", lambda w, scroll: lit.append(w))
    monkeypatch.setattr(pages_module, "light_up", lambda w, scroll: lit.append(w))
    monkeypatch.setattr(pages_module.QTimer, "singleShot", lambda ms, do: (
        QtWidgets.QApplication.processEvents(), do()))
    dead = []
    for thing in app.found.index.things:
        if thing.key:
            lit.clear()
            app.show(thing.page)
            app.pages[thing.page].reveal(thing)
            if not lit:
                dead.append(f"{thing.page}: {thing.name}")
    assert not dead, "\n".join(dead)
    app.pages["planters"].reveal(next(t for t in app.found.index.things if t.name == "Build nectars"))
    assert app.pages["planters"].tab == "harvest"
    app.found.find("rose")
    app.found.go()
    assert app.current == "gather" and app.pages["gather"].selected == 1


def test_nothing_to_press_is_too_small(app):
    app.cfg.gather.fields.append(FieldSlot(name="rose"))
    app.cfg.planters.allowed_planters.update(candy=True)
    small = {f"{key}: {b.accessibleName() or b.text()} {b.width()}x{b.height()}"
             for key in pages() if app.show(key) is None and QTest.qWait(5) is None
             for b in app.window.findChildren(QtWidgets.QAbstractButton)
             if b.isVisible() and min(b.width(), b.height()) < 28}
    assert not small


def test_no_page_is_wider_than_a_small_screen(app):
    """A laptop of 1366 by 768 at 125% has 1093 by 614 to give."""
    app.window.setMinimumSize(1093, 574)
    app.window.resize(1093, 574)
    app.cfg.gather.fields[0].walk.name = "cornerxsnake"
    app.cfg.planters.allowed_planters.update(candy=True, tacky=True)
    wide = {}

    def look(key):
        page = app.pages[key]
        for fold in page.widget.findChildren(W.Fold):
            fold.open()
        QTest.qWait(5)
        if page.scroll and page.scroll.widget().minimumSizeHint().width() > page.scroll.viewport().width():
            wide[key] = page.scroll.widget().minimumSizeHint().width()
    for key in pages():
        app.show(key)
        look(key)
    app.show("planters")
    for tab, _ in planters_page.TABS:
        app.pages["planters"].tab = tab
        app.pages["planters"].rebuild()
        look("planters")
    app.pages["planters"].set(rebuild=True, mode="manual")
    app.pages["planters"]._add_track(0)
    look("planters")
    assert not wide


def test_what_a_page_says_about_itself_fits_a_small_screen(app):
    app.window.setMinimumSize(1093, 574)
    app.window.resize(1093, 574)
    cut = []
    for hub in ("jobs", "gather", "settings", "help"):
        app.show(hub)
        QTest.qWait(5)
        cut += [d.note for d in app.window.findChildren(W.Door) if d.isVisible() and not d.small
                and QFontMetrics(T.font(14)).horizontalAdvance(d.note) > d.width() - 14 - (56 if d.art else 42) - 53]
    assert not cut
    assert "localhost" not in forms.help_for(config.RelaySettings, "port")      # that's the live tracker's
    assert forms.option("blue flower") == "Blue Flower" and forms.option("keep_old") == "Keep old"


def test_every_setting_is_shown_or_hidden_on_purpose():
    """A new setting shows up without anyone telling the window about it."""
    for f in dataclasses.fields(Config):
        value = getattr(Config(), f.name)
        if not dataclasses.is_dataclass(value):
            continue
        cls = type(value)
        shown = {n for _, _, names in forms.groups_for(cls) for n in names}
        hidden = {h.split(".")[1] for h in forms.HIDDEN if h.startswith(cls.__name__ + ".")}
        assert shown | hidden == {x.name for x in dataclasses.fields(cls)}
        assert not shown & hidden

    @dataclasses.dataclass
    class AIGatherSettings2(AIGatherSettings):
        brand_new: bool = False
    AIGatherSettings2.__name__ = "AIGatherSettings"
    assert ("Other", "", ["brand_new"]) in forms.groups_for(AIGatherSettings2)


def test_every_setting_has_one_page():
    """However the settings are spread over the pages, none gets lost or shown twice."""
    for f in dataclasses.fields(Config):
        value = getattr(Config(), f.name)
        if not dataclasses.is_dataclass(value) or f.name == "planters":     # a page of its own
            continue
        cls = type(value)
        there = [n for key, spec in gui.PAGES.items() if f.name in spec.attrs
                 for _, _, names in forms.groups_for(cls, key) for n in names]
        assert sorted(there) == sorted(n for _, _, names in forms.groups_for(cls) for n in names)


def test_the_first_time_it_asks_a_few_questions(tmp_path, app):
    new = gui.App(tmp_path / "new.yaml")
    try:
        new.window.show()
        page = new.pages["setup"]
        assert new.current == "setup" and new.side.isHidden() and new.head.isHidden()
        page._pick_hive("white")
        page.bees.setText("12")
        page._next()
        page.speed.setText("fast")
        page._next()
        assert page.at == 1 and "walk speed" in page.wrong.text()
        page.speed.setText("33.35")
        page._next()
        # Only fields twelve bees can get into, so not Pine Tree any more.
        assert page.at == 2 and "pine tree" not in {t.name for t in page.tiles}
        page._next()
        assert page.at == 2 and "at least one" in page.wrong.text()
        for name in ("pineapple", "spider"):
            QTest.mouseClick(next(t for t in page.tiles if t.name == name), LEFT)
        page.go(1)                          # going back forgets nothing
        assert page.speed.text() == "33.35"
        page._next()
        page._next()
        assert not new.preset.exists()      # nothing is kept until it's done
        page._next()
        assert new.current == "home" and not new.side.isHidden()
        cfg = Config.load(new.preset)
        assert [f.name for f in cfg.gather.fields] == ["pineapple", "spider"]
        assert cfg.character.walkspeed == 33.35 and cfg.character.hive_bees == 12
        assert cfg.ai.hive_color == "white" and cfg.convert.max_backpack == 80
    finally:
        new.close()
    again = gui.App(tmp_path / "new.yaml")
    assert again.current == "home"          # and never by itself again
    again.close()


@pytest.mark.parametrize("colour, bees, first", [("red", 40, ["pepper"]), ("red", 20, ["rose"]),
                                                  ("mixed", 20, ["pine tree"])])
def test_the_first_steps_start_from_a_field_for_the_hive(tmp_path, colour, bees, first):
    new = gui.App(tmp_path / "new.yaml")
    try:
        page = new.pages["setup"]
        page.bees.setText(str(bees))
        QTest.mouseClick(next(t for t in page.hives if t.colour == colour), LEFT)
        assert "not tried in Roblox" in page.new.text() and not page.new.isHidden()
        page._next()
        page._next()
        assert page.fields == first
        page._pick_field(next(t for t in page.tiles if t.name == "clover"))
        page.go(1)
        page._next()
        assert page.fields == [*first, "clover"]        # what was picked stays
        page._next()
        page._next()
        cfg = Config.load(new.preset)
        assert cfg.ai.hive_color == colour and not cfg.validate()
        assert [f.name for f in cfg.gather.fields] == [*first, "clover"]
    finally:
        new.close()


def test_the_hive_page_says_which_colors_are_new(app):
    app.show("hive")
    page = app.pages["hive"]
    assert page.new.isHidden()              # blue: tried
    page.hive.set_value("red")
    page._use()
    assert experimental.HIVES["red"] in page.new.text() and not page.new.isHidden()
    page.hive.set_value("blue")
    page._use()
    assert page.new.isHidden()


def test_going_through_the_first_steps_again_keeps_the_rest(app):
    app.cfg.gather.fields[:] = [FieldSlot(name="rose", gather_minutes=7), FieldSlot(name="spider")]
    app.cfg.convert.max_backpack = 60
    app.show("gather")
    app.show("setup")
    page = app.pages["setup"]
    for _ in range(page.STEPS):
        page._next()
    cfg = Config.load(app.preset)
    assert [(f.name, f.gather_minutes) for f in cfg.gather.fields] == [("rose", 7), ("spider", 15)]
    assert cfg.convert.max_backpack == 60   # the hive's color is the same, so this is too


def test_a_material_is_picked_and_said_wherever_fields_are(app):
    cfg = app.cfg
    cfg.gather.fields = [FieldSlot(name="sunflower")]
    cfg.character.hive_bees, cfg.ai.hive_color = 30, "blue"
    app.show("material")
    page = app.pages["material"]
    assert page.line.isHidden() and "your own fields" in page.where.text()
    page.tiles["blueberries"].click()
    page.tiles["strawberries"].click()              # one at a time
    assert cfg.material.first == "strawberries" and not page.tiles["blueberries"].value()
    assert [v for v, _ in page.field.options] == ["auto", "pepper", "rose", "strawberry", "mushroom", "cactus"]
    assert page.field.options[1][1] == "Pepper (35 bees)"
    page.field._pick("rose")
    assert cfg.material.field == "rose" and "Rose" in page.where.text()
    page.tiles["blueberries"].click()
    assert cfg.material.field == "auto" and "Pine Tree" in page.where.text()
    assert "Blueberry Dispenser" in page.more.text() and "Beetle" not in page.more.text()
    app.show("home")
    app.pages["home"].refresh()
    assert app.pages["home"].hero.where.text() == "Pine Tree"
    app.show("gather")
    app.pages["gather"].refresh()
    assert not app.pages["gather"].farm.isHidden() and "Pine Tree" in app.pages["gather"].farm_text.text()
    page.tiles["blueberries"].click()               # again: back to our own
    app.pages["gather"].refresh()
    assert cfg.material.first == "none" and app.pages["gather"].farm.isHidden()
    app.pages["home"].refresh()
    assert app.pages["home"].hero.where.text() == "Sunflower"


def test_changes_save_themselves(app):
    app.show("hive")
    box = app.pages["hive"].form.rows["walkspeed"].findChild(W.Entry)
    app.saving.setInterval(10)
    box.selectAll()
    QTest.keyClicks(box, "x")
    assert soon(lambda: "Not saved yet" in app.toast.lbl.text())
    assert app.dirty                        # and no question while typing
    box.selectAll()
    QTest.keyClicks(box, "31")
    assert soon(lambda: not app.dirty)
    assert Config.load(app.preset).character.walkspeed == 31


def test_extra_jobs_say_what_is_on_and_lead_back(app):
    app.show("home")
    app.pages["home"].refresh()
    app.show("jobs")
    doors = app.pages["jobs"].doors
    assert doors["stops"].note == "Wealth Clock" and doors["stops"].on
    assert not doors["quests"].on
    QTest.mouseClick(doors["quests"], LEFT)
    assert app.current == "quests" and app.back.isVisible() and app.nav.current == "jobs"
    QTest.mouseClick(app.pages["quests"].form.rows["bucko_bee"], LEFT)
    QTest.qWait(20)
    app.save()
    QTest.mouseClick(app.back, LEFT)
    assert app.current == "jobs" and doors["quests"].note == "Bucko Bee"
    assert not app.back.isVisible()


def test_running_shrinks_to_a_bar_that_leaves_the_keyboard_alone(app):
    app.start()
    app.engine.game.stats.current_task = "Travelling: pine tree_to_hive (cannon)"
    app.engine.game.stats.backpack = 40
    app._tick()
    bar = app.minibar
    assert bar.isVisible() and not app.window.isVisible()
    assert bar.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert bar.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert (bar.width(), bar.height()) == (640, 52)         # so it covers nothing the macro reads:
    from bssmacro.core import questlog
    screen = app.window.screen().availableGeometry()
    assert screen.contains(bar.geometry()) and bar.y() > screen.bottom() - questlog.UNDER   # not the quest log
    assert bar.pct.text() == "40%" and bar.task.text() == "Going home"
    app.pause()
    assert bar.task.text() == "Paused"
    app.compact(False)
    app.show("home")
    assert app.window.isVisible() and app.btn_stop.isVisible()
    assert not app.btn_start.isVisible()
    app.stop()
    assert app.btn_start.isVisible()


def test_it_shrinks_with_the_live_tracker_on(app, make_game, tmp_path, monkeypatch):
    """andrew, Dec 31: the tracker's sender lacked what Start calls on it. The macro played,
    but the window stayed. So the real engine and sender here."""
    from bssmacro.engine import Engine
    from bssmacro.watch import Keys, Sender

    def engine(cfg):
        def factory(cfg, control):
            game = make_game(cfg)
            game.control = game.mover.control = control
            game.focus_roblox = lambda: False       # waits for Roblox
            return game
        eng = Engine(cfg, game_factory=factory)
        eng.sender = Sender("https://example.com", None, keys=Keys(tmp_path / "watch.json"))
        return eng

    monkeypatch.setattr(gui, "Engine", engine)
    app.engine = None
    app.start()
    try:
        assert app.engine.running and app.minibar.isVisible() and not app.window.isVisible()
        app.pause()
        assert app.minibar.task.text() == "Paused"
    finally:
        app.stop()
    assert app.window.isVisible() and not app.minibar.isVisible()


def test_stop_and_start_at_once_stays_small(app):
    app.start()
    old = app.engine
    app._on_engine_status("Stopped")        # said while Start was already pressed again
    app.stop()
    app.start()
    assert app.engine is not old
    QTest.qWait(20)
    assert app.minibar.isVisible() and not app.window.isVisible()


def test_themes(app):
    for name in ("light", "dark"):
        app._other_theme()
        assert app.cfg.capture.theme == name
        for key in pages():
            app.show(key)
            app.window.grab()


def test_fields_drag_into_another_order(app):
    app.cfg.gather.fields[:] = [FieldSlot(name=n) for n in ("rose", "clover", "spider")]
    app.show("gather")
    page = app.pages["gather"]
    page.render_all()
    QTest.qWait(20)
    first = page.rows[0]
    QTest.mousePress(first, LEFT, pos=QPoint(60, 20))
    for y in (40, 90, 150):
        QTest.mouseMove(first, first.mapFromGlobal(first.parentWidget().mapToGlobal(QPoint(60, y))))
    QTest.mouseRelease(first, LEFT)
    QTest.qWait(300)
    assert [f.name for f in app.cfg.gather.fields] == ["clover", "spider", "rose"]


def pattern_box(app):
    app.cfg.gather.fields[:] = [FieldSlot(name="pine tree")]
    app.show("gather")
    page = app.pages["gather"]
    page.more = True
    page.render_all()
    QTest.qWait(20)
    return page, page.pattern


def control(box, name):
    return next((w for w in box.inside.findChildren(QtWidgets.QWidget) if w.accessibleName() == name), None)


def fill(box, name, text):
    w = control(box, name)
    w.setText(text)
    w.textEdited.emit(text)
    return w


def test_a_field_can_have_a_fixed_pattern(app, tmp_path):
    page, box = pattern_box(app)
    walk = lambda: app.cfg.gather.fields[0].walk  # noqa: E731
    assert not walk().name and box.pick.value() == ""       # the AI, unless asked
    assert not box.inside.isVisible() and not box.tag.isVisible() and not box.ai.isHidden()
    box.pick.changed.emit("cornerxsnake")
    QTest.qWait(20)
    assert walk().name == "cornerxsnake" and box.ai.isHidden() and box.inside.isVisible()
    assert len(box.plan.spots) > 5 and not box.plan.problem
    assert "by a pattern" in pages_module._field_summary(app.cfg.gather.fields[0], app.cfg)
    before = list(box.plan.spots)
    fill(box, "Length", "2.5")
    assert walk().length == 2.5 and box.plan.spots != before
    for own in ("1", ""):                           # so it follows the script
        fill(box, "Length", own)
        assert walk().length == 0 and box.plan.spots == before
    for wrong in ("a", "0", "-3", "900", "nan", "inf"):
        assert fill(box, "Length", wrong).property("bad") and walk().length == 0
    assert not fill(box, "Length", "3").property("bad")
    control(box, "Rotation").changed.emit("2")
    control(box, "Flip").changed.emit("both")
    assert (walk().rotation, walk().flip_sides, walk().flip_ends) == (2, True, True)
    control(box, "Flip").changed.emit("ends")
    assert (walk().flip_sides, walk().flip_ends) == (False, True)
    box.plan.grab()
    app.save()
    assert Config.load(tmp_path / "p.yaml").gather.fields[0].walk == walk()
    dict(box.actions())["Reset to default"]()
    assert walk() == PatternCard(name="cornerxsnake") and box.plan.spots == before
    box.pick.changed.emit("")
    assert walk() == PatternCard() and not box.ai.isHidden()


def test_a_patterns_place_is_the_sprinklers_too(app):
    page, box = pattern_box(app)
    app.cfg.gather.sprinkler = "golden"
    box.pick.changed.emit("snake")
    walk = lambda: app.cfg.gather.fields[0].walk  # noqa: E731
    middle, off = list(box.plan.sprinklers), control(box, "Distance")
    assert len(middle) == 3 and not off.isEnabled()         # nothing to stay off there
    control(box, "Position").changed.emit("top-right")
    fill(box, "Distance", "10")
    assert (walk().position, walk().distance) == ("top-right", 10) and off.isEnabled()
    assert box.plan.sprinklers[0][0] > middle[0][0] and box.plan.sprinklers[0][1] > middle[0][1]
    control(box, "Position").changed.emit("center")
    assert walk().position == "" and not off.isEnabled()
    app.cfg.gather.sprinkler = "none"
    box.render_all()
    assert not box.plan.sprinklers and not box.plan.problem


def test_only_what_a_pattern_uses_can_be_set(app):
    page, box = pattern_box(app)
    for name in scripts.files():
        box._pick(name)
        assert not box.plan.problem and not control(box, "Rounds")
        for key in ("Length", "Width"):
            before = list(box.plan.spots)
            if control(box, key):
                fill(box, key, "4")
                assert box.plan.spots != before, (name, key)
            else:
                assert name == "stationary"


def test_a_fields_settings_can_be_pasted_in_another(app, monkeypatch):
    monkeypatch.setattr(patterns_page.PatternBox, "copied", None)
    page, box = pattern_box(app)
    assert "Paste" not in dict(box.actions())
    pine, rose = app.cfg.gather.fields[0], FieldSlot(name="rose", turn_camera=2)
    app.cfg.gather.fields.append(rose)
    page.render_all()
    page.pattern.pick.changed.emit("snake")
    pine.gather_minutes, pine.return_method, pine.walk.length = 7, "reset", 2
    dict(page.pattern.actions())["Copy"]()
    pine.walk.length = 3
    page.select(1)
    dict(page.pattern.actions())["Paste"]()
    assert rose == FieldSlot(name="rose", turn_camera=2, gather_minutes=7, return_method="reset",
                             walk=PatternCard(name="snake", length=2))
    assert page.pattern.pick.value() == "snake" and control(page.pattern, "Length").text() == "2"
    page.pattern._set("width", 5.0)
    assert not pine.walk.width and app.dirty        # its own now


def test_the_pattern_box_fits_a_small_screen(app):
    page, box = pattern_box(app)
    box.pick.changed.emit("cornerxsnake")
    QTest.qWait(20)
    assert box.minimumSizeHint().width() < 430


def test_a_field_without_a_time_limit(app):
    page, box = pattern_box(app)
    mins, bag = (next(e for e in page.detail.findChildren(W.Entry) if e.accessibleName() == name)
                 for name in ("Leave after", "Or with a bag of"))

    def fill_in(entry, text):
        entry.setText(text)
        entry.textEdited.emit(text)
    slot = app.cfg.gather.fields[0]
    fill_in(mins, "")
    assert slot.gather_minutes == 0 and mins.placeholderText() == "No limit" and not app.cfg.validate()
    said = pages_module._field_summary(slot, app.cfg)
    assert "0 min" not in said and "full" in said
    fill_in(mins, "12")
    fill_in(bag, "80")
    assert (slot.gather_minutes, slot.max_backpack) == (12, 80)
    for wrong in ("", "5", "80.5", "x"):
        fill_in(bag, wrong)
        assert bag.property("bad") and slot.max_backpack == 80


def test_adding_a_pattern_and_what_is_wrong_with_it(app, monkeypatch, tmp_path):
    own = tmp_path / "patterns"
    monkeypatch.setattr(config, "PATTERN_DIR", own)
    page, box = pattern_box(app)
    box.pick.changed.emit("cornerxsnake")
    told, new = [], tmp_path / "My Lanes.lua"
    monkeypatch.setattr(patterns_page.QFileDialog, "getOpenFileName", lambda *a: (str(new), ""))
    monkeypatch.setattr(patterns_page.W, "tell", lambda _w, title, text: told.append((title, text)))
    new.write_text("Walk(Forward, 10)\nWalk(Forwards, 10)\n")
    box.add()
    walk = app.cfg.gather.fields[0].walk
    assert "line 2" in told[0][1].lower() and walk.name == "cornerxsnake" and not list(own.glob("*"))
    new.write_text("Walk(Forward, 10)\nWalk(Backward, 10)\n")
    box.add()
    walk = app.cfg.gather.fields[0].walk
    assert walk.name == "my lanes" and len(told) == 1 and box.plan.spots
    next(own.glob("*")).write_text("Walk(")         # spoiled later on
    box.render_all()
    assert box.plan.problem and not box.plan.spots
    assert box.plan.problem in [w.text() for w in box.inside.findChildren(QtWidgets.QLabel)]
    box.plan.grab()


def test_planters_page_edits_goals_and_schedule(app):
    app.show("planters")
    page = app.pages["planters"]
    page.state = State(None)
    cfg = app.cfg.planters
    assert not page.owned() and page.rest.isHidden()       # which ones first
    for planter in ("candy", "tacky", "pesticide"):
        page._have(planter, True)
    assert not page.rest.isHidden() and page.line.bars
    page._preset("blue")
    assert cfg.goals[0].nectar == "comforting" and app.dirty
    page._move(0, 2)                                    # a lower priority
    assert [g.nectar for g in cfg.goals][:3] == ["motivating", "satisfying", "comforting"]
    page._move(0, -1)                                   # nowhere to go
    assert cfg.goals[0].nectar == "motivating"
    for tab, _ in planters_page.TABS:
        for how in ("auto", "hours"):
            cfg.harvest, page.tab = how, tab
            page.rebuild()
            app.window.grab()
    page.set(rebuild=True, mode="manual")
    page._add_track(0)
    page._add_track(0)
    page._add_track(1)
    tracks = [t for c in cfg.cycles for t in c.tracks]
    assert len({t.field for t in tracks}) == len({t.planter for t in tracks}) == 3
    assert {t.planter for t in tracks} == set(page.owned())
    page._follow("clock")                               # one after the other, from now
    page.rebuild()
    app.window.grab()
    first, second = cfg.cycles[0].tracks
    assert cfg.follow_clock and first.start != second.start and not planting.clashes(cfg)
    second.start = first.start
    page.redraw()
    assert "overlap" in page.note.text()
    page._bring_home()
    page.redraw()
    assert cfg.bring_home
    app.save()
    assert Config.load(app.preset).planters == cfg


def test_a_new_version_is_only_offered_while_nothing_runs(app, monkeypatch):
    from bssmacro.updater import UpdateInfo

    asked = []
    monkeypatch.setattr(gui, "APP", True)
    monkeypatch.setattr(W, "ask", lambda *a: asked.append(a) or True)
    monkeypatch.setattr(app, "_fetch_update", lambda info: asked.append(info.latest))
    info = UpdateInfo(True, "9.0", "0.3.0", "Honeywise Macro 9.0")
    app.small = True
    app._offer_update(info)
    assert not asked
    app.small = False
    app._offer_update(info)
    assert "Version 9.0 is out. You have 0.3.0." in asked[0][2] and asked[-1] == "9.0"


def test_says_how_far_the_update_is_where_you_see_it(app):
    app._downloading(3)
    assert "3%" in app.toast.lbl.text() and app.toast.slide.goal == 1
    app._saved()                        # a setting that saves itself takes other lines away
    app._downloading(4)
    assert "4%" in app.toast.lbl.text() and app.toast.slide.goal == 1


def test_not_now_or_no_internet_leaves_it_as_it_is(app, monkeypatch):
    from bssmacro import installed
    from bssmacro.updater import UpdateInfo

    monkeypatch.setattr(gui, "APP", True)
    monkeypatch.setattr(W, "ask", lambda *a: False)
    monkeypatch.setattr(app, "_fetch_update", lambda info: pytest.fail("they said not now"))
    app._offer_update(UpdateInfo(True, "9.0", "0.3.0"))

    def offline():
        raise OSError("no internet")

    said = []
    monkeypatch.setattr(installed, "check", offline)
    monkeypatch.setattr(app, "_no_update", said.append)
    app.check_updates(quiet=True)
    for _ in range(100):
        QtWidgets.QApplication.processEvents()
        if said:
            break
        time.sleep(0.02)
    assert said == [""]         # it just opens, without a word about it


def test_the_live_tracker_opens_from_home_and_shows_its_links(app, monkeypatch):
    opened = []
    monkeypatch.setattr(pages_module.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toString()))
    app.make_ready()
    app.show("home")
    home = app.pages["home"]
    home.tracker.findChild(W.Button).click()
    assert opened == ["http://localhost:8765/"]

    app.show("dashboard")
    page = app.pages["dashboard"]
    assert page.phone.isHidden() and page.on.isHidden() and not page.use.isHidden()
    page.open.click()
    assert len(opened) == 2
    page.form.rows["lan"].findChild(W.Toggle).click()
    page.use.click()            # saves it, and shows the passcode at once
    assert app.cfg.dashboard.remote and page.use.isHidden() and not page.on.isHidden()
    assert "http://192.168.1.5:8765/?key=k" in page.phone.text()
    page.phone_copy.click()
    assert QGuiApplication.clipboard().text() == "http://192.168.1.5:8765/?key=k"
    page.away_copy.click()
    assert QGuiApplication.clipboard().text() == "https://example.com/#K7QM4X2P"
    assert page.code.text() == "K7QM-4X2P" and page.where.text() == "example.com"
    shot = page.qr.grab().toImage().convertToFormat(QImage.Format.Format_Grayscale8)
    grey = np.frombuffer(shot.constBits(), np.uint8).reshape(shot.height(), -1)[:, :shot.width()]
    # A phone's camera reads the same link.
    assert cv2.QRCodeDetector().detectAndDecode(grey)[0] == "https://example.com/#K7QM4X2P"
    monkeypatch.setattr(W.Dialog, "exec", lambda self: W.QDialog.DialogCode.Accepted)
    page.new.click()
    page.refresh()
    assert page.code.text() == "ABCD-EFGH"
    app.engine.sender.problem = "no connection to the website"
    page.refresh()
    assert "no connection" in page.state.text()


# ----------------------------------------------------------------- presets
def names(app):
    return [t for _, t in app.switcher.options]


def test_presets_switch_copy_rename_and_delete(app, monkeypatch):
    folder = app.preset.parent
    app.cfg.character.walkspeed = 31.0
    app.show("presets")
    page = app.pages["presets"]
    assert app.switch.isHidden()            # nothing to switch between yet
    monkeypatch.setattr(W, "ask_name", lambda *a: "Rose run")
    page.new()
    assert app.preset == folder / "Rose run.yaml" and not app.switch.isHidden()
    assert names(app) == ["P", "Rose run"] and gui.presets.current(folder) == app.preset

    app.show("gather")
    app.pages["gather"].add_field("rose")
    app.show("hive")
    app.pages["hive"].form.rows["walkspeed"].findChild(W.Entry).setText("29")
    engine, cfg = app.engine, app.cfg
    app.switcher._pick("p.yaml")            # from the sidebar, with changes not saved yet
    assert app.preset == folder / "p.yaml" and app.current == "hive"
    assert [f.name for f in cfg.gather.fields] == ["pine tree"]
    assert cfg.character.walkspeed == 29    # the player's own speed came along
    assert app.engine is engine and engine.cfg is app.cfg is cfg
    assert len(Config.load(folder / "Rose run.yaml").gather.fields) == 2
    assert Config.load(folder / "p.yaml").character.walkspeed == 29

    app.show("presets")
    page = app.pages["presets"]
    page.copy(folder / "Rose run.yaml")
    assert names(app) == ["P", "Rose run", "Rose run 2"]
    monkeypatch.setattr(W, "ask_name", lambda *a: "Main")
    page.rename(app.preset)
    assert app.preset == folder / "Main.yaml" == gui.presets.current(folder)
    assert app.save() and not (folder / "p.yaml").exists()
    with monkeypatch.context() as m:        # another program has it open
        m.setattr(W, "ask_name", lambda *a: "Other")
        m.setattr(type(app.preset), "rename", lambda *a: (_ for _ in ()).throw(PermissionError("in use")))
        page.rename(app.preset)
    assert app.preset == folder / "Main.yaml" and names(app) == ["Main", "Rose run", "Rose run 2"]
    monkeypatch.setattr(W, "ask", lambda *a, **k: True)
    page.delete(folder / "Rose run 2.yaml")
    assert names(app) == ["Main", "Rose run"] and not app.window.grab().isNull()


def test_no_switching_while_it_runs_or_to_a_damaged_preset(app, monkeypatch):
    here, other = app.preset, app.preset.with_name("other.yaml")
    other.write_text("gather: [")
    app.show("presets")                     # and the page still opens
    said = []
    monkeypatch.setattr(W, "tell", lambda _w, title, _text: said.append(title))
    assert not app.use_preset(other) and said and app.preset == here
    Config().save(other)
    app.engine.running = True
    assert not app.use_preset(other) and app.preset == here
    assert app.switcher.value() == here.name
    app.engine.running = False
    assert app.use_preset(other)


def test_presets_export_and_import(app, monkeypatch, tmp_path):
    from bssmacro.gui import presets as page_code

    app.cfg.discord.bot_token = "hush"
    app.cfg.gather.fields.append(FieldSlot(name="rose"))
    app.show("presets")
    page = app.pages["presets"]
    out = tmp_path / "out" / "mine.yaml"
    out.parent.mkdir()
    monkeypatch.setattr(page_code.QFileDialog, "getSaveFileName", lambda *a: (str(out), ""))
    monkeypatch.setattr(page_code.QFileDialog, "getOpenFileName", lambda *a: (str(out), ""))
    page.export_file(app.preset)
    page.export_text(app.preset)
    assert "hush" not in out.read_text() and QGuiApplication.clipboard().text() == out.read_text()
    asked = []
    monkeypatch.setattr(W, "ask_name", lambda _w, _t, name, *a: asked.append(name) or name)
    page.import_file()
    page.import_text()
    assert asked == ["mine", "Imported"] and app.preset.name == "p.yaml"
    got = Config.load(app.preset.with_name("mine.yaml"))
    assert len(got.gather.fields) == 2 and got.discord.bot_token == "hush"
    said = []
    monkeypatch.setattr(W, "tell", lambda _w, title, _text: said.append(title))
    QGuiApplication.clipboard().setText("not a preset")
    page.import_text()
    assert said == ["That can't be imported"]


def test_asking_for_a_name_says_what_is_wrong_with_it(app):
    def check(name):
        if name != "good":
            raise ValueError("No.")
    box = W.NameDialog(app.window, "Name it", "bad", "OK", check)
    box.show()
    QTest.keyClick(box.entry, Qt.Key.Key_Return)
    assert box.isVisible() and box.wrong.text() == "No."
    box.entry.setText("good")
    QTest.keyClick(box.entry, Qt.Key.Key_Return)
    assert not box.isVisible() and box.result() == W.QDialog.DialogCode.Accepted


def test_new_discord_settings_reach_the_bot_without_a_restart(app):
    app.cfg.discord.bot_token = "tok"
    assert app.save() and app.engine.bots == 1
    assert app.save() and app.engine.bots == 1


# ------------------------------------------------------- more than one account
def test_hosting_makes_a_code_and_opens_the_line(app):
    app.show("team")
    page = app.pages["team"]
    page.refresh()
    assert page.state.text().startswith("Not connected.") and not page.copy.isVisible()
    mode = page.form.rows["mode"].findChild(W.Segmented)
    mode.set_value("host")
    mode.changed.emit("host")
    page.form.rows["name"].findChild(W.Entry).set_value("Main")
    app.mark_dirty()
    assert app.save() and app.engine.lines == 1
    code = app.cfg.relay.code
    assert app.cfg.relay.mode == "host" and len(relay.plain(code)) == relay.CODE
    assert app.save() and app.engine.lines == 1     # nothing about it changed
    mode.changed.emit("host")                       # hosting again keeps the code
    assert app.save() and app.cfg.relay.code == code


def test_the_main_account_sends_its_helpers_to_fields(app):
    team = app.engine.team
    card = {"roles": {"robo bear": "helper"}, "running": True, "doing": "Gathering in Rose"}
    line = type("Line", (), {"connected": True, "problem": "", "people": lambda self: [
        relay.Person("Alt", card, 0.0), relay.Person("Friend", {"roles": {}}, 0.0)]})()
    team.relay = line
    app.show("robobear")
    page = app.pages["robobear"]
    page.refresh()
    assert page.rows["Alt"].now is None             # only the main account gives orders
    app.cfg.robo_bear.enabled, app.cfg.robo_bear.order = True, "by hand"
    page.refresh()
    row = page.rows["Alt"]
    assert row.about.text() == "Helper for Robo Bear. Gathering in Rose"
    assert page.rows["Friend"].now is None and page.rows["Friend"].about.text() == "Not running"
    row.now.changed.emit("clover")
    assert team.orders["Alt"]["field"] == "clover"
    team.tell("Alt", next="rose")
    app.move_helper(0)
    page.refresh()
    assert team.orders["Alt"]["field"] == "rose" == row.now.value()
    row.findChild(W.Button).click()
    assert team.orders["Alt"]["reset"] > 0
    app.cfg.robo_bear.order = "hard first"          # then the macro picks the fields
    page.refresh()
    assert not row.now.isEnabled()


def test_a_helpers_key_can_be_taken_away(app):
    app.show("hotkeys")
    key = app.pages["hotkeys"].form.rows["helper_1"].findChild(W.KeyPicker)
    for press, value in ((Qt.Key.Key_F6, "f6"), (Qt.Key.Key_Escape, "")):
        key._listen()
        QTest.keyClick(key, press)
        assert key.value() == value and app.save() and app.cfg.hotkeys.helper_1 == value


# ------------------------------------------------- when something isn't right
def test_a_damaged_file_with_settings_is_put_aside(tmp_path, monkeypatch):
    told = []
    monkeypatch.setattr(W, "tell", lambda *a: told.append(a))
    (tmp_path / "p.yaml").write_text("gather: [this: is, not")
    app = gui.App(tmp_path / "p.yaml")
    try:
        assert app.damaged and (tmp_path / "p.yaml.damaged").exists()
        assert app.current == "setup"
    finally:
        app.close()


def test_start_says_what_keeps_it_from_reading_the_game(app, monkeypatch):
    from bssmacro import checkup

    wrong = [checkup.Check("Display scale", False, "Windows shows everything at 125%.", "Set it to 100%.")]
    shown, answer = [], [QtWidgets.QDialog.DialogCode.Rejected]
    monkeypatch.setattr(checkup, "before_start", lambda cfg: wrong)
    monkeypatch.setattr(gui.helping.Checks, "exec", lambda box: shown.append(box) or answer[0])
    monkeypatch.setattr(gui.sys, "platform", "win32")
    monkeypatch.setattr(app, "come_forward", lambda: None)
    app.start()
    assert len(shown) == 1 and (app.engine is None or not app.engine.running)
    answer[0] = QtWidgets.QDialog.DialogCode.Accepted
    app.start()
    assert app.engine.running
    app.stop()
    app.start()                         # they know by now
    assert len(shown) == 2 and app.engine.running


def test_what_was_looked_at_is_drawn_with_its_marks(app):
    from bssmacro import checkup

    box = gui.helping.Checks(app.window, "1 thing to fix", "", [
        checkup.Check("Window size", True, "It's 1920 by 1009."),
        checkup.Check("Display scale", False, "It's 125%.", "Set it to 100%.", checkup.DISPLAY_SETTINGS)])
    marks = [m.grab().toImage() for m in box.findChildren(gui.helping.Mark)]
    assert len(marks) == 2 and marks[0] != marks[1]
    names = [b.accessibleName() or b.text for b in box.findChildren(W.Button)]
    assert len(names) == 2                      # OK, and one to the setting that's wrong
    box.deleteLater()


def test_start_without_the_game_open_says_so(app, monkeypatch):
    from bssmacro import checkup

    told = []
    monkeypatch.setattr(checkup, "before_start", lambda cfg: [
        checkup.Check("Bee Swarm Simulator", False, "It isn't open.", "Open Roblox.")])
    monkeypatch.setattr(W, "tell", lambda *a: told.append(a[1]))
    monkeypatch.setattr(gui.sys, "platform", "win32")
    monkeypatch.setattr(app, "come_forward", lambda: None)
    app.start()
    assert told == ["Bee Swarm Simulator isn't open"]
    assert app.engine is None or not app.engine.running


def test_a_doubtful_walk_speed_is_asked_about_once(app, monkeypatch):
    """Typed in, not one click on our guess: for somebody who never looked it up, what would
    fit is wrong as often as right."""
    asked, answer = [], [""]
    monkeypatch.setattr(W, "ask_name", lambda *a, **k: asked.append(k["text"]) or answer[0])
    app.start()
    app.show("hive")
    app._stopped(app.engine)
    assert not asked                        # nothing was wrong
    app.engine.game.walkspeed_doubt = "33.35 would fit if a gifted Hasty Bee came or went."
    app._stopped(app.engine)
    app._stopped(app.engine)
    assert len(asked) == 1 and "set to 28," in asked[0] and "33.35 would fit" in asked[0]
    assert app.cfg.character.walkspeed == 28.0
    app.told.clear()
    answer[0] = "33,35"
    app._stopped(app.engine)
    assert app.cfg.character.walkspeed == 33.35 and app.current == "hive"
    assert app.commit() and Config.load(app.preset).character.walkspeed == 33.35


def test_the_walk_speed_box_takes_only_a_walk_speed(app, monkeypatch):
    def typed(box):
        for text, fine in (("fast", False), ("3", False), ("nan", False), ("31,5", True)):
            box.entry.setText(text)
            box.accept()
            assert (box.result() == QtWidgets.QDialog.DialogCode.Accepted) is fine
            assert box.wrong.isHidden() or "like 28" in box.wrong.text()
        return box.result()

    monkeypatch.setattr(W.NameDialog, "exec", typed)
    app.start()
    app.engine.game.walkspeed_doubt = ""
    app._stopped(app.engine)
    assert app.cfg.character.walkspeed == 31.5


def test_what_went_wrong_is_shown_while_it_plays_and_after(app, monkeypatch):
    """Without Discord it only stood in the log, so a new player saw a macro that walks into
    walls and nothing about why."""
    shown = []
    monkeypatch.setattr(gui.helping.Checks, "exec", lambda box: shown.append(
        [w.text() for w in box.findChildren(QtWidgets.QLabel)]))
    app.start()
    game = app.engine.game
    game.stats.current_task = "Resetting to hive"
    app._tick()
    assert app.minibar.task.text() == "Resetting to hive"
    for title in ("Can't read the game", "Can't reach the cannon", "Keeps missing the field",
                  "Keeps missing your hive", "Found no free hive"):
        game.troubles = {title: (time.time(), "Do this.")}
        app._tick()
        assert app.minibar.task.text() == title     # in full: it fits
    at = game.troubles[title][0]
    assert gui._trouble(game.troubles, at + 59) == title
    assert {gui._trouble(game.troubles, at + s) for s in range(60, 80)} == {title, ""}
    app._stopped(app.engine)
    app._stopped(app.engine)
    assert len(shown) == 1 and {"Found no free hive", "Do this."} <= set(shown[0])


def new_player(tmp_path):
    new = gui.App(tmp_path / "new.yaml")
    new.window.show()
    return new, new.pages["setup"]


def test_the_start_key_on_the_last_question_keeps_the_answers(app, tmp_path):
    """The last step says to press F1 in the game. That started with a walk speed of 28, 35
    bees and Pine Tree whatever was answered, and the questions never came back."""
    new, page = new_player(tmp_path)
    try:
        page._pick_hive("red")
        page.bees.setText("22")
        new.start()                         # too early: say so, and change nothing
        assert not new.engine.running and page.wrong.text() and not new.preset.exists()
        page._next()
        page.speed.setText("31,5")
        page.glides.set_value("walk")
        page._next()
        page._next()
        new.start()
        assert new.engine.running and new.current == "home"
        cfg = Config.load(new.preset)
        assert (cfg.character.walkspeed, cfg.character.hive_bees, cfg.ai.hive_color) == (31.5, 22, "red")
        assert cfg.character.move_method == "walk" and [f.name for f in cfg.gather.fields] == ["rose"]
    finally:
        new.close()


def test_skipping_the_rest_keeps_what_was_answered(app, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(W, "ask", lambda *a: asked.append(a[1]) or len(asked) > 1)
    new, page = new_player(tmp_path)
    try:
        page.bees.setText("9")
        page._skip()                        # the walk speed matters too much to go by unnoticed
        assert asked == ["Skip your walk speed?"] and page.at == 1 and new.current == "setup"
        page.speed.setText("31.5")
        page._skip()
        cfg = Config.load(new.preset)
        assert cfg.character.walkspeed == 31.5 and cfg.character.hive_bees == 9
        # Pine Tree opens at 15 bees, so Start would have refused.
        assert [f.name for f in cfg.gather.fields] == ["bamboo"] and not cfg.validate()
    finally:
        new.close()


def test_the_last_question_says_when_windows_is_zoomed_in(app, monkeypatch):
    def said():
        app.show("setup")
        app.pages["setup"].go(3)
        return [w.text() for w in app.pages["setup"].widget.findChildren(QtWidgets.QLabel)]

    assert not [t for t in said() if "shows everything" in t]
    monkeypatch.setattr(pages_module, "display_scale", lambda w: 150)
    assert "Windows shows everything at 150%" in said()


def test_the_setup_check_goes_by_the_answers_so_far(app, tmp_path, monkeypatch):
    checked = []
    monkeypatch.setattr(gui.helping, "check_setup", lambda app, cfg: checked.append(cfg))
    new, page = new_player(tmp_path)
    try:
        page._next()
        page.speed.setText("31")
        page._next()
        page._next()
        page._check()
        assert checked[0].character.walkspeed == 31 and new.cfg.character.walkspeed == 28
        assert not new.preset.exists()
    finally:
        new.close()


def test_settings_that_cant_be_right_dont_cost_the_others(tmp_path, monkeypatch, app):
    told = []
    monkeypatch.setattr(W, "tell", lambda *a: told.append(a[2]))
    path = tmp_path / "q.yaml"
    path.write_text("character: {walkspeed: , hive_bees: 41}\ngather: {fields: [{name: rose}, 5]}")
    new = gui.App(path)
    try:
        assert soon(lambda: told) and "Walk speed" in told[0] and "Fields" in told[0]
        assert new.current == "home" and new.cfg.character.hive_bees == 41
        assert (tmp_path / "q.yaml.damaged").exists()
    finally:
        new.close()
    wrong = []
    Config.load(path, wrong)
    assert not wrong                        # said once


def test_the_window_fits_a_small_screen(app, monkeypatch):
    room = app.window.screen().availableGeometry()
    assert app.window.height() <= room.height() and app.window.width() <= room.width()


def test_a_report_is_saved_from_the_settings_page(app, monkeypatch, tmp_path):
    from bssmacro import report

    box = gui.helping.ReportDialog(app.window)
    assert "Nothing is sent" in " ".join(w.text() for w in box.findChildren(QtWidgets.QLabel))
    box.deleteLater()

    saved, seen = [], []
    monkeypatch.setattr(gui.helping.ReportDialog, "exec",
                        lambda box: box.words.setPlainText("It stood still") or
                        QtWidgets.QDialog.DialogCode.Accepted)
    monkeypatch.setattr(report, "save", lambda folder, cfg, words, checks:
                        saved.append(words) or tmp_path / "r.zip")
    monkeypatch.setattr(gui.helping, "show_file", seen.append)
    monkeypatch.setattr(W, "ask", lambda *a: False)
    gui.helping.save_report(app)
    assert saved == ["It stood still"] and seen == [tmp_path / "r.zip"]
