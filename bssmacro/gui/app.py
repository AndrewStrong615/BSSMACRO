"""Settings window built with tkinter (ships with Python).

The forms are generated from the dataclasses in ``config.py``, so every new
setting appears here automatically. Choices for fields, patterns, planters
and sprinklers are offered as drop-downs.
"""

from __future__ import annotations

import dataclasses
import logging
import queue
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, get_args, get_origin, get_type_hints

from .. import __version__, constants
from ..config import Config
from ..core.patterns import PATTERNS
from ..engine import Engine
from ..hotkeys import start_hotkeys

CHOICES: dict[str, list[str]] = {
    "name": sorted(constants.FIELDS),
    "pattern": ["ai"] + sorted(PATTERNS),
    "base_pattern": sorted(PATTERNS),
    "sprinkler": list(constants.SPRINKLER_COUNTS),
    "planter": sorted(constants.PLANTER_GROWTH_HOURS),
    "hive_color": ["blue", "red", "mixed"],
    "return_method": ["reset", "walk"],
    "move_method": ["cannon", "walk"],
    "mondo": ["off", "kill"],
    "claim_method": ["walk", "any"],
    "backend": ["auto", "mss", "pil"],
    "rotation": ["0", "90", "180", "270"],
}

# Settings shown in the toolbar instead of the tabs.
TOOLBAR_FIELDS = {"always_on_top"}

TABS = [("Gather", "gather"), ("AI Gather", "ai"), ("Convert", "convert"),
        ("Hotbar", "hotbar"), ("Collect", "collect"), ("Planters", "planters"),
        ("Quests", "quests"), ("Vic Hop", "vichop"), ("Reconnect", "reconnect"),
        ("Discord", "discord"), ("Live view", "dashboard"), ("Character", "character"), ("Hotkeys", "hotkeys"),
        ("Capture", "capture")]


def label(name: str) -> str:
    return name.replace("_", " ").capitalize()


class Form:
    """Two-way binding between a dataclass instance and tk widgets."""

    def __init__(self, parent: tk.Widget, obj: Any):
        self.obj = obj
        self.frame = ttk.Frame(parent, padding=6)
        self.getters: list = []
        self._build(self.frame, obj)

    def _build(self, parent, obj) -> None:
        hints = get_type_hints(type(obj))
        row = 0
        for f in dataclasses.fields(obj):
            if f.name in TOOLBAR_FIELDS:
                continue
            tp, value = hints[f.name], getattr(obj, f.name)
            origin = get_origin(tp)
            if origin is list and dataclasses.is_dataclass(get_args(tp)[0]):
                ListEditor(parent, obj, f.name, get_args(tp)[0], self).frame.grid(
                    row=row, column=0, columnspan=2, sticky="nsew", pady=4)
            elif origin is list:
                self._entry(parent, row, obj, f.name, ", ".join(map(str, value)),
                            lambda s: [v.strip() for v in s.split(",") if v.strip()])
            elif origin is dict:
                box = ttk.LabelFrame(parent, text=label(f.name), padding=4)
                box.grid(row=row, column=0, columnspan=2, sticky="ew", pady=4)
                self._dict(box, obj, f.name, value)
            elif dataclasses.is_dataclass(value):
                box = ttk.LabelFrame(parent, text=label(f.name), padding=4)
                box.grid(row=row, column=0, columnspan=2, sticky="ew", pady=4)
                self._build(box, value)
            elif tp is bool:
                var = tk.BooleanVar(value=value)
                ttk.Checkbutton(parent, text=label(f.name), variable=var).grid(
                    row=row, column=0, columnspan=2, sticky="w")
                self.getters.append(lambda o=obj, n=f.name, v=var: setattr(o, n, v.get()))
            elif origin is tuple:
                types = [type(v) for v in value]
                self._entry(parent, row, obj, f.name, ", ".join(map(str, value)),
                            lambda s, types=types: tuple(
                                int(round(float(v))) if t is int else float(v)
                                for t, v in zip(types, s.split(","))))
            else:
                conv = {int: int, float: float}.get(tp, str)
                self._entry(parent, row, obj, f.name, str(value), conv,
                            CHOICES.get(f.name))
            row += 1

    def _entry(self, parent, row, obj, name, text, conv, choices=None) -> None:
        ttk.Label(parent, text=label(name)).grid(row=row, column=0, sticky="w", padx=(0, 8))
        var = tk.StringVar(value=text)
        if choices:
            widget = ttk.Combobox(parent, textvariable=var, values=choices, width=28)
        else:
            widget = ttk.Entry(parent, textvariable=var, width=30,
                               show="*" if "token" in name else "")
        widget.grid(row=row, column=1, sticky="w")

        def get(o=obj, n=name, v=var, c=conv):
            setattr(o, n, c(v.get()))
        self.getters.append(get)

    def _dict(self, box, obj, name, value: dict) -> None:
        for i, (k, v) in enumerate(value.items()):
            if isinstance(v, bool):
                var = tk.BooleanVar(value=v)
                ttk.Checkbutton(box, text=k.title(), variable=var).grid(
                    row=i // 3, column=i % 3, sticky="w", padx=4)
                self.getters.append(lambda d=value, k=k, var=var: d.__setitem__(k, var.get()))
            else:
                ttk.Label(box, text=k.title()).grid(row=i, column=0, sticky="w")
                var = tk.StringVar(value=str(v))
                ttk.Entry(box, textvariable=var, width=8).grid(row=i, column=1, sticky="w")
                self.getters.append(
                    lambda d=value, k=k, var=var: d.__setitem__(k, int(var.get())))

    def commit(self) -> None:
        for get in self.getters:
            get()


class Collector:
    """Holds getters for a tab that is only a list editor."""

    def __init__(self):
        self.getters: list = []


class ListEditor:
    """Edits a list of dataclasses (gather fields, planters, hotbar slots)."""

    def __init__(self, parent, owner, attr: str, item_type: type, form: Form):
        self.owner, self.attr, self.item_type, self.form = owner, attr, item_type, form
        self.frame = ttk.LabelFrame(parent, text=label(attr), padding=4)
        self.inner = ttk.Frame(self.frame)
        self.inner.pack(fill="x")
        ttk.Button(self.frame, text="Add", command=self.add).pack(anchor="w", pady=2)
        self.forms: list[Form] = []
        form.getters.append(self.commit)
        self.render()

    def render(self) -> None:
        for child in self.inner.winfo_children():
            child.destroy()
        self.forms = []
        items = getattr(self.owner, self.attr)
        for i, item in enumerate(items):
            card = ttk.LabelFrame(self.inner, text=f"#{i + 1}", padding=4)
            card.grid(row=i // 2, column=i % 2, sticky="nw", padx=4, pady=4)
            sub = Form(card, item)
            sub.frame.pack()
            ttk.Button(card, text="Remove", command=lambda i=i: self.remove(i)).pack(anchor="e")
            self.forms.append(sub)

    def commit(self) -> None:
        for f in self.forms:
            f.commit()

    def add(self) -> None:
        self.commit()
        getattr(self.owner, self.attr).append(self.item_type())
        self.render()

    def remove(self, i: int) -> None:
        self.commit()
        del getattr(self.owner, self.attr)[i]
        self.render()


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
        self.forms: list[Form] = []
        self.log_q: queue.Queue = queue.Queue()
        handler = QueueHandler(self.log_q)
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
        logging.getLogger().addHandler(handler)

        root.title(f"BSSMacro {__version__}")
        root.geometry("900x680")
        bar = ttk.Frame(root, padding=6)
        bar.pack(fill="x")
        hk = self.cfg.hotkeys
        ttk.Button(bar, text=f"Start ({hk.start.upper()})", command=self.start).pack(side="left")
        ttk.Button(bar, text=f"Pause ({hk.pause.upper()})", command=self.pause).pack(side="left", padx=4)
        ttk.Button(bar, text=f"Stop ({hk.stop.upper()})", command=self.stop).pack(side="left")
        ttk.Button(bar, text="Save", command=self.save).pack(side="right")
        ttk.Button(bar, text="Check for updates",
                   command=self.check_updates).pack(side="right", padx=4)
        self.ontop = tk.BooleanVar(value=self.cfg.capture.always_on_top)
        ttk.Checkbutton(bar, text="Always on top", variable=self.ontop,
                        command=self.apply_topmost).pack(side="right", padx=4)
        self.status = tk.StringVar(value="Idle")
        ttk.Label(bar, textvariable=self.status).pack(side="left", padx=12)
        self._full_geometry: str | None = None
        self.apply_topmost()

        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True)
        self.build_tabs()
        self.after_log()
        # Made up front so the Discord bot (if set up) can !start the macro.
        self.engine = Engine(self.cfg)
        self.engine.on_status = self._on_engine_status
        start_hotkeys(hk.start, hk.pause, hk.stop,
                      lambda: root.after(0, self.start),
                      lambda: root.after(0, self.pause),
                      lambda: root.after(0, self.stop))

    def build_tabs(self) -> None:
        for title, attr in TABS:
            outer = ttk.Frame(self.nb)
            canvas = tk.Canvas(outer, highlightthickness=0)
            scroll = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
            canvas.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            canvas.pack(side="left", fill="both", expand=True)
            value = getattr(self.cfg, attr)
            holder = ttk.Frame(canvas)
            if isinstance(value, list):
                form = Collector()
                item_type = get_args(get_type_hints(Config)[attr])[0]
                ListEditor(holder, self.cfg, attr, item_type, form).frame.pack(fill="x")
            else:
                form = Form(holder, value)
                form.frame.pack(fill="x")
            self.forms.append(form)
            canvas.create_window((0, 0), window=holder, anchor="nw")
            holder.bind("<Configure>",
                        lambda e, c=canvas: c.configure(scrollregion=c.bbox("all")))
            self.nb.add(outer, text=title)
        logf = ttk.Frame(self.nb)
        self.log_text = tk.Text(logf, height=20, state="disabled")
        self.log_text.pack(fill="both", expand=True)
        self.nb.add(logf, text="Log")

    def commit(self) -> bool:
        try:
            for f in self.forms:
                for get in list(f.getters):
                    get()
        except ValueError as exc:
            messagebox.showerror("Invalid value", str(exc))
            return False
        return True

    def save(self) -> None:
        if self.commit():
            self.cfg.save(self.preset)
            self.status.set(f"Saved {self.preset.name}")

    def start(self) -> None:
        if not self.commit():
            return
        self.cfg.save(self.preset)
        if self.engine is None or not self.engine.running:
            self.engine = Engine(self.cfg)
        self.engine.on_status = self._on_engine_status
        try:
            self.engine.start()
            self.status.set("Running")
            self.compact(True)
        except ValueError as exc:
            messagebox.showerror("Cannot start", str(exc))

    def _on_engine_status(self, text: str) -> None:
        self.root.after(0, self.status.set, text)
        if text == "Stopped":
            self.root.after(0, self.compact, False)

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
            self.nb.pack_forget()
            y = int(self.root.winfo_screenheight() * 0.42)
            self.root.geometry(f"640x48+8+{y}")
        elif not on and self._full_geometry is not None:
            self.root.geometry(self._full_geometry)
            self._full_geometry = None
            self.nb.pack(fill="both", expand=True)

    def check_updates(self) -> None:
        import threading

        from .. import updater

        self.status.set("Checking for updates...")

        def work():
            try:
                info = updater.check()
                if not info.available:
                    self.root.after(0, self.status.set, "BSSMacro is up to date")
                    return
                self.root.after(0, self._offer_update, info)
            except Exception as exc:
                self.root.after(0, self.status.set, f"Update check failed: {exc}")

        threading.Thread(target=work, daemon=True).start()

    def _offer_update(self, info) -> None:
        if not messagebox.askyesno("Update available",
                                   f"A new version is ready:\n\n{info.message}\n\n"
                                   "Install it and restart? Your settings are kept."):
            self.status.set("Update skipped")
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
            self.status.set("Stopped")
        self.compact(False)

    def after_log(self) -> None:
        lines = []
        while not self.log_q.empty():
            lines.append(self.log_q.get_nowait())
        if lines:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", "\n".join(lines) + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        self.root.after(300, self.after_log)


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
