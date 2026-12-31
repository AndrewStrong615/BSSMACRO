"""Mondo Hop and Server Hop: when they change servers, and when they stop."""

import time

import pytest

from bssmacro.config import Config
from bssmacro.core import mobs, pictures
from bssmacro.proving import rounds
from bssmacro.scheduler import Scheduler
from bssmacro.tasks import bugs, hopping

from .window import Window

HOUR = time.mktime((2026, 12, 20, 21, 0, 0, 0, 0, -1))


class World(Window):
    """Servers "0" (where we begin), "1", ... and Mondo Chick on all but ``absent``, beaten
    ``lives`` seconds after we came. It's ``minute`` past nine when we begin."""

    def __init__(self, make_game, monkeypatch, clock, minute=1.0, lives=60.0, servers=30):
        cfg = Config()
        cfg.character.hive_bees = 50
        cfg.mondo_hop.enabled = True
        self.lives, self.absent, self.full, self.shut = lives, set(), set(), False
        self.server, self.joined, self.claimed, self.fought = "0", [], [], []
        self.arrived, self.nights, self.looted, self.home = None, set(), [], []
        super().__init__(lambda c, frame_fn: make_game(c, frame_fn=frame_fn, builtin_routes=True), cfg)
        game, begin = self.game, clock.t
        game.wall_clock = lambda: HOUR + 60 * minute + clock.t - begin
        game.disconnected = lambda: False
        game.interrupt_check = lambda: False
        game.travel, game.join_server, game.ensure_hive = self.travel, self.join, self.claim
        game.night = lambda: self.server in self.nights
        game.rejoin = lambda: self.home.append(self.server)
        self.list = [{"id": str(n), "playing": 3, "maxPlayers": 6} for n in range(1, servers + 1)]
        monkeypatch.setattr(hopping, "fetch_public_servers", lambda order, cursor: (self.list, ""))
        status, walk = game.status, game.walk_steps
        game.status = lambda text: (self.looted.append(game.control.now())
                                    if text.startswith("Looting") else None, status(text))
        self.loots = []

        def timed(steps, *seconds):
            if seconds:
                self.loots.append(seconds[0])
            return walk(steps, *seconds)
        game.walk_steps = timed

    def travel(self, name, rest=0.0, **k):
        self.game.control.sleep(25)
        self.arrived = self.game.control.now()
        self.fought.append(self.server)
        return True

    def join(self, server, seconds):
        self.game.control.sleep(25)
        self.arrived = None
        self.joined.append(server)
        if self.shut:
            return False
        self.server = server
        return True

    def claim(self):
        self.game.control.sleep(40)
        self.claimed.append(self.server)
        return self.server not in self.full

    def paint(self, frame):
        if self.arrived is not None and self.server not in self.absent \
                and self.game.control.now() - self.arrived < self.lives:
            frame[300:330, 800:1000] = mobs.DAMAGE
            frame[300:330, 800:900] = mobs.HEALTH

    @property
    def killed(self):
        return self.game.stats.counters["mondo chick"]

    @property
    def minute(self):
        return time.localtime(self.game.wall_clock()).tm_min


@pytest.fixture
def world(make_game, monkeypatch, clock):
    return lambda **k: World(make_game, monkeypatch, clock, **k)


# ---------------------------------------------------------------- Mondo Hop
def test_beats_mondo_here_and_then_on_other_servers_until_he_leaves(world, clock):
    w, task = world(), bugs.MondoHopTask()
    assert task.enabled(w.game) and task.due(w.game) and task.interrupts(w.game)
    task.run(w.game)
    assert w.fought[0] == "0" and w.fought[1:] == w.claimed[:len(w.fought) - 1]
    assert w.killed >= len(w.fought) - 1 >= 3           # the last may be cut short, as he leaves
    assert len(set(w.joined)) == len(w.joined)          # none twice
    assert 14 <= w.minute <= 17
    assert set(w.loots) == {30}                         # Revolution's
    assert not task.due(w.game) and not w.home          # no private server: it stays
    clock.t += 3600 - 60 * w.minute + 60                # 10:01
    assert task.due(w.game)


def test_goes_back_to_the_private_server(world):
    w = world()
    w.game.cfg.reconnect.private_server_link = "https://x?privateServerLinkCode=abc"
    bugs.MondoHopTask().run(w.game)
    assert len(w.home) == 1
    w.game.cfg.reconnect.private_server_link = "https://x"      # leads nowhere: as without one
    bugs.MondoHopTask().run(w.game)
    assert len(w.home) == 1


def test_goes_on_where_he_is_not_there_or_no_hive_is_free(world):
    w = world()
    w.absent = {"0"} | {str(n) for n in range(1, 31, 2)}
    w.full = {str(n) for n in range(2, 31, 4)}
    bugs.MondoHopTask().run(w.game)
    assert not set(w.fought) & w.full
    there = len([s for s in w.fought if s not in w.absent])
    assert there - 1 <= w.killed <= there               # the last may be cut short, as he leaves
    assert len(w.fought) > 1


def test_only_the_first_server_is_skipped_for_his_buff(world):
    w = world()
    paint = w.paint
    w.paint = lambda f: (paint(f), pictures.draw(f, "mondo_buff", 300, 60))
    bugs.MondoHopTask().run(w.game)
    assert "0" not in w.fought and w.killed


def test_not_outside_his_minutes(world):
    w, task = world(minute=14.0), bugs.MondoHopTask()
    assert not task.due(w.game)
    w = world(minute=13.9)
    assert task.due(w.game)


@pytest.mark.parametrize("shut", [True, False])
def test_gives_up_when_no_server_lets_us_in(world, shut):
    w = world(minute=1.0, servers=30 if shut else 0)
    w.shut = shut
    if shut:        # the way home finds one
        w.claim = w.game.ensure_hive = lambda: True
    bugs.MondoHopTask().run(w.game)
    assert w.minute < 12 and w.fought == ["0"]
    assert not w.joined or shut


def test_goes_before_the_plain_mondo_and_does_its_work(world):
    w = world()
    w.game.cfg.collect.mondo = "buff"       # Mondo Hop kills him all the same
    plan = Scheduler(w.game)
    assert isinstance(plan.next_task(), bugs.MondoHopTask)
    plan.next_task().run(w.game)
    assert w.killed and not bugs.MondoTask().due(w.game)


def test_can_be_tried_like_a_stop():
    cfg, timers = rounds.stops_config(Config(), ["mondo hop"])
    assert cfg.mondo_hop.enabled and timers == {"mondo hop": "mondo hop"}


# --------------------------------------------------------------- Server Hop
@pytest.fixture
def hop(world, monkeypatch):
    def make(**settings):
        w = world()
        w.game.cfg.mondo_hop.enabled, w.game.cfg.server_hop.enabled = False, True
        for name, value in settings.items():
            setattr(w.game.cfg.server_hop, name, value)
        w.paused = []

        def pause():
            w.paused.append(w.server)
            if len(w.paused) == 2:
                raise KeyboardInterrupt
        monkeypatch.setattr(w.game.control, "pause", pause)     # and at once resumed
        plan = Scheduler(w.game)
        with pytest.raises(KeyboardInterrupt):
            for _ in range(100):
                plan.step()
        return w
    return make


def test_hops_until_it_is_night_and_on_after_a_pause(world, monkeypatch, hop):
    monkeypatch.setattr(World, "claim", lambda self: pytest.fail("claimed a hive"))
    nights = {"4", "9"}
    init = World.__init__
    monkeypatch.setattr(World, "__init__", lambda self, *a, **k: (init(self, *a, **k),
                                                                  self.nights.update(nights))[0])
    w = hop()
    assert set(w.paused) == nights and w.joined[-1] == w.paused[-1]
    assert len(set(w.joined)) == len(w.joined)


def test_pauses_on_every_server_if_asked(hop):
    w = hop(stop_at_night=False)
    assert w.joined == w.paused


def test_pauses_after_so_many_servers_by_day(hop):
    w = hop(max_hops=3)
    assert len(w.joined) == 6 and w.paused == [w.joined[2], w.joined[5]]


def test_joins_the_emptiest_if_asked(world, monkeypatch):
    w, asked = world(), []
    w.game.cfg.server_hop.enabled = w.game.cfg.server_hop.join_empty = True

    def page(order, cursor):
        asked.append(order)
        return [{"id": f"{order}{i}", "playing": 1 if order == "Asc" else 4, "maxPlayers": 6}
                for i in range(20)], "more"
    monkeypatch.setattr(hopping, "fetch_public_servers", page)
    hopping.ServerHopTask().run(w.game)
    assert w.joined[0].startswith("Asc") and set(asked) == {"Asc"}


def test_stays_where_it_is_already_night(world):
    w = world()
    w.game.cfg.server_hop.enabled, w.nights = True, {"0"}
    w.game.control.pause = lambda: w.home.append("paused")
    hopping.ServerHopTask().run(w.game)
    assert w.home == ["paused"] and not w.joined


def test_does_not_run_together_with_another_hop():
    cfg = Config()
    assert not (cfg.mondo_hop.enabled or cfg.server_hop.enabled or cfg.validate())
    cfg.server_hop.enabled = True
    assert not cfg.validate()
    cfg.mondo_hop.enabled = True
    assert cfg.validate()
