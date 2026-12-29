"""Vic Hop: which servers it joins, how it searches the fields, and when a fight is over."""

import numpy as np
import pytest

from bssmacro.config import Config
from bssmacro.core import mobs, pictures, viciousbee, vision
from bssmacro.proving import rounds
from bssmacro.tasks import hopping, vichop, vicpaths

from .conftest import blank_frame, draw_backpack
from .window import H, W, Window

FIELDS = list(vichop.AREAS)


class World(Window):
    """Servers "0" (where we begin), "1", ...; ``nights`` maps those where it's night
    to the field with the bee (None: there is none). It attacks after ``hides``
    seconds in its field, and dies after ``lives`` more."""

    def __init__(self, make_game, monkeypatch, nights, servers=4, hides=5.0, lives=30.0, cfg=None):
        cfg = cfg or Config()
        cfg.vichop.enabled, cfg.vichop.max_servers = True, servers
        cfg.character.hive_bees = 50
        self.nights, self.hides, self.lives = nights, hides, lives
        self.server, self.joined, self.claimed, self.trips = "0", [], [], []
        self.arrived = self.field = self.attacks = None
        self.silent = self.others_kill = self.full = self.kills_us = self.elsewhere = False
        super().__init__(lambda c, frame_fn: make_game(c, frame_fn=frame_fn), cfg)
        game = self.game
        monkeypatch.setattr(hopping, "fetch_public_servers", lambda order, cursor: (
            [{"id": str(n), "playing": 1, "maxPlayers": 6} for n in range(1, servers + 1)], ""))
        monkeypatch.setattr(game, "join_server", self.join)
        monkeypatch.setattr(game, "night", lambda: self.server in self.nights)
        monkeypatch.setattr(game, "ensure_hive", self.claim)
        monkeypatch.setattr(game, "go_to_field", self.go)
        monkeypatch.setattr(viciousbee, "load", lambda: None)

    def join(self, server, seconds):
        self.server, self.arrived, self.attacks = server, None, None
        self.joined.append(server)
        self.game.control.sleep(40)
        return True

    def claim(self):
        self.claimed.append(self.server)
        return not self.full

    def go(self, name, rest=0.0):
        self.game.control.sleep(20)
        self.field, self.arrived = name, self.game.control.now()
        self.trips.append(name)
        return True

    def paint(self, frame):
        if self.arrived is None:
            return
        now = self.game.control.now()
        here = self.field == self.nights.get(self.server)
        if here and self.attacks is None and now - self.arrived >= self.hides:
            self.attacks = now
        if not self.silent and (self.elsewhere or self.attacks is not None):
            pictures.draw(frame, "vicious_found3", 60, 120)
        if self.others_kill:
            pictures.draw(frame, "vicious_dead2", 60, 140)
        if self.attacks is None:
            return
        if now - self.attacks >= self.lives:
            if not self.silent:
                pictures.draw(frame, "vicious_dead2", 60, 140)
        elif here:
            frame[300:330, 800:1000] = mobs.DAMAGE
            frame[300:330, 800:900] = mobs.HEALTH
            if self.kills_us and 3 < now - self.arrived - self.hides < 6 and len(self.trips) == 1:
                pictures.draw(frame, "news_died", W - 200, H - 60)


@pytest.fixture
def world(make_game, monkeypatch):
    return lambda nights, **k: World(make_game, monkeypatch, nights, **k)


def killed(w):
    return w.game.stats.counters["vicious bees"]


class Below(World):
    """The same with shift lock and a detector that sees the bee from below its field."""

    def __init__(self, make_game, monkeypatch, nights, sees=True, **k):
        self.locked, self.allowed, self.below = False, True, []
        super().__init__(make_game, monkeypatch, nights, **k)
        monkeypatch.setattr(self.game, "start_from_hive", lambda: None)
        monkeypatch.setattr(viciousbee, "load", lambda: self)
        self.task, follow = vichop.VicHopTask(), vichop.VicHopTask.follow
        self.sees = sees

        def track(game, steps):
            follow(self.task, game, steps)
            for name, way, _ in vicpaths.LOOKS:
                if steps is way:
                    self.below.append(name)
            for name, way in vicpaths.APPROACH.items():
                if steps is way:
                    self.field, self.arrived = name, game.control.now()
        monkeypatch.setattr(self.task, "follow", track)

    def score(self, frame):
        return 0.9 if self.sees and self.below[-1] == self.nights[self.server] else 0.1

    def pressed(self, key):
        self.locked ^= key == "shift" and self.allowed

    def paint(self, frame):
        super().paint(frame)
        pictures.draw(frame, f"shift_lock_{'on' if self.locked else 'off'}", 15, H - 42)
        vision.draw_cannon_prompt(frame)


@pytest.fixture
def below(make_game, monkeypatch):
    return lambda nights, **k: Below(make_game, monkeypatch, nights, **k)


@pytest.mark.parametrize("field", vicpaths.APPROACH)
def test_sees_the_bee_from_below_and_goes_to_it(below, field):
    w = below({"0": field}, servers=0, hides=0.0)
    w.task.run(w.game)
    assert w.below[-1] == field and not w.trips and killed(w) == 1
    assert not w.locked and not w.game.inp.held


def test_looks_below_five_fields_in_one_walk(below):
    w = below({"0": None}, servers=0)
    start = w.game.control.now()
    w.task.run(w.game)
    w.handle()
    assert w.below == ["pepper", "mountain top", "spider", "cactus", "cactus", "rose"]
    assert not w.trips and not killed(w) and not w.locked
    assert w.game.control.now() - start < 150       # it's night for 155


def test_walks_through_the_field_if_the_bee_does_not_come_out(below):
    w = below({"0": "spider"}, servers=0, hides=5.0)
    w.task.run(w.game)
    assert w.trips == ["spider"] and killed(w) == 1


@pytest.mark.parametrize("field,kills", [("pepper", 1), ("rose", 0)])
def test_a_health_bar_after_seeing_the_bee_counts_only_where_no_other_mob_comes(
        below, monkeypatch, field, kills):
    monkeypatch.setattr(mobs, "is_mobs", lambda frame, bar: True)
    w = below({"0": field}, servers=0, hides=0.0)
    w.silent = True                     # no sign in the chat
    w.task.run(w.game)
    assert killed(w) == kills


def test_searches_as_natro_does_without_shift_lock_or_a_detector(below, monkeypatch):
    w = below({"0": None}, servers=0)
    w.allowed = False
    w.task.run(w.game)
    assert w.trips == FIELDS and not w.below
    w = below({"0": None}, servers=0)
    monkeypatch.setattr(viciousbee, "load", lambda: None)
    w.task.run(w.game)
    assert w.trips == FIELDS and not w.below
    w = below({"0": None}, servers=0)
    w.game.cfg.character.hive_bees = 30     # no way through the gate
    w.task.run(w.game)
    assert w.trips == FIELDS[1:] and not w.below


def test_shift_lock_is_let_go_when_the_macro_is_stopped(below, monkeypatch):
    w = below({"0": None}, servers=0)

    def stop(*a):
        raise KeyboardInterrupt
    monkeypatch.setattr(w.task, "look_below", stop)
    with pytest.raises(KeyboardInterrupt):
        w.task.run(w.game)
    w.handle()
    assert not w.locked


def test_takes_only_the_detector_it_knows(tmp_path, monkeypatch):
    import io
    monkeypatch.setattr(viciousbee.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"other"))
    with pytest.raises(OSError):
        viciousbee.fetch(tmp_path / "m.onnx")
    monkeypatch.setattr(viciousbee, "MODEL", tmp_path / "m.onnx")
    assert viciousbee.load() is None and not list(tmp_path.iterdir())


def test_gets_the_detector_before_the_first_server(below, monkeypatch):
    w, order = below({"0": None}, servers=0), []
    monkeypatch.setattr(viciousbee, "load", lambda: order.append("detector") or w)
    monkeypatch.setattr(w.game, "night", lambda: order.append("night"))
    w.task.run(w.game)
    assert order == ["detector", "night"]
    w.game.cfg.character.hive_bees = 30     # no use for it without a way through the gate
    w.task.run(w.game)
    assert order == ["detector", "night", "night"]


def test_drops_the_old_download_switch_quietly(caplog):
    Config.from_dict({"vichop": {"download_detector": False}})
    assert not caplog.records


def test_leaves_servers_where_it_is_day_without_claiming_a_hive(world):
    w = world({"3": "rose"})
    vichop.VicHopTask().run(w.game)
    assert sorted(w.joined[:4]) == ["1", "2", "3", "4"]         # each of them once
    assert w.claimed[0] == "3" and killed(w) == 1
    assert w.trips == ["pepper", "mountain top", "rose"]        # and no further


def test_finds_servers_with_room_in_the_middle_of_the_list(world, monkeypatch):
    # From the fullest: 3 pages of 5 players, then 4, ...; from the emptiest: 10 pages of 1.
    asked = []

    def page(order, cursor):
        n = int(cursor or 0)
        asked.append((order, n))
        playing = 1 if order == "Asc" else 5 if n < 3 else 4
        return [{"id": f"{order}{n}.{i}", "playing": playing, "maxPlayers": 6} for i in range(100)], str(n + 1)
    w, task = world({}, servers=8), vichop.VicHopTask()
    monkeypatch.setattr(hopping, "fetch_public_servers", page)
    task.run(w.game)
    assert len(w.joined) >= 8 and all(s.startswith("Desc") and int(s[4:].split(".")[0]) >= 3 for s in w.joined)
    found = asked.index(("Desc", 3)) + 1
    assert found <= hopping.PAGES
    assert asked[found:] == [("Desc", 4 + i) for i in range(len(asked) - found)] != []


def test_looks_first_on_the_server_it_is_on(world):
    w = world({"0": "pepper"}, servers=1)
    vichop.VicHopTask().run(w.game)
    assert w.trips == ["pepper"] and killed(w) == 1


def test_searches_all_fields_we_can_get_into(world):
    w = world({"0": None}, servers=0)
    vichop.VicHopTask().run(w.game)
    assert w.trips == FIELDS and not killed(w)
    w.trips.clear()
    w.game.cfg.character.hive_bees = 20
    w.game.cfg.vichop.fields = ["pepper", "cactus", "clover"]
    vichop.VicHopTask().run(w.game)
    assert w.trips == ["cactus", "clover"]


def test_next_server_when_someone_else_killed_it_or_no_hive_is_free(world):
    w = world({"0": None}, servers=0)
    w.others_kill = True
    vichop.VicHopTask().run(w.game)
    assert w.trips == ["pepper"] and not killed(w)
    w = world({"1": "pepper", "2": "pepper"}, servers=2)
    w.full = True
    vichop.VicHopTask().run(w.game)
    assert not w.trips and sorted(w.joined[:2]) == ["1", "2"]


def test_a_server_that_doesnt_let_us_in_still_costs_our_hive(world, monkeypatch):
    """It went on without one, and every trip after that ended nowhere."""
    w = world({}, servers=1)
    monkeypatch.setattr(hopping, "fetch_public_servers", lambda order, cursor: (
        [{"id": str(n), "playing": 1, "maxPlayers": 6} for n in (1, 2)], ""))
    tries = []
    monkeypatch.setattr(w.game, "join_server", lambda server, seconds: (
        tries.append(server), len(tries) > 1 and w.join(server, seconds))[1])
    vichop.VicHopTask().run(w.game)
    assert len(tries) == 2 and w.claimed == [tries[1]]


def test_goes_back_in_after_dying(world):
    w = world({"0": "pepper"}, servers=0, lives=60)
    w.kills_us = True
    vichop.VicHopTask().run(w.game)
    assert w.trips == ["pepper", "pepper"] and killed(w) == 1


def test_a_bee_that_attacks_in_another_field_is_looked_for_there(world):
    w = world({"0": "cactus"}, servers=0, hides=0.0)
    w.elsewhere = True                  # the chat's sign shows from the first field on
    vichop.VicHopTask().run(w.game)
    assert w.trips == ["pepper", "mountain top", "rose", "cactus"] and killed(w) == 1


@pytest.mark.parametrize("field,kills", [("pepper", 1), ("cactus", 0), ("spider", 0)])
def test_without_the_chat_it_goes_by_the_health_bar_where_only_the_bee_has_one(world, monkeypatch, field, kills):
    monkeypatch.setattr(mobs, "is_mobs", lambda frame, bar: True)
    w = world({"0": field}, servers=0)
    w.silent = True
    vichop.VicHopTask().run(w.game)
    assert w.trips[-1] == (field if kills else FIELDS[-1]) and killed(w) == kills


def test_gives_up_when_the_night_is_over(world):
    w = world({"0": "pepper"}, servers=0, lives=1e9)
    start = w.game.control.now()
    vichop.VicHopTask().run(w.game)
    assert w.trips == ["pepper"] and not killed(w)
    assert w.game.control.now() - start < vichop.NIGHT_SECONDS + 20


def test_goes_again_after_a_while_and_ends_with_a_hive(world, clock):
    w, task = world({}, servers=2), vichop.VicHopTask()
    assert task.due(w.game)
    task.run(w.game)
    assert w.claimed == [w.server]
    assert not task.due(w.game)
    clock.t += w.game.cfg.vichop.every_minutes * 60 + 1
    assert task.due(w.game)
    w.game.cfg.reconnect.private_server_link = "https://x?privateServerLinkCode=abc"
    back = []
    w.game.rejoin = lambda: back.append(1)
    task.run(w.game)
    assert back


def test_the_list_of_servers_can_fail(world, monkeypatch):
    w = world({}, servers=2)

    def refuse(order, cursor):
        raise OSError("429")
    monkeypatch.setattr(hopping, "fetch_public_servers", refuse)
    vichop.VicHopTask().run(w.game)
    assert not w.joined and w.game.stats.counters["vic hop (failed)"] == 1


def test_the_search_covers_what_natro_walks():
    walk = vichop.search_path(vichop.AREAS["rose"])
    bits = vichop.pieces(walk)
    assert max(tiles for _, tiles in bits) <= vichop.LOOK_TILES
    for key in "wasd":
        assert sum(t for k, t in bits if k == key) == pytest.approx(sum(t for k, t in walk if k == key))


def test_the_chat_is_read_in_the_upper_corners_only():
    for x, y, says in ((60, 120, "found"), (W - 300, 200, "found"), (W // 2, 120, None), (60, 600, None)):
        frame = pictures.draw(blank_frame(W, H), "vicious_found2", x, y)
        assert vichop.chat_says(frame) == says
    pictures.draw(frame := pictures.draw(blank_frame(W, H), "vicious_found2", 60, 120),
                  "vicious_dead3", 60, 140)
    assert vichop.chat_says(frame) == "dead"


def test_night_shows_in_the_ground():
    day, night = blank_frame(W, H), blank_frame(W, H)
    day[400:] = (57, 155, 71)               # grass at the hives by day and by night (live)
    night[400:] = (23, 72, 31)
    assert vision.night_ground(night) and not vision.night_ground(day)


@pytest.fixture
def hopper(make_game, monkeypatch, clock):
    """A game whose window shows ``show(seconds since the last link, closed before it)``."""
    def make(show, window=True):
        game = make_game(Config(), frame_fn=lambda: {
            "game": draw_backpack(blank_frame(), 0),
            "loading": np.full((H, W, 3), vision.LOADING_BLUE, np.uint8),
            "error": np.full((H, W, 3), 57, np.uint8),
            "minimized": np.zeros((0, 0, 3), np.uint8),
        }[show(clock.t - game.opened[-1][0], game.opened[-1][1]) if game.opened else "game"])
        game.opened, game.closed = [], False
        monkeypatch.setattr(game, "close_roblox", lambda: setattr(game, "closed", True))

        def launch(url):
            game.opened.append((clock.t, game.closed))
            assert "gameInstanceId=" in url
            game.closed = False
        monkeypatch.setattr(game, "launch_url", launch)
        monkeypatch.setattr(game.screen, "locate", lambda: window)
        return game
    return make


def test_switches_server_without_closing_roblox(hopper, clock):
    game = hopper(lambda t, closed: "game" if t < 1 or t > 4 else "loading")
    start = clock.t
    assert game.join_server("abc", 30)
    assert [closed for _, closed in game.opened] == [False] and clock.t - start < 5


def test_closes_roblox_when_it_does_not_take_the_link(hopper):
    game = hopper(lambda t, closed: "game" if not closed or t > 4 else "loading")
    assert game.join_server("abc", 30) and game.join_server("def", 30)
    # Tried once the quick way, and never again.
    assert [closed for _, closed in game.opened] == [False, True, True]


def keeper(grab):
    """As a live try keeps its film."""
    screen = type("Screen", (), {"grab": staticmethod(grab)})()
    rounds.Film().watch(screen)
    return screen.grab


@pytest.mark.parametrize("screen", ["loading", "error", "minimized"])
def test_gives_up_on_a_server_that_does_not_load(hopper, clock, screen):
    game, start = hopper(lambda t, closed: screen), clock.t
    game.screen.grab = keeper(game.screen.grab)
    assert not game.join_server("abc", 30) and clock.t - start < 38
    assert not game.join_server("def", 30) and game.opened[-1][1]   # not in a game: closed first


def test_a_server_that_opens_no_window_costs_little(hopper, clock):
    game, start = hopper(lambda t, closed: "error", window=False), clock.t
    game._switches = False
    assert not game.join_server("abc", 30) and clock.t - start < 32


@pytest.mark.parametrize("colour,night", [((57, 155, 71), False), ((23, 72, 31), True), ((60, 60, 60), False)])
def test_day_is_seen_at_once_and_night_by_the_ground(make_game, clock, colour, night):
    game, start = make_game(Config(), frame_fn=lambda: np.full((H, W, 3), colour, np.uint8)), clock.t
    assert game.night() is night
    assert night or colour[1] < 100 or clock.t == start


def test_can_be_tried_by_itself():
    cfg, timers = rounds.stops_config(Config(), ["vic hop"])
    assert cfg.vichop.enabled and timers == {"vic hop": "vic hop"}
    assert vichop.VicHopTask.name == "vic hop"
