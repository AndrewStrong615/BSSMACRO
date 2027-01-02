"""The Presets page: keep more than one setup, and share them."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog, QWidget

from .. import presets
from ..config import Config
from ..words import nice
from . import widgets as W
from .pages import Page, switched_on

if TYPE_CHECKING:
    from .app import App

log = logging.getLogger(__name__)

KIND = "Presets (*.yaml *.yml)"
JOBS = ("stops", "quests", "planters", "bugs", "boosters", "fieldboost", "fielditems", "hotbar", "beesmas",
        "memory", "machines", "vichop", "mondohop", "serverhop")


class PresetsPage(Page):
    title = "Presets"
    subtitle = "Keep more than one setup, and switch between them."

    def __init__(self, app: App):
        super().__init__(app)
        box = self.scrolling()
        self.add = W.Button("Import", self._import_menu, icon="chevron-down", small=True)
        box.addLayout(W.row(None, W.Button("New preset", self.new, icon="plus", small=True),
                            self.add, None))
        self.card = W.frame()
        self.rows = W.column(self.card)
        box.addWidget(self.card)
        box.addWidget(W.label(
            "A preset has your fields, jobs and how it gathers. Your walk speed, sprinkler, server "
            "link, Discord and the like are the same in all of them, and never in an export.",
            "small", wrap=True))
        self.shown: list | None = None

    @property
    def folder(self) -> Path:
        return self.app.preset.parent

    # ------------------------------------------------------------- the list
    def refresh(self) -> None:
        found = presets.files(self.folder)
        now = [self.app.preset] + [(p, p.stat().st_mtime_ns) for p in found]
        if now == self.shown:
            return
        self.shown = now
        W.clear(self.rows)
        for i, path in enumerate(found):
            if i:
                self.rows.addLayout(W.row(None, W.line(), margins=(16, 0, 16, 0)))
            self.rows.addWidget(self._row(path))

    def _row(self, path: Path) -> QWidget:
        here, name = path == self.app.preset, presets.title(path)
        holder = QWidget()
        more = W.Button("", None, "ghost", "ellipsis", small=True, tip=f"More for {name}")
        more.clicked.connect(lambda: self._menu(path, more))
        use = (W.label("In use", "soft") if here else
               W.Button("Use", lambda: self.app.use_preset(path), small=True, tip=f"Use {name}"))
        line = W.row(holder, gap=10, margins=(16, 11, 10, 11))
        line.addLayout(W.column(None, W.label(name, "strong"),
                                W.label(self._about(path), "small", wrap=True), gap=1), 1)
        line.addWidget(use)
        line.addWidget(more)
        return holder

    def _about(self, path: Path) -> str:
        try:
            cfg = self.app.cfg if path == self.app.preset else Config.load(path)
            on = switched_on(cfg)
            fields = ", ".join(nice(f.name) for f in cfg.gather.fields[:4])
        except Exception:               # edited by hand, or cut short
            return "This one can't be read."
        more = len(cfg.gather.fields) - 4
        jobs = ", ".join(self.app.spec(k).title for k in JOBS if k in on)
        return (fields + (f" and {more} more" if more > 0 else "")
                + (f". With {jobs}" if jobs else ""))

    def _pop_up(self, under: QWidget, *lines) -> None:
        menu = W.popup_menu(under)
        for text, do in lines:
            menu.addAction(text).triggered.connect(lambda _=False, do=do: do())
        menu.popup(under.mapToGlobal(QPoint(0, under.height() + 4)))

    def _menu(self, path: Path, under: QWidget) -> None:
        lines = [("Rename", lambda: self.rename(path)), ("Copy", lambda: self.copy(path)),
                 ("Export to a file", lambda: self.export_file(path)),
                 ("Export to the clipboard", lambda: self.export_text(path))]
        if path != self.app.preset:     # so there's always one left
            lines.append(("Delete", lambda: self.delete(path)))
        self._pop_up(under, *lines)

    def _import_menu(self) -> None:
        self._pop_up(self.add, ("From a file", self.import_file),
                     ("From the clipboard", self.import_text))

    # -------------------------------------------------------------- actions
    def _name(self, title: str, name: str, yes: str, instead_of: Path | None = None
              ) -> Path | None:
        name = W.ask_name(self.app.window, title, name, yes,
                          lambda s: presets.new_path(self.folder, s, instead_of))
        return presets.new_path(self.folder, name, instead_of) if name else None

    def _read(self, path: Path) -> Config | None:
        if path == self.app.preset:
            return self.app.cfg if self.app.save() else None
        try:
            return Config.load(path)
        except Exception as exc:
            log.warning("Can't read %s: %s", path, exc)
            W.tell(self.app.window, "That preset can't be read", "Its file is damaged.")
            return None

    def _changed(self, text: str) -> None:
        self.app.show_presets()
        self.refresh()
        self.app.toast.put(text)

    def new(self) -> None:
        """What's set now under another name, to change from there."""
        if self.app.engine is not None and self.app.engine.running:
            self.app.toast.put("Stop the macro first.")
            return
        cfg = self._read(self.app.preset)
        path = cfg and self._name("Name the new preset", "", "Create")
        if path:
            cfg.save(path)
            self.app.use_preset(path)

    def copy(self, path: Path) -> None:
        cfg = self._read(path)
        if cfg:
            to = presets.new_path(self.folder, presets.free_name(self.folder, path.stem))
            cfg.save(to)
            self._changed(f"Copied to {presets.title(to)}")

    def rename(self, path: Path) -> None:
        to = self._name("Rename it", presets.title(path), "Rename", path)
        if to is None or to == path:
            return
        try:
            path.rename(to)
        except OSError as exc:          # open in another program, or gone meanwhile
            log.warning("Couldn't rename %s: %s", path, exc)
            self.app.toast.put(f"Couldn't rename {presets.title(path)}")
            return
        if path == self.app.preset:
            self.app.keep_preset(to)
        self._changed(f"Renamed to {presets.title(to)}")

    def delete(self, path: Path) -> None:
        name = presets.title(path)
        if W.ask(self.app.window, f"Delete {name}?", "You can't get it back.", "Delete",
                 danger=True):
            path.unlink(missing_ok=True)
            self._changed(f"Deleted {name}")

    def export_file(self, path: Path) -> None:
        cfg = self._read(path)
        if not cfg:
            return
        to, _ = QFileDialog.getSaveFileName(
            self.app.window, "Export a preset", str(Path.home() / f"{presets.title(path)}.yaml"),
            KIND)
        if to:
            try:
                Path(to).write_text(presets.shared_text(cfg), encoding="utf-8")
            except OSError as exc:
                W.tell(self.app.window, "It couldn't be saved there", str(exc))
                return
            self.app.toast.put(f"Exported {presets.title(path)}")

    def export_text(self, path: Path) -> None:
        cfg = self._read(path)
        if cfg:
            QGuiApplication.clipboard().setText(presets.shared_text(cfg))
            self.app.toast.put(f"Copied {presets.title(path)}. Paste it anywhere")

    def import_file(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self.app.window, "Import a preset", str(Path.home()),
                                              KIND)
        if not name:
            return
        try:
            with open(name, encoding="utf-8-sig") as f:
                text = f.read(presets.BIGGEST + 1)
        except (OSError, UnicodeDecodeError):
            text = ""
        self._import(text, Path(name).stem)

    def import_text(self) -> None:
        self._import(QGuiApplication.clipboard().text(), "Imported")

    def _import(self, text: str, name: str) -> None:
        try:
            cfg = presets.read_shared(text)
        except ValueError as exc:
            W.tell(self.app.window, "That can't be imported", str(exc))
            return
        path = self._name("Name the imported preset", presets.free_name(self.folder, name), "Import")
        if path:
            presets.keep_own(cfg, self.app.cfg).save(path)
            self._changed(f"Imported {presets.title(path)}. Press Use to switch to it")
