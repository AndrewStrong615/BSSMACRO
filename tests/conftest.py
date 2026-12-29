from __future__ import annotations

import numpy as np
import pytest

from bssmacro.config import Config
from bssmacro.core.control import Control
from bssmacro.core.input import FakeInput
from bssmacro.core.movement import Mover
from bssmacro.core.routes import BUILTIN_ROUTE_DIR, RouteBook
from bssmacro.core.screen import FakeScreen
from bssmacro.game import Game
from bssmacro.state import State


def pytest_collection_modifyitems(items):
    """While a live failure is open, the tests that replay it must fail."""
    from bssmacro.proving import cases

    known = cases.load()
    for item in items:
        for mark in item.iter_markers("live_case"):
            if mark.args[0] not in known:
                raise pytest.UsageError(f"{item.nodeid}: no live case {mark.args[0]!r} in "
                                        f"{cases.LEDGER}")
            if known[mark.args[0]].state == "open":
                item.add_marker(pytest.mark.xfail(strict=True, reason=f"{mark.args[0]} is open"))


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


def draw_backpack(frame: np.ndarray, pct: int, offset=(62, 6)) -> np.ndarray:
    """Paint the pollen meter color for ``pct`` where the game shows it."""
    from bssmacro.core.vision import BACKPACK_COLORS

    h, w = frame.shape[:2]
    step = min(100, max(0, int(round(pct / 5.0)) * 5))
    color = dict(BACKPACK_COLORS)[step]
    x, y = w // 2 + offset[0], offset[1]
    frame[max(0, y - 5):y + 6, x - 24:x + 24] = (200, 200, 200)   # the pollen box (under the 215 of text)
    frame[max(0, y - 3):y + 4, x - 20:x + 20] = color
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
                    control=control, state=state, debug_dir=tmp_path / "debug",
                    routes=RouteBook(routes_dir or tmp_path / "routes",
                                     None if not builtin_routes else BUILTIN_ROUTE_DIR))
        game.reset_wait = 0.1
        game.reset_tries = 1        # no hive on most pretend screens
        game.watch_blocks = False   # a fake screen stands still: every walk would look blocked
        return game
    return factory


class Placed(Mover):
    """A mover that a test can put somewhere."""

    offset = property(lambda self: (self.x, self.z),
                      lambda self, at: self.__dict__.update(x=at[0], z=at[1]))


def bare_game(now=lambda: 0.0, cfg: Config | None = None, walkspeed: float = 33.0,
              offset=(0.0, 0.0)) -> Game:
    """A real game that a test moves by hand, instead of a pretend one with only what the
    test's author thought of. Live, Dec 29: the pretend one's quests were a list, the real
    ones a dict, and every petal trip crashed."""
    cfg = cfg or Config()
    cfg.character.walkspeed, cfg.character.haste_compensation = walkspeed, False
    inp, control = FakeInput(), Control(clock=now, sleeper=lambda s: None)
    game = Game(cfg=cfg, inp=inp, screen=FakeScreen(blank_frame), control=control,
                state=State(None, clock=now), mover=Placed(inp, control, walkspeed),
                routes=RouteBook(BUILTIN_ROUTE_DIR, BUILTIN_ROUTE_DIR))
    game.mover.offset = offset
    return game


@pytest.fixture(autouse=True)
def _real_quests(monkeypatch):
    """What tests put into a game's quests is of the kind the macro puts there."""
    from bssmacro.questdata import Quest

    def put(game, name, value):
        if name == "quests":
            assert value is None or isinstance(value, dict) and all(
                isinstance(k, str) and isinstance(q, Quest) for k, q in value.items()), value
        elif name in ("quest_timers", "unfed", "only_look"):
            assert isinstance(value, set), (name, value)
        elif name == "quest_tokens":
            assert isinstance(value, frozenset), value
        object.__setattr__(game, name, value)

    monkeypatch.setattr(Game, "__setattr__", put, raising=False)


@pytest.fixture(autouse=True)
def _training_files_in_tmp(tmp_path, monkeypatch):
    """Keep trip logs and recorded frames out of the real data folder."""
    import bssmacro.training as training
    monkeypatch.setattr(training, "TRAIN_DIR", tmp_path / "training")
    monkeypatch.setattr(training, "FRAME_DIR", tmp_path / "training" / "frames")
    monkeypatch.setattr(training, "LABEL_DIR", tmp_path / "training" / "labels")
    monkeypatch.setattr(training, "TRIP_LOG", tmp_path / "training" / "trips.jsonl")


@pytest.fixture(autouse=True)
def _no_builtin_model(request, tmp_path, monkeypatch):
    """The built-in token model takes ~100 ms a frame, and the fake clock asks for hundreds."""
    if "builtin_model" not in request.keywords:
        import bssmacro.core.tokens as tokens
        monkeypatch.setattr(tokens, "BUILTIN_MODEL", tmp_path / "no-model.onnx")


@pytest.fixture(autouse=True)
def _looks_take_no_time(monkeypatch):
    """The fake clock runs far ahead of a real thread, as if every look hung."""
    from bssmacro.tasks import gather, roam

    class Eyes(roam.Eyes):
        def start(self, see):
            self._busy = True
            self._run(see)

    monkeypatch.setattr(gather, "create_eyes", Eyes)


@pytest.fixture(autouse=True)
def natro_says(monkeypatch):
    """What Natro's page says about Beesmas ("1": it's on); no test asks the real one.
    Answers at once, instead of on a thread."""
    import queue
    import threading
    from types import SimpleNamespace

    from bssmacro import beesmas

    said = SimpleNamespace(text="1", asked=0)

    def fetch():
        said.asked += 1
        if said.text is None:
            raise OSError("no network")
        return said.text

    monkeypatch.setattr(beesmas, "_fetch", fetch)
    monkeypatch.setattr(beesmas, "_answers", queue.SimpleQueue())
    monkeypatch.setattr(beesmas, "_asking", threading.Event())
    monkeypatch.setattr(beesmas, "_ask_aside", beesmas._ask)
    return said


@pytest.fixture(autouse=True)
def _the_window_it_was_measured_in(monkeypatch):
    from bssmacro.core import layout
    monkeypatch.setattr(layout, "_window", layout.HIGH)


@pytest.fixture(autouse=True)
def _models_load_afresh(monkeypatch):
    import bssmacro.core.tokens as tokens
    monkeypatch.setattr(tokens, "_loaded", None)


def pytest_configure(config):
    config.addinivalue_line("markers", "builtin_model: let this test load the built-in token model")
    config.addinivalue_line("markers", "live_case(id): replays this failure of a live round "
                            "(tests/live/cases.yaml)")
