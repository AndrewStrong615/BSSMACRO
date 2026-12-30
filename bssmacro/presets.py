"""Presets: more than one setup, each in a file of its own.

As Revolution Macro's: a preset has the fields, the jobs and how it gathers. What's
about the player and this PC (``OWN``) is the same in all of them, so it comes along
when you switch, and it's never exported: that's also where every secret is.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import re
from pathlib import Path
from typing import Any, get_args, get_origin, get_type_hints

import yaml

from .config import PRESET_DIR, Config

log = logging.getLogger(__name__)

# Whole parts of the config, and single settings.
OWN = ("character", "training", "reconnect", "discord", "dashboard", "hotkeys", "capture", "relay",
       "gather.sprinkler", "gather.sprinkler_slot", "gather.sprinkler_spacing",
       "ai.model_path", "ai.studs_per_pixel")
ACTIVE = "active.txt"           # in the presets' folder: the name of the one in use
LONGEST_NAME, BIGGEST = 40, 200_000
_TAKEN_BY_WINDOWS = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)", re.IGNORECASE)


# ------------------------------------------------------------------- files
def files(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.yaml"), key=lambda p: p.stem.lower())


def title(path: Path) -> str:
    return path.stem[:1].upper() + path.stem[1:]


def current(folder: Path = PRESET_DIR) -> Path:
    """The one in use: the last picked in the window, else default.yaml."""
    try:
        path = folder / Path((folder / ACTIVE).read_text(encoding="utf-8").strip()).name
        if path.suffix == ".yaml" and path.is_file():
            return path
    except (OSError, ValueError):
        pass
    return folder / "default.yaml"


def set_current(path: Path) -> None:
    (path.parent / ACTIVE).write_text(path.name, encoding="utf-8")


def new_path(folder: Path, name: str, instead_of: Path | None = None) -> Path:
    """Where a preset of this name goes. ValueError says what's wrong with the name."""
    name = " ".join(name.split())
    if not name:
        raise ValueError("Give it a name.")
    if len(name) > LONGEST_NAME:
        raise ValueError(f"Use {LONGEST_NAME} letters at most.")
    if not re.fullmatch(r"[\w\- ]+", name) or _TAKEN_BY_WINDOWS.fullmatch(name):
        raise ValueError("Use only letters, numbers, spaces and dashes.")
    if any(p.stem.lower() == name.lower() for p in files(folder) if p != instead_of):
        raise ValueError(f"You already have one called “{name}”.")
    return folder / f"{name}.yaml"


def free_name(folder: Path, name: str) -> str:
    """The name, with a number after it if it's taken."""
    name = " ".join(re.sub(r"[^\w\- ]+", " ", name).split())[:LONGEST_NAME - 4] or "Preset"
    taken = {p.stem.lower() for p in files(folder)}
    n, out = 1, name
    while out.lower() in taken:
        n += 1
        out = f"{name} {n}"
    return out


# ------------------------------------------------------------------ sharing
def keep_own(cfg: Config, mine: Config) -> Config:
    """Put what's about the player and this PC in ``mine`` into ``cfg``."""
    for name in OWN:
        part, _, key = name.partition(".")
        if key:
            setattr(getattr(cfg, part), key, getattr(getattr(mine, part), key))
        else:
            setattr(cfg, part, getattr(mine, part))
    return cfg


def shared_text(cfg: Config) -> str:
    """A preset for somebody else, without anything in ``OWN``."""
    data = cfg.to_dict()
    for name in OWN:
        part, _, key = name.partition(".")
        if key:
            del data[part][key]
        else:
            del data[part]
    return "# A preset for Honeywise Macro\n" + yaml.safe_dump(data, sort_keys=False)


def read_shared(text: str) -> Config:
    """A preset from somebody else. ValueError if it isn't one, or something in it would
    break the macro: the window couldn't even open with some of what a file can say."""
    if len(text) > BIGGEST:
        raise ValueError("That's too big for a preset.")
    try:
        data = yaml.safe_load(text)
    except (yaml.YAMLError, ValueError, RecursionError):
        data = None
    parts = {f.name for f in dataclasses.fields(Config)} - set(OWN)
    if not isinstance(data, dict) or not parts & set(data):
        raise ValueError("That isn't a preset of Honeywise Macro.")
    try:
        cfg = Config.from_dict({k: v for k, v in data.items() if k in parts})
        _check(Config, cfg, "")
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Something in that preset isn't right: {exc}.") from None
    plain = Config()
    for part in parts - {"hotbar"}:         # stops and tokens this version doesn't know
        for key, known in vars(getattr(plain, part)).items():
            if isinstance(known, dict):
                values = getattr(getattr(cfg, part), key)
                for k in [k for k in values if k not in known]:
                    del values[k]
    if len(cfg.planters.cycles) != len(plain.planters.cycles):
        raise ValueError("Something in that preset isn't right: its planter schedule.")
    problems = cfg.validate()
    if problems:
        raise ValueError(f"Something in that preset isn't right: {problems[0]}")
    return cfg


def _check(tp: Any, value: Any, where: str) -> None:
    """Whether a value is what ``config.py`` says it should be."""
    origin, args = get_origin(tp), get_args(tp)
    if dataclasses.is_dataclass(tp):
        hints = get_type_hints(tp)
        for f in dataclasses.fields(tp):
            _check(hints[f.name], getattr(value, f.name), f"{where}.{f.name}".strip("."))
        return
    fits = isinstance(value, origin or tp)
    if tp in (int, float):
        fits = fits and not isinstance(value, bool) and math.isfinite(value)
    if not fits:
        raise ValueError(f"{where} can't be {str(value)[:40]!r}")
    if origin is list:
        for v in value:
            _check(args[0], v, where)
    elif origin is dict:
        for k, v in value.items():
            _check(args[0], k, where)
            _check(args[1], v, f"{where}.{k}")
