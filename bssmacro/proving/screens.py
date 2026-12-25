"""Can the macro still read the game's windows? For after an update of the game.

``python -m bssmacro screens`` looks at the game as it is, opens the bag and the
quest log for a moment, and says what it can read. It moves nowhere and uses
nothing. ``python -m bssmacro screens picture.png ...`` does the same with
pictures of the whole Roblox window, without the game.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from .. import menus
from ..core import bag, buffs, honey, nectar, pictures, questlog, vision

if TYPE_CHECKING:
    from ..game import Game


@dataclass
class Read:
    what: str
    result: str
    ok: bool


def bag_names(frame: np.ndarray) -> list[str]:
    names = sorted(p.stem.removeprefix("bag_") for p in pictures.PICTURE_DIR.glob("bag_*.png"))
    return [name for name in names if bag.find(frame, name, menus.BAG_TOP) is not None]


def read_game(frame: np.ndarray, offset: tuple[int, int] = (62, 6)) -> list[Read]:
    """What is always on the screen. Buffs come and go, so having none is fine."""
    total = honey.honey_total(frame)
    meter = vision.backpack_percent(frame, offset)
    speed = buffs.read_speed_buffs(frame)
    stacks, _ = buffs.read_precision(frame)
    levels = [f"{name} {level:.0f}%" for name, level in nectar.read_nectars(frame).items() if level]
    quests = vision.pinned_quests(frame)
    out = [Read("honey", "can't read it" if total is None else f"{total:,}", total is not None),
           Read("pollen bar", "can't find it" if meter is None else f"{meter}%", meter is not None),
           Read("buffs", f"haste {speed.haste}, Precision {stacks}, "
                         f"nectar: {', '.join(levels) or 'none'}", True)]
    if quests.stop:
        out.append(Read("pinned quests", f"rows {quests.start} to {quests.stop}", True))
    if menus.prompt_shows(frame):
        out.append(Read("prompt", "there's an E to press", True))
    elif menus.prompt_refuses(frame):
        out.append(Read("prompt", "a red box, so not now", True))
    for answer in ("yes", "no"):
        if menus.question(frame, answer):
            out.append(Read("question", f"a button {answer.title()}", True))
    if menus.way_out(frame):
        out.append(Read("window", "a button to close it", True))
    return out


def read_bag(frame: np.ndarray) -> list[Read]:
    rows = bag.rows(frame, menus.BAG_TOP)
    if not rows:
        return [Read("bag", "open, but it doesn't look like a list of items (Grid View?)", False)]
    return [Read("bag", f"{len(rows)} items, of which we know: "
                        f"{', '.join(bag_names(frame)) or 'none'}", True)]


def read_quests(frame: np.ndarray) -> list[Read]:
    found = questlog.entries(frame)
    bars = sum(len(quest.bars) for quest in found)
    return [Read("quest log", f"{len(found)} quests with {bars} bars", bool(bars))]


def read(frame: np.ndarray, offset: tuple[int, int] = (62, 6)) -> list[Read]:
    """All of it, from one picture of the whole window."""
    out = read_game(frame, offset)
    if menus.is_open(frame, "itemmenu"):
        out += read_bag(frame)
    if menus.is_open(frame, "questlog"):
        out += read_quests(frame)
    return out


def look(game: "Game") -> list[Read]:
    """Live: the game, the bag and the quest log, each with a picture of it."""
    menus.close_menus(game)
    game.park_mouse()
    game.control.sleep(0.5)
    frame = game.grab()
    game._save_debug_frame(frame, "screens_game")
    out = read_game(frame, game.cfg.capture.backpack_offset)
    try:
        for tab, what, reader in (("itemmenu", "bag", read_bag),
                                  ("questlog", "quest log", read_quests)):
            opened = menus.open_menu(game, tab)
            game.park_mouse()
            game.control.sleep(0.5)
            frame = game.grab()
            game._save_debug_frame(frame, f"screens_{tab}")
            out += reader(frame) if opened else [Read(what, "it didn't open", False)]
    finally:
        menus.close_menus(game)
    return out


def load(path: str | Path) -> np.ndarray:
    from PIL import Image

    return np.asarray(Image.open(path).convert("RGB"))


def report(reads: list[Read]) -> str:
    return "\n".join(f"  {'ok ' if r.ok else 'BAD'}  {r.what}: {r.result}" for r in reads)
