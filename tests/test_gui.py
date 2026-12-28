"""The settings window: builds every page, edits and saves a preset, and shrinks.

Drawn without a screen, so it runs anywhere PySide6 does."""

from __future__ import annotations

import dataclasses
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("QT_QPA_PLATFORM_PLUGIN_PATH", None)     # OpenCV's on Linux isn't ours
QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

import bssmacro.gui.app as gui  # noqa: E402
import bssmacro.gui.planters as planters_page  # noqa: E402
from bssmacro.config import AIGatherSettings, Config, FieldSlot, HotbarSlot  # noqa: E402
from bssmacro.gui import forms  # noqa: E402
from bssmacro.gui import widgets as W  # noqa: E402
from bssmacro.state import State  # noqa: E402
from bssmacro.stats import Stats  # noqa: E402

LEFT = Qt.MouseButton.LeftButton


class FakeSender:
    """The page from anywhere, without the internet."""

    site, sent, problem = "https://example.com", 1.0, ""
    keys = type("Keys", (), {"link": lambda self, site: site + "/#room"})()


class FakeEngine:
    """Never plays, so no test can press a key."""

    def __init__(self, cfg):
        self.cfg, self.running, self.game, self.on_status = cfg, False, None, None
        self.control = type("Control", (), {"paused": False})()
        self.sender = None

    def attach_pages(self):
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


@pytest.fixture
def app(tmp_path, monkeypatch):
    qt = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(gui, "start_hotkeys", lambda *a, **k: None)
    monkeypatch.setattr(gui, "Engine", FakeEngine)
    app = gui.App(tmp_path / "p.yaml")
    app.window.show()
    yield app
    app.close()
    qt.processEvents()


def pages():
    return [key for _, items in gui.NAV for key, *_ in items]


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
    gather.hive.set_value("red")
    gather._use_hive()
    assert app.cfg.planters.goals[0].nectar == "invigorating"
    app.show("convert")
    assert app.save() and not app.dirty
    loaded = Config.load(app.preset)
    assert loaded.ai.hive_color == "red" and loaded.convert.max_backpack == 80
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
    app.show("character")
    box = app.pages["character"].form.rows["walkspeed"].findChild(W.Entry)
    box.setText("fast")
    assert not app.save() and "walk speed" in said[0] and box.property("bad")
    box.setText("33.35")
    assert app.save() and app.cfg.character.walkspeed == 33.35
    assert not box.property("bad")


def test_switches_tiles_keys_and_lists(app):
    app.show("collect")
    rows = app.pages["collect"].form.rows
    QTest.mouseClick(rows["dispensers.glue dispenser"], LEFT)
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


def test_search_finds_a_setting_and_goes_there(app):
    app.found.find("walk speed")
    assert app.found.hits[0][3:] == ("character", "walkspeed")
    app.found.go()
    assert app.current == "character"
    app.found.find("studs per pixel")           # folded away under Advanced
    app.found.go()
    form = app.pages["ai"].form
    assert app.current == "ai" and form.folds["studs_per_pixel"].inside.isVisible()
    app.found.find("no such thing")
    assert not app.found.hits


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


def test_the_page_from_anywhere_gives_its_link(app):
    app.show("dashboard")
    page = app.pages["dashboard"]
    assert page.open.isHidden() and "isn't online yet" in page.text.text()
    app.cfg.dashboard.site = "https://example.com"
    del app.pages["dashboard"]          # opened afresh, with the address above
    app.show("home")
    app.show("dashboard")
    page = app.pages["dashboard"]
    assert "Switch on" in page.text.text()
    page.form.rows["remote"].findChild(W.Toggle).click()
    assert app.save()
    page.refresh()
    assert not page.copy.isHidden() and "Whoever has the link" in page.text.text()
    page._copy()
    assert QGuiApplication.clipboard().text() == "https://example.com/#room"
