"""Settings forms generated from the dataclasses in ``config.py``.

Every new setting shows up automatically. Its description is the comment
next to it in ``config.py``; ``LABELS`` and ``CHOICES`` make some nicer.
"""

from __future__ import annotations

import dataclasses
import inspect
import re
import tkinter as tk
from collections.abc import Callable
from functools import cache
from typing import Any, get_args, get_origin, get_type_hints

from .. import constants
from ..config import STICKER_STACK
from . import theme as T
from . import widgets as W

# Options offered for a setting, by "Class.name" or just "name".
CHOICES: dict[str, list[str]] = {
    "FieldSlot.name": sorted(constants.FIELDS),
    "FieldSlot.style": ["", "smart", "hop"],
    "sprinkler": list(constants.SPRINKLER_COUNTS),
    "AIGatherSettings.style": ["smart", "hop"],
    "return_method": ["walk", "reset"],
    "move_method": ["cannon", "walk"],
    "mondo": ["off", "kill"],
    "BlenderSlot.item": ["none", *sorted(constants.BLENDER_ITEMS)],
    "ShrineSlot.item": ["none", *sorted(constants.SHRINE_ITEMS)],
    "sticker_printer": ["off", *constants.PRINTER_EGGS],
    "sticker_stack": list(STICKER_STACK),
    "beesmas_time": ["auto", "on", "off"],
    "claim_method": ["walk", "any"],
    "backend": ["auto", "mss", "pil"],
}

LABELS = {
    "boss_baby_love": "Wait for Baby Love before a boss",
    "snail_minutes": "Stump Snail: leave after (minutes)",
    "chick_minutes": "Commando Chick: leave after (minutes)",
    "monster_respawn_percent": "Monster respawn time bonus %",
    "priority": "Priority (higher goes first)",
    "do_quests": "Do what quests ask",
    "gather_interrupt": "Leave a field for quest bugs",
    "use_ant_passes": "Use ant passes for quests",
    "feed_bees": "Feed fruit for quests",
    "read_minutes": "Read the quest log every (minutes)",
    "visit_minutes": "Visit without the log every (minutes)",
    "extras": "Honeystorm and robo pass",
    "beesmas_time": "Beesmas stops",
    "beesmas_interrupt": "Leave the field for Beesmas stops",
    "beesmas": "Which Beesmas stops",
    "memory_skip": "Memory match prizes to skip",
    "sticker_printer": "Sticker printer egg",
    "max_backpack": "Leave at backpack %",
    "gather_minutes": "Leave after (minutes)",
    "use_dipper": "Hold left click while gathering",
    "rotate_fields": "Rotate fields each trip",
    "hive_slot": "Hive slot",
    "balloon_wait": "Wait for the balloon at most (seconds)",
    "walkspeed": "Walk speed",
    "lan": "Allow phones on your Wi-Fi",
    "max_fps": "Max FPS",
    "studs_per_pixel": "Studs per pixel",
    "bot_token": "Bot token",
    "bot_channel_id": "Bot channel ID",
    "ping_user_id": "Your Discord user ID",
    "webhook_url": "Webhook URL",
    "private_server_link": "Private server link",
    "max_servers": "Servers to try in one go",
    "every_minutes": "Go again after (minutes)",
    "hop_timeout_seconds": "Longest wait for a server (seconds)",
    "download_detector": "Download Fuzzy Macro's bee detector (11 MB)",
}

# Settings that live elsewhere in the window, not in the generic forms.
HIDDEN = {"CaptureSettings.always_on_top", "GatherSettings.fields",
          "AIGatherSettings.hive_color"}


def label_for(name: str) -> str:
    return LABELS.get(name) or name.replace("_", " ").capitalize()


@cache
def descriptions(cls: type) -> dict[str, str]:
    """``name: type = default  # comment`` -> {name: comment}."""
    try:
        src = inspect.getsource(cls)
    except (OSError, TypeError):
        return {}
    out = {}
    for m in re.finditer(r"^\s+(\w+):[^#\n]*#\s*(.+)$", src, re.MULTILINE):
        text = m.group(2).strip()
        out[m.group(1)] = text[0].upper() + text[1:]
    return out


def choices_for(cls: type, name: str) -> list[str] | None:
    return CHOICES.get(f"{cls.__name__}.{name}") or (
        CHOICES.get(name) if name != "name" else None)


class Form:
    """Two-way binding between a dataclass instance and widgets.

    Widgets hold the values until :meth:`commit` writes them back (which
    can raise ValueError for a bad number)."""

    def __init__(self, parent: tk.Widget, obj: Any, title: str | None = None):
        self.obj = obj
        self.getters: list[Callable[[], None]] = []
        self.frame = tk.Frame(parent, bg=T.BG)
        self._section(self.frame, obj, title)

    # ------------------------------------------------------------ layout
    def _section(self, parent, obj, title: str | None) -> None:
        if title:
            W.label(parent, title, font=T.F.h2).pack(fill="x", pady=(8, 8))
        card = W.Card(parent, padding=0)
        card.pack(fill="x", pady=(0, 14))
        later: list[tuple[str, Any, Any]] = []
        first = True
        hints = get_type_hints(type(obj))
        for f in dataclasses.fields(obj):
            if f"{type(obj).__name__}.{f.name}" in HIDDEN:
                continue
            tp, value = hints[f.name], getattr(obj, f.name)
            origin = get_origin(tp)
            # Nested groups and lists get their own cards after the simple rows.
            if dataclasses.is_dataclass(value) or origin is dict or (
                    origin is list and dataclasses.is_dataclass(get_args(tp)[0])):
                later.append((f.name, tp, value))
                continue
            if not first:
                tk.Frame(card, bg=T.BORDER, height=1).pack(fill="x", padx=16)
            first = False
            self._row(card, obj, f.name, tp, value)
        if first:
            card.destroy()
        for name, tp, value in later:
            origin = get_origin(tp)
            if dataclasses.is_dataclass(value):
                self._section(parent, value, label_for(name))
            elif origin is dict:
                self._dict(parent, obj, name, value)
            else:
                ListEditor(parent, obj, name, get_args(tp)[0], self).frame.pack(fill="x")

    def _row(self, card, obj, name: str, tp, value) -> None:
        row = tk.Frame(card, bg=T.CARD, padx=16, pady=10)
        row.pack(fill="x")
        text = tk.Frame(row, bg=T.CARD)
        text.pack(side="left", fill="x", expand=True)
        W.label(text, label_for(name), font=T.F.bold).pack(fill="x")
        desc = descriptions(type(obj)).get(name)
        if desc:
            W.label(text, desc, font=T.F.small, fg=T.MUTED, wraplength=440).pack(fill="x")
        holder = tk.Frame(row, bg=T.CARD)
        holder.pack(side="right", padx=(16, 0))
        self._control(holder, obj, name, tp, value)

    def _control(self, holder, obj, name, tp, value) -> None:
        origin = get_origin(tp)
        if tp is bool:
            var = tk.BooleanVar(value=value)
            W.Toggle(holder, var).pack()
            self.getters.append(lambda o=obj, n=name, v=var: setattr(o, n, bool(v.get())))
            return
        if origin is list:
            text, conv = ", ".join(map(str, value)), (
                lambda s: [v.strip() for v in s.split(",") if v.strip()])
            width = 34
        elif origin is tuple:
            types = [type(v) for v in value]
            text = ", ".join(map(str, value))
            conv = (lambda s, types=types: tuple(
                int(round(float(v))) if t is int else float(v)
                for t, v in zip(types, s.split(","))))
            width = 12
        else:
            conv = {int: int, float: float}.get(tp, str)
            text = str(value)
            width = 10 if tp in (int, float) else 34
        var = tk.StringVar(value=text)
        options = choices_for(type(obj), name)
        if options and len(options) <= 4:
            W.Segmented(holder, var, [(o, o.title() if o.isalpha() else o) for o in options]).pack()
        elif options:
            W.combo(holder, var, options).pack()
        else:
            W.entry(holder, var, width=width, secret="token" in name).pack(ipady=4)

        def get(o=obj, n=name, v=var, c=conv):
            try:
                setattr(o, n, c(v.get()))
            except ValueError:
                raise ValueError(f"'{v.get()}' isn't a valid value for "
                                 f"{label_for(n).lower()}.") from None
        self.getters.append(get)

    def _dict(self, parent, obj, name, value: dict) -> None:
        W.label(parent, label_for(name), font=T.F.h2).pack(fill="x", pady=(8, 8))
        card = W.Card(parent, padding=12)
        card.pack(fill="x", pady=(0, 14))
        cols = 3
        for c in range(cols):
            card.columnconfigure(c, weight=1, uniform="d")
        for i, (k, v) in enumerate(value.items()):
            cell = tk.Frame(card, bg=T.CARD, padx=6, pady=6)
            cell.grid(row=i // cols, column=i % cols, sticky="ew")
            if isinstance(v, bool):
                var = tk.BooleanVar(value=v)
                W.Toggle(cell, var).pack(side="left")
                W.label(cell, k.capitalize()).pack(side="left", padx=(8, 0))
                self.getters.append(lambda d=value, k=k, var=var: d.__setitem__(k, bool(var.get())))
            else:
                svar = tk.StringVar(value=str(v))
                W.label(cell, k.capitalize()).pack(side="left")
                W.entry(cell, svar, width=6).pack(side="right", ipady=3)

                def get(d=value, k=k, var=svar):
                    try:
                        d[k] = int(var.get())
                    except ValueError:
                        raise ValueError(f"'{var.get()}' isn't a whole number ({k}).") from None
                self.getters.append(get)

    def commit(self) -> None:
        for get in list(self.getters):
            get()


class ListEditor:
    """Edits a list of dataclasses (planters, hotbar slots) as cards."""

    def __init__(self, parent, owner, attr: str, item_type: type, form: Form,
                 title: str | None = None):
        self.owner, self.attr, self.item_type, self.form = owner, attr, item_type, form
        self.frame = tk.Frame(parent, bg=T.BG)
        head = tk.Frame(self.frame, bg=T.BG)
        head.pack(fill="x", pady=(8, 8))
        W.label(head, title or label_for(attr), font=T.F.h2).pack(side="left")
        W.Button(head, "+ Add", self.add).pack(side="right")
        self.inner = tk.Frame(self.frame, bg=T.BG)
        self.inner.pack(fill="x")
        self.forms: list[Form] = []
        form.getters.append(self.commit)
        self.render()

    def render(self) -> None:
        for child in self.inner.winfo_children():
            child.destroy()
        self.forms = []
        for i, item in enumerate(getattr(self.owner, self.attr)):
            box = tk.Frame(self.inner, bg=T.BG)
            box.pack(fill="x")
            head = tk.Frame(box, bg=T.BG)
            head.pack(fill="x")
            W.caps(head, f"#{i + 1}").pack(side="left")
            W.Button(head, "Remove", lambda i=i: self.remove(i), kind="ghost",
                     padx=6, pady=2).pack(side="right")
            sub = Form(box, item)
            sub.frame.pack(fill="x")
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


class ListForm:
    """A page that is only a list editor (the hotbar)."""

    def __init__(self, parent, owner, attr: str):
        self.getters: list[Callable[[], None]] = []
        self.frame = tk.Frame(parent, bg=T.BG)
        item_type = get_args(get_type_hints(type(owner))[attr])[0]
        ListEditor(self.frame, owner, attr, item_type, self, title="Slots").frame.pack(fill="x")

    def commit(self) -> None:
        for get in list(self.getters):
            get()

