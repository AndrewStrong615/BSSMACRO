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
    app.cfg.gather.fields.append(FieldSlot(name="sunflower", pattern="ai"))
    for _section, items in gui.NAV:
        for key, *_ in items:
            app.show(key)
            root.update_idletasks()
    gather = app.pages["gather"]
    gather.select(1)
    gather.add_field()
    assert len(app.cfg.gather.fields) == 3
    app.save()
    loaded = Config.load(preset)
    assert [f.name for f in loaded.gather.fields] == [f.name for f in app.cfg.gather.fields]
    app.compact(True)
    app._refresh_minibar()
    app.compact(False)
