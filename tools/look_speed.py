"""How fast the gatherer sees on this PC, and what holds it up.

    python tools/look_speed.py [seconds per setting]

Looks at the Roblox window the way the gatherer does and presses no key: stand
anywhere in the game, best in a field. It does so with the token finder off, on
the graphics card and on the processor, each at normal and at higher priority.
Live (Dec 24) looks took up to 8 s in the field while other programs ran on.
"""

from __future__ import annotations

import contextlib
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bssmacro.config import Config  # noqa: E402
from bssmacro.core import priority, tokens, vision  # noqa: E402
from bssmacro.core.control import Control  # noqa: E402
from bssmacro.core.input import FakeInput  # noqa: E402
from bssmacro.core.routes import RouteBook  # noqa: E402
from bssmacro.core.screen import Screen  # noqa: E402
from bssmacro.game import Game  # noqa: E402
from bssmacro.state import State  # noqa: E402
from bssmacro.tasks.roam import Roamer  # noqa: E402

GPU, GPU2, CPU = "DmlExecutionProvider", ("DmlExecutionProvider", {"device_id": 1}), "CPUExecutionProvider"
SETTINGS = [("no finder", None, False), ("graphics card", GPU, False), ("graphics card", GPU, True),
            ("processor", CPU, False), ("processor", CPU, True), ("2nd graphics card", GPU2, True),
            ("no finder", None, True), ("graphics card", GPU, False)]


def finder(provider):
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    opts.intra_op_num_threads = 2 if provider == CPU else 4
    if provider != CPU:
        opts.enable_mem_pattern = False
    detector = tokens.OnnxTokenDetector(str(tokens.BUILTIN_MODEL))
    detector.session = ort.InferenceSession(str(tokens.BUILTIN_MODEL), opts, providers=[provider])
    return detector


def told(name: str, took: list[float]) -> str:
    if not took:
        return f"{name} -"
    took = sorted(took)
    return (f"{name} {took[len(took) // 2] * 1000:.0f}/{took[int(len(took) * 0.95)] * 1000:.0f}/"
            f"{took[-1] * 1000:.0f} ms, over 0.5 s: {sum(t > 0.5 for t in took)}")


def measure(game: Game, detector, seconds: float) -> dict[str, list[float]]:
    trip = SimpleNamespace(aimless=0.0, idle=0.0, stayed=0.0)
    looker = Roamer(game, trip, "pineapple", None, looker=object(), eyes=object())
    until = time.monotonic() + seconds
    took: dict[str, list[float]] = {k: [] for k in ("copy", "read", "find", "pause", "memory")}
    newest: list[np.ndarray] = []

    def look():
        while time.monotonic() < until:
            begun = time.monotonic()
            view = looker._see()
            took["copy"].append(view.copying)
            took["read"].append(time.monotonic() - begun - view.copying)
            newest[:] = [view.full]
            time.sleep(max(0.0, 0.1 - (time.monotonic() - begun)))

    def find():
        while time.monotonic() < until:
            if newest:
                begun = time.monotonic()
                detector.detect(newest[0])
                took["find"].append(time.monotonic() - begun)
            time.sleep(0.02)

    threads = [threading.Thread(target=t) for t in ((look, find) if detector else (look,))]
    for t in threads:
        t.start()
    # The walk's own thread: how late does it wake up, and does new memory come at once?
    while time.monotonic() < until:
        begun = time.monotonic()
        time.sleep(0.015)
        took["pause"].append(time.monotonic() - begun)
        begun = time.monotonic()
        np.ones(4_000_000, np.uint8)
        took["memory"].append(time.monotonic() - begun)
    for t in threads:
        t.join(30)
    return took


def main() -> None:
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 40.0
    folder = Path(tempfile.mkdtemp())
    game = Game(cfg=Config(), inp=FakeInput(), screen=Screen(), control=Control(),
                state=State(folder / "state.json"), routes=RouteBook(folder, None))
    if not game.screen.locate():
        sys.exit("Open Bee Swarm Simulator first.")
    vision.set_view("overview")
    print(f"Window {game.screen.rect}. Middle / 19 of 20 / longest:")
    for name, provider, higher in SETTINGS:
        try:
            detector = finder(provider) if provider else None
        except Exception as exc:  # noqa: BLE001 - this PC may not have it
            print(f"{name}: not here ({exc})"[:160])
            continue
        with priority.above_normal() if higher else contextlib.nullcontext():
            took = measure(game, detector, seconds)
        if detector:
            name += f" ({detector.session.get_providers()[0]})"
        print(f"{time.strftime('%H:%M:%S')} {name}, {'higher' if higher else 'normal'} priority: "
              + "; ".join(told(k, v) for k, v in took.items()), flush=True)


if __name__ == "__main__":
    main()
