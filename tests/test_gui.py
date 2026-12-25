"""Smoke test: the settings window builds every page and saves a preset.

Skipped where tkinter or a display isn't available (CI without Xvfb)."""

from __future__ import annotations

import pytest

tk = pytest.importorskip("tkinter")


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


def test_every_page_builds_and_saves(root, tmp_path, monkeypatch):
    import bssmacro.gui.app as gui
    from bssmacro.config import Config, FieldSlot

    monkeypatch.setattr(gui, "start_hotkeys", lambda *a, **k: None)
    preset = tmp_path / "p.yaml"
    app = gui.App(root, preset)
    app.cfg.gather.fields.append(FieldSlot(name="sunflower"))
    for _section, items in gui.NAV:
        for key, *_ in items:
            app.show(key)
            root.update_idletasks()
    gather = app.pages["gather"]
    gather.select(1)
    gather.add_field()
    assert len(app.cfg.gather.fields) == 3
    gather.hive.set("red")
    gather._use_hive()
    assert app.cfg.planters.goals[0].nectar == "invigorating"
    app.show("convert")
    app.save()
    loaded = Config.load(preset)
    assert loaded.ai.hive_color == "red" and loaded.convert.max_backpack == 80
    assert [f.name for f in loaded.gather.fields] == [f.name for f in app.cfg.gather.fields]
    app.compact(True)
    app._refresh_minibar()
    app.compact(False)


def test_planters_page_edits_goals_and_schedule(root, tmp_path, monkeypatch):
    import bssmacro.gui.app as gui
    import bssmacro.gui.planters as planters_page
    from bssmacro.config import Config
    from bssmacro.state import State

    monkeypatch.setattr(gui, "start_hotkeys", lambda *a, **k: None)
    preset = tmp_path / "p.yaml"
    app = gui.App(root, preset)
    app.show("planters")
    page = app.pages["planters"]
    page.state = State(None)
    cfg = app.cfg.planters
    assert not page.owned() and not page.rest.winfo_manager()       # which ones first
    for planter in ("candy", "tacky", "pesticide"):
        page._have(planter, True)
    assert page.rest.winfo_manager()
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
            root.update_idletasks()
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
    assert Config.load(preset).planters == cfg
