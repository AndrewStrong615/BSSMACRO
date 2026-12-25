"""The settings and control window, built with tkinter (ships with Python).

Layout: a sidebar of pages on the left (Home, Gather, ... grouped into
sections) and the page on the right. While the macro runs, the window
shrinks to a small bar at the left edge of the screen. Most settings pages
are generated from the dataclasses in ``config.py`` (see ``forms.py``), so
every new setting appears automatically.
"""

from __future__ import annotations

import logging
import queue
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

from .. import __version__
from ..config import Config
from ..engine import Engine
from ..hotkeys import start_hotkeys
from . import theme as T
from . import widgets as W
from .pages import GatherPage, HomePage, LogPage, Page, QuestsPage, SettingsPage, _hm
from .planters import PlantersPage

# (section, [(page key, sidebar label, config attr or None, subtitle)])
NAV = [
    ("Run", [
        ("home", "Home", None, ""),
        ("gather", "Gather", None, ""),
        ("ai", "AI gather", "ai", "How every field is gathered: no fixed patterns."),
        ("training", "Training", "training", "Teach the AI from its own runs."),
        ("convert", "Convert", "convert", "When to go home and make honey."),
        ("hotbar", "Hotbar", "hotbar", "Items to use on a timer."),
    ]),
    ("Collect", [
        ("collect", "Stops & bugs", "collect", "Things to collect, use and play between trips."),
        ("planters", "Planters", None, ""),
        ("quests", "Quests", "quests", "Bears and bees whose quests to do."),
    ]),
    ("Online", [
        ("vichop", "Vic hop", "vichop", "Join server after server, and fight the Vicious Bee where it's night."),
        ("reconnect", "Reconnect", "reconnect", "Rejoin after a disconnect."),
        ("discord", "Discord", "discord", "Reports and remote control."),
        ("dashboard", "Live view", "dashboard", "A web page with the macro's screen."),
    ]),
    ("Setup", [
        ("character", "Character", "character", ""),
        ("hotkeys", "Hotkeys", "hotkeys", "Changes apply after a restart."),
        ("capture", "Window & capture", "capture", "How the macro finds and reads Roblox."),
        ("log", "Log", None, ""),
    ]),
]

LOG_LINES = 2000


class QueueHandler(logging.Handler):
    def __init__(self, q: queue.Queue):
        super().__init__()
        self.q = q

    def emit(self, record):
        self.q.put(self.format(record))


class App:
    def __init__(self, root: tk.Tk, preset: Path):
        self.root = root
        self.preset = preset
        self.cfg = Config.load(preset)
        self.engine: Engine | None = None
        self.log_q: queue.Queue = queue.Queue()
        self.log_lines: list[str] = []
        self.status_text = "Not running"
        self.dirty = False
        handler = QueueHandler(self.log_q)
        handler.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
        logging.getLogger().addHandler(handler)

        T.init(root)
        root.title(f"BSSMacro {__version__}")
        root.geometry("1120x740")
        root.minsize(940, 600)
        self._full_geometry: str | None = None
        self.ontop = tk.BooleanVar(value=self.cfg.capture.always_on_top)

        self.shell = tk.Frame(root, bg=T.BG)
        self.shell.pack(fill="both", expand=True)
        self._build_sidebar()
        self.main = tk.Frame(self.shell, bg=T.BG)
        self.main.pack(side="left", fill="both", expand=True)
        self.pages: dict[str, Page] = {}
        self.current: str | None = None
        self._build_minibar()
        self.apply_topmost()
        self.show("home")
        self._tick()
        # Made up front so the Discord bot (if set up) can !start the macro.
        self.engine = Engine(self.cfg)
        self.engine.on_status = self._on_engine_status
        hk = self.cfg.hotkeys
        start_hotkeys(hk.start, hk.pause, hk.stop,
                      lambda: root.after(0, self.start),
                      lambda: root.after(0, self.pause),
                      lambda: root.after(0, self.stop))

    # ------------------------------------------------------------ layout
    def _build_sidebar(self) -> None:
        side = tk.Frame(self.shell, bg=T.NAV, width=220, padx=12, pady=16)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(self.shell, bg=T.BORDER, width=1).pack(side="left", fill="y")
        brand = tk.Frame(side, bg=T.NAV, padx=6)
        brand.pack(fill="x", pady=(0, 8))
        logo = tk.Canvas(brand, width=28, height=28, bg=T.NAV, highlightthickness=0)
        logo.create_polygon(14, 1, 26, 8, 26, 21, 14, 28, 2, 21, 2, 8, fill=T.HONEY)
        logo.create_polygon(14, 9, 19, 12, 19, 18, 14, 21, 9, 18, 9, 12, fill=T.NAV)
        logo.pack(side="left", padx=(0, 10))
        names = tk.Frame(brand, bg=T.NAV)
        names.pack(side="left")
        W.label(names, "BSSMacro", font=T.F.brand).pack(fill="x")
        self.version_lbl = W.label(names, f"v{__version__}", font=T.F.small, fg=T.MUTED)
        self.version_lbl.pack(fill="x")

        self.nav_items: dict[str, tk.Label] = {}
        for section, items in NAV:
            W.caps(side, section, padx=10).pack(fill="x", pady=(8, 2))
            for key, text, _attr, _sub in items:
                item = tk.Label(side, text=text, font=T.F.body, bg=T.NAV, fg=T.NAV_TEXT,
                                anchor="w", padx=10, pady=3, cursor="hand2", takefocus=1)
                item.pack(fill="x")
                item.bind("<Button-1>", lambda e, k=key: self.show(k))
                item.bind("<Return>", lambda e, k=key: self.show(k))
                item.bind("<Enter>", lambda e, k=key: self._hover(k, True))
                item.bind("<Leave>", lambda e, k=key: self._hover(k, False))
                self.nav_items[key] = item

        foot = tk.Frame(side, bg=T.CARD2, padx=10, pady=8)
        foot.pack(side="bottom", fill="x")
        top = tk.Frame(foot, bg=T.CARD2)
        top.pack(fill="x")
        W.label(top, self.preset.name, font=T.F.small).pack(side="left")
        self.saved_lbl = W.label(top, " · saved", font=T.F.small, fg=T.MUTED)
        self.saved_lbl.pack(side="left")
        row = tk.Frame(foot, bg=T.CARD2)
        row.pack(fill="x", pady=(6, 0))
        W.Button(row, "Save", self.save, padx=10, pady=2, font=T.F.small).pack(side="left")
        W.Button(row, "Updates", self.check_updates, kind="ghost", padx=6, pady=2,
                 font=T.F.small, bg=T.CARD2).pack(side="left", padx=(2, 0))
        row = tk.Frame(foot, bg=T.CARD2)
        row.pack(fill="x", pady=(6, 0))
        W.Toggle(row, self.ontop, command=self.apply_topmost).pack(side="left")
        W.label(row, "Keep window on top", font=T.F.small).pack(side="left", padx=(6, 0))

    def _hover(self, key: str, on: bool) -> None:
        if key != self.current:
            self.nav_items[key].configure(bg=T.HOVER_BG if on else T.NAV)

    def _build_minibar(self) -> None:
        bar = tk.Frame(self.root, bg=T.CARD, highlightthickness=1,
                       highlightbackground=T.BORDER, padx=12)
        self.minibar = bar
        logo = tk.Canvas(bar, width=20, height=20, bg=T.CARD, highlightthickness=0)
        logo.create_polygon(10, 0, 19, 5, 19, 15, 10, 20, 1, 15, 1, 5, fill=T.HONEY)
        logo.pack(side="left", padx=(0, 10))
        self.mini_dot = W.Dot(bar, T.GOOD)
        self.mini_dot.pack(side="left", padx=(0, 5))
        self.mini_time = W.label(bar, "", font=T.F.bold, fg=T.GOOD)
        self.mini_time.pack(side="left", padx=(0, 10))
        self.mini_task = W.label(bar, "", font=T.F.bold, width=22)
        self.mini_task.pack(side="left")
        W.Button(bar, "⤢", lambda: self.compact(False), kind="ghost", padx=8, pady=2,
                 font=T.F.bold).pack(side="right")
        W.Button(bar, "■", self.stop, kind="danger", padx=10, pady=4).pack(side="right", padx=4)
        self.mini_pause = W.Button(bar, "❚❚", self.pause, padx=9, pady=4)
        self.mini_pause.pack(side="right")
        self.mini_pct = W.label(bar, "", font=T.F.bold, width=5)
        self.mini_pct.pack(side="right", padx=(6, 10))
        self.mini_bag = W.Bar(bar, height=8)
        self.mini_bag.pack(side="right", fill="x", expand=True)

    def page(self, key: str) -> Page:
        if key not in self.pages:
            if key == "home":
                page = HomePage(self, self.main)
            elif key == "gather":
                page = GatherPage(self, self.main)
            elif key == "planters":
                page = PlantersPage(self, self.main)
            elif key == "log":
                page = LogPage(self, self.main)
            else:
                text, attr, sub = next((t, a, s) for _, items in NAV
                                       for k, t, a, s in items if k == key)
                kind = QuestsPage if key == "quests" else SettingsPage
                page = kind(self, self.main, text, attr, sub)
            self.pages[key] = page
        return self.pages[key]

    def show(self, key: str) -> None:
        page = self.page(key)
        if self.current and self.current != key:
            self.pages[self.current].frame.pack_forget()
            self.nav_items[self.current].configure(bg=T.NAV, fg=T.NAV_TEXT, font=T.F.body)
        self.current = key
        self.nav_items[key].configure(bg=T.ACTIVE_BG, fg=T.ACCENT, font=T.F.bold)
        page.frame.pack(fill="both", expand=True)
        page.refresh()

    # ----------------------------------------------------------- updates
    def _tick(self) -> None:
        while not self.log_q.empty():
            self.log_lines.append(self.log_q.get_nowait())
        if len(self.log_lines) > LOG_LINES:
            del self.log_lines[:len(self.log_lines) - LOG_LINES]
        if self.current:
            try:
                self.pages[self.current].refresh()
            except tk.TclError:
                pass
        if self._full_geometry is not None:
            self._refresh_minibar()
        self.root.after(1000, self._tick)

    def _refresh_minibar(self) -> None:
        eng = self.engine
        game = getattr(eng, "game", None) if eng else None
        stats = game.stats if game is not None else None
        paused = bool(eng and eng.running and eng.control.paused)
        color = T.WARN if paused else T.GOOD
        self.mini_dot.set(color)
        self.mini_time.configure(text=_hm(stats.runtime()) if stats else "", fg=color)
        task = (stats.current_task if stats else "") or "Starting"
        self.mini_task.configure(text=("Paused · " if paused else "") + task.capitalize()[:40])
        pct = getattr(stats, "backpack", None) if stats else None
        self.mini_bag.set((pct or 0) / 100)
        self.mini_pct.configure(text=f"{pct}%" if pct is not None else "–")
        self.mini_pause.configure(text="▶" if paused else "❚❚")

    def mark_dirty(self) -> None:
        self.dirty = True
        self.saved_lbl.configure(text=" · unsaved", fg=T.ACCENT)

    # ------------------------------------------------------------ actions
    def commit(self) -> bool:
        try:
            for page in self.pages.values():
                page.commit()
        except ValueError as exc:
            messagebox.showerror("Invalid value", str(exc))
            return False
        return True

    def save(self) -> None:
        if self.commit():
            self.cfg.save(self.preset)
            self.dirty = False
            self.saved_lbl.configure(text=" · saved", fg=T.MUTED)
            self.status_text = f"Saved {self.preset.name}"

    def start(self) -> None:
        if not self.commit():
            return
        self.cfg.save(self.preset)
        self.dirty = False
        self.saved_lbl.configure(text=" · saved", fg=T.MUTED)
        if self.engine is None or not self.engine.running:
            self.engine = Engine(self.cfg)
        self.engine.on_status = self._on_engine_status
        try:
            self.engine.start()
            self.status_text = "Running"
            self.compact(True)
        except ValueError as exc:
            messagebox.showerror("Cannot start", str(exc))

    def _on_engine_status(self, text: str) -> None:
        def apply():
            self.status_text = text
            if text == "Stopped":
                self.compact(False)
        self.root.after(0, apply)

    def apply_topmost(self) -> None:
        """Keep the window above Roblox. It still doesn't take keyboard focus
        from the game, so the macro keeps working."""
        on = bool(self.ontop.get())
        self.cfg.capture.always_on_top = on
        self.root.attributes("-topmost", on)

    def compact(self, on: bool) -> None:
        """While running, shrink to a small bar at the left edge so it stays
        visible without covering the parts of the screen the macro reads
        (the pollen meter at the top center and the hive at the bottom)."""
        if on and self._full_geometry is None:
            self._full_geometry = self.root.geometry()
            self.shell.pack_forget()
            self.minibar.pack(fill="both", expand=True)
            self.root.minsize(1, 1)
            y = int(self.root.winfo_screenheight() * 0.42)
            self.root.geometry(f"640x52+8+{y}")
            self._refresh_minibar()
        elif not on and self._full_geometry is not None:
            self.minibar.pack_forget()
            self.root.minsize(940, 600)
            self.root.geometry(self._full_geometry)
            self._full_geometry = None
            self.shell.pack(fill="both", expand=True)

    def check_updates(self) -> None:
        import threading

        from .. import updater

        self.status_text = "Checking for updates..."
        self.version_lbl.configure(text="Checking for updates...")

        def done(text: str):
            self.status_text = text
            self.version_lbl.configure(text=text)

        def work():
            try:
                info = updater.check()
                if not info.available:
                    self.root.after(0, done, f"v{__version__} · up to date")
                    return
                self.root.after(0, self._offer_update, info)
            except Exception as exc:
                self.root.after(0, done, "Update check failed")
                logging.getLogger(__name__).warning("Update check failed: %s", exc)

        threading.Thread(target=work, daemon=True).start()

    def _offer_update(self, info) -> None:
        if not messagebox.askyesno("Update available",
                                   f"A new version is ready:\n\n{info.message}\n\n"
                                   "Install it and restart? Your settings are kept."):
            self.status_text = "Update skipped"
            self.version_lbl.configure(text=f"v{__version__} · update skipped")
            return
        self.stop()
        self.save()
        from .. import updater

        try:
            updater.update()
        except Exception as exc:
            messagebox.showerror("Update failed", str(exc))
            return
        restart_app()

    def pause(self) -> None:
        if self.engine:
            self.engine.pause()

    def stop(self) -> None:
        if self.engine:
            self.engine.stop()
            self.status_text = "Stopped"
        self.compact(False)


def restart_app() -> None:
    """Start a fresh copy of the app (with new dependencies) and exit."""
    import os
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[2]
    # "launch" installs any new requirements, then opens the window.
    subprocess.Popen([sys.executable, "-m", "bssmacro", "launch"], cwd=root)
    os._exit(0)


def run_gui(preset: Path) -> None:
    root = tk.Tk()
    App(root, preset)
    root.mainloop()
