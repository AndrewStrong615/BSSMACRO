from __future__ import annotations

import numpy as np
import pytest

from bssmacro.config import Config
from bssmacro.core.control import Control
from bssmacro.core.input import FakeInput
from bssmacro.core.routes import BUILTIN_ROUTE_DIR, RouteBook
from bssmacro.core.screen import FakeScreen
from bssmacro.game import Game
from bssmacro.state import State


class FakeClock:
    """Time that only moves when the macro sleeps."""

    def __init__(self):
        self.t = 1000.0

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


def blank_frame(w=1280, h=720, value=120) -> np.ndarray:
    return np.full((h, w, 3), value, dtype=np.uint8)


def draw_backpack(frame: np.ndarray, pct: int, bar=(0.468, 0.570, 0.012)) -> np.ndarray:
    h, w = frame.shape[:2]
    x0, x1, y = int(bar[0] * w), int(bar[1] * w), int(bar[2] * h)
    frame[y - 3:y + 4, x0:x1] = (40, 40, 40)            # empty bar
    fill = x0 + int((x1 - x0) * pct / 100)
    frame[y - 3:y + 4, x0:fill] = (60, 200, 60)         # green fill
    return frame


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def control(clock):
    return Control(clock=clock.now, sleeper=clock.sleep)


@pytest.fixture
def make_game(tmp_path, clock, control):
    def factory(cfg: Config | None = None, frame_fn=None, routes_dir=None,
                builtin_routes: bool = False) -> Game:
        cfg = cfg or Config()
        frame_fn = frame_fn or (lambda: draw_backpack(blank_frame(), 0))
        state = State(tmp_path / "state.json", clock=clock.now)
        game = Game(cfg=cfg, inp=FakeInput(), screen=FakeScreen(frame_fn),
                    control=control, state=state,
                    routes=RouteBook(routes_dir or tmp_path / "routes",
                                     None if not builtin_routes else BUILTIN_ROUTE_DIR))
        game.reset_wait = 0.1
        return game
    return factory
