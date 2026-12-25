"""Walk to the honey dispenser a few times and write down, in numbers only, what the
buff bar showed and when the E prompt came and went. Saves no pictures. Never presses E.

Run from the macro's folder, with the macro's Python, Roblox open and no macro running:
    python watch_walk.py [tries] [preset]        (defaults: 3 tries, the usual preset)
Prints one JSON line per try and saves them all in walk_numbers.json next to this file.
"""
import json
import logging
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path.cwd()))
from bssmacro.core import buffs, vision  # noqa: E402

ROUTE = "dispenser_honey dispenser"
KINDS = ("brown", "black", "panda", "polar", "gummy", "science", "mother")
LOOK_ROWS = range(80, 111)      # the icon's row should be 94 to 96
GAP = 0.05                      # s between looks kept


def closeness(top, row):
    """How far off (0 = same) the best place for this row of pixels is, and where."""
    want = np.frombuffer(bytes.fromhex(row), np.uint8).reshape(-1, 3).astype(np.int16)
    best = (999, 0, 0)
    for y in LOOK_ROWS:
        line = top[y].astype(np.int16)
        n = len(line) - len(want) + 1
        off = np.zeros(n, np.int16)
        for i, colour in enumerate(want):
            np.maximum(off, np.abs(line[i:i + n] - colour).max(axis=1), out=off)
        x = int(off.argmin())
        best = min(best, (int(off[x]), x, y))
    return best


def one_try(game, route=ROUTE):
    looks, keys = [], []
    now = game.control.now

    def grab_top():
        frame = game._grab_top(160, 0, game.screen.rect.width)
        if not looks or now() - looks[-1][0] >= GAP:
            looks.append((now(), frame[:160].copy()))
        return frame

    down, up = game.inp.keys_down, game.inp.keys_up
    game.inp.keys_down = lambda k: (keys.append((now(), "down", list(k))), down(k))[1]
    game.inp.keys_up = lambda k: (keys.append((now(), "up", list(k))), up(k))[1]
    old = game._bar.grab
    try:
        game.reset_character()
        looks.clear()
        keys.clear()
        game._bar.grab = grab_top
        game.travel(route, from_reset=False)
        time.sleep(0.5 if game.control.real_time else 0)
        grab_top()
    finally:
        game._bar.grab = old
        del game.inp.keys_down, game.inp.keys_up
    start = next((t for t, what, k in keys if what == "down" and "a" in k), None)
    if start is None or not looks:
        return {"error": "the walk left never began", "keys": keys}
    end = next(t for t, what, k in keys if t > start and what == "up" and "a" in k)
    speed = game.cfg.character.walkspeed
    out, tiles, last, factor = [], 0.0, start, 1.0
    for t, top in looks:
        frame = np.zeros((game.screen.rect.height, top.shape[1], 3), np.uint8)
        frame[:160] = top
        if start < t <= end:        # the distance the macro believes it walked
            tiles += (t - last) * speed * factor / 4
            last = t
        read = buffs.read_speed_buffs(frame)
        factor = read.factor(speed)
        bears = sorted((*closeness(top, row), kind) for kind, row in zip(KINDS, buffs.BEAR_ROWS))
        out.append({"t": round(t - start, 2), "tiles": round(tiles, 1), "x": round(factor, 3),
                    "haste": read.haste, "bear": read.bear, "prompt": bool(vision.prompt_box_visible(frame)),
                    "bears": bears[:2]})
    shown = [o for o in out if o["prompt"] and o["t"] > 0]
    return {"walkspeed": speed, "hive": game.cfg.reconnect.hive_slot, "leg_s": round(end - start, 2),
            "prompt_from": shown[0] if shown else None, "prompt_to": shown[-1] if shown else None,
            "prompt_at_end": out[-1]["prompt"], "looks": out}


def main():
    from bssmacro.config import Config
    from bssmacro.__main__ import DEFAULT_PRESET
    from bssmacro.engine import Engine
    tries = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    cfg = Config.load(sys.argv[2] if len(sys.argv) > 2 else DEFAULT_PRESET)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    engine = Engine(cfg, game_factory=lambda c, k: None)    # no bot, no live view
    game = engine._make_game(cfg, engine.control)
    if not game.focus_roblox():
        return
    results = []
    try:
        game.ensure_hive()          # finds our own hive, as the macro does at its start
        for _ in range(tries):
            results.append(one_try(game))
            print(json.dumps({k: v for k, v in results[-1].items() if k != "looks"}), flush=True)
    finally:
        game.inp.release_all()
        Path(__file__).with_name("walk_numbers.json").write_text(json.dumps(results))


if __name__ == "__main__":
    main()
