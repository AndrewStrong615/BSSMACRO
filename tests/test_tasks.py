import contextlib
import sys
import time
import types
from functools import partial

import numpy as np
import pytest

from bssmacro import constants
from bssmacro.__main__ import main, required_routes
from bssmacro.config import Config, FieldSlot, HotbarSlot
from bssmacro.core.control import Control
from bssmacro.core.routes import Route
from bssmacro.engine import Engine
from bssmacro.game import choose_server, private_link_code, roblox_command
from bssmacro.scheduler import Scheduler
from bssmacro.tasks.base import Task
from bssmacro.tasks.collect import DispenserTask
from bssmacro.tasks.gather import GatherTask, GatherTrip, LeaveField
from bssmacro.tasks.system import convert_due
from bssmacro.webhook import Webhook

from .conftest import blank_frame, draw_backpack
from .window import Stop


def save_route(game, name, steps=None):
    Route(name=name, steps=steps or [{"walk": [0, 5]}]).save(game.routes.directory)


# ---------------------------------------------------------------- convert
@pytest.mark.parametrize("pct,minutes,expected", [
    (85, 1, True),     # over max backpack
    (50, 10, False),   # nothing due yet
    (50, 31, True),    # max minutes passed and above min backpack
    (10, 31, False),   # max minutes passed but bag nearly empty
    (None, 10, False), # meter unreadable: time only
    (None, 31, True),
])
def test_convert_rules(make_game, pct, minutes, expected):
    game = make_game()
    game.cfg.convert.max_backpack = 80
    assert convert_due(game, pct, minutes) is expected


def test_convert_min_minutes_blocks_time_rule(make_game):
    game = make_game()
    game.cfg.convert.min_minutes = 40
    assert not convert_due(game, 50, 35)
    assert convert_due(game, 95, 1)  # a full bag still converts


# ----------------------------------------------------------------- gather
def test_gather_leaves_on_full_backpack_and_converts(make_game, clock):
    level = {"pct": 20}

    def frame():
        level["pct"] = min(100, level["pct"] + 3)
        return draw_backpack(blank_frame(), level["pct"])

    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="pine tree", max_backpack=90,
                                   gather_minutes=30)]
    cfg.convert.max_backpack = 95
    cfg.convert.balloon_wait = 0
    cfg.convert.convert_timeout = 5
    game = make_game(cfg, frame)
    save_route(game, "hive_to_pine tree")
    GatherTask().run(game)
    assert game.stats.counters["gather trips"] == 1
    assert game.stats.counters["conversions"] == 1
    assert game.stats.field_seconds["pine tree"] > 0
    assert not game.inp.held and not game.inp.mouse_held
    assert ("mouse", True) in game.inp.events  # dipper held while gathering


def test_gather_leaves_on_time_limit(make_game):
    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="rose", gather_minutes=0.5,
                                   max_backpack=100)]
    cfg.convert.max_backpack = 100
    cfg.convert.max_minutes = 0
    cfg.convert.balloon_wait = 0
    cfg.convert.convert_timeout = 2
    cfg.gather.stuck_timeout = 10_000
    game = make_game(cfg)
    save_route(game, "hive_to_rose")
    start = game.control.now()
    GatherTask().run(game)
    assert game.control.now() - start >= 29.9


def test_gather_without_route_does_not_spin(make_game, clock):
    game = make_game()
    t0 = clock.t
    GatherTask().run(game)
    assert clock.t - t0 >= 4.99
    assert game.stats.counters["missing routes"] == 1


def test_field_rotation(make_game):
    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="rose"), FieldSlot(name="pepper")]
    task = GatherTask()
    game = make_game(cfg)
    assert [task.next_slot(game).name for _ in range(3)] == ["rose", "pepper", "rose"]


# -------------------------------------------------------------- scheduler
class Probe(Task):
    def __init__(self, name, priority, due=True, interrupts=False):
        self.name, self.priority, self._due = name, priority, due
        self.interrupts_gather = interrupts
        self.runs = 0

    def due(self, game):
        return self._due

    def run(self, game):
        self.runs += 1


def test_scheduler_runs_highest_priority_due(make_game):
    game = make_game()
    low, high, idle = Probe("low", 90), Probe("high", 10), Probe("idle", 1, due=False)
    sched = Scheduler(game, [low, high, idle])
    assert sched.step() is high
    high._due = False
    assert sched.step() is low


def test_scheduler_gather_interrupt(make_game):
    game = make_game()
    boost = Probe("boost", 20, due=False, interrupts=True)
    Scheduler(game, [boost])
    assert game.interrupt_check() is False
    boost._due = True
    assert game.interrupt_check() is True


def test_dispenser_task_cooldown(make_game, clock):
    game = Stop(make_game).game
    task = DispenserTask("wealth clock")
    assert not task.enabled(game)            # no route yet
    save_route(game, "dispenser_wealth clock")
    game.routes.reload()
    assert task.enabled(game) and task.due(game)
    task.run(game)
    assert game.stats.counters["dispenser wealth clock"] == 1
    assert not task.due(game)
    clock.t += 3601
    assert task.due(game)


def test_honeystorm_summons_sweeps_and_waits_four_hours(make_game, clock):
    from bssmacro.tasks.collect import ExtraTask

    cfg = Config()
    cfg.collect.extras["honeystorm"] = True
    cfg.character.move_method = "walk"     # no cannon on a blank screen
    cfg.collect.honeystorm_seconds = 10
    game = Stop(partial(make_game, builtin_routes=True), cfg).game
    task = ExtraTask("honeystorm")
    assert task.enabled(game) and task.due(game)
    t0 = clock.t
    task.run(game)
    assert "e" in game.inp.pressed_keys()
    assert clock.t - t0 >= 10                       # swept for the set time
    assert game.stats.counters["collect honeystorm"] == 1
    assert not task.due(game)
    clock.t += 4 * 3600 + 1
    assert task.due(game)


# ----------------------------------------------------------------- engine
def test_engine_starts_and_stops_cleanly(make_game):
    cfg = Config()
    cfg.reconnect.enabled = False
    games = []

    def factory(c, control):
        g = make_game(c)
        # Real-time control so the thread runs; tiny waits keep it fast.
        g.control = control
        g.mover.control = control
        g.reset_wait = 0.01
        games.append(g)
        return g

    engine = Engine(cfg, game_factory=factory)
    engine.control = Control()
    engine.start()
    time.sleep(0.5)
    assert engine.running
    engine.pause()
    assert engine.control.paused
    engine.pause()
    engine.stop()
    assert not engine.running
    assert not games[0].inp.held


def test_any_thread_that_dies_lets_go_of_the_keys(make_game):
    import threading

    cfg = Config()
    cfg.reconnect.enabled = False
    games = []

    def factory(c, control):
        g = make_game(c)
        g.control = control
        g.mover.control = control
        g.reset_wait = 0.01
        games.append(g)
        return g

    engine = Engine(cfg, game_factory=factory)
    engine.control = Control()
    before = threading.excepthook
    try:
        engine.start()
        time.sleep(0.3)
        games[0].inp.keys_down(["w"])
        assert games[0].inp.held

        def die():
            raise OSError(28, "No space left on device")

        t = threading.Thread(target=die)
        t.start()
        t.join()
        assert not games[0].inp.held
    finally:
        engine.stop()
        threading.excepthook = before


def test_engine_refuses_bad_config():
    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="nowhere")]
    with pytest.raises(ValueError):
        Engine(cfg, dry_run=True).start()


# ------------------------------------------------------------------- misc
@pytest.fixture
def registry(monkeypatch):
    """A Windows registry that only knows what to run for a roblox: link."""
    known = {}

    def open_key(root, path):
        if (root, path) not in known:
            raise FileNotFoundError(path)
        return contextlib.nullcontext(known[root, path])
    monkeypatch.setitem(sys.modules, "winreg", types.SimpleNamespace(
        HKEY_CLASSES_ROOT="HKCR", OpenKey=open_key, QueryValueEx=lambda key, name: (key, 1)))
    return lambda command: known.update({("HKCR", r"roblox\shell\open\command"): command})


@pytest.mark.parametrize("command,expected", [
    (r'"C:\Some One\RobloxPlayerBeta.exe" %1', [r"C:\Some One\RobloxPlayerBeta.exe", "roblox://x"]),
    (r'"C:\R\Launcher.exe" -player "%1"', [r"C:\R\Launcher.exe", "-player", "roblox://x"]),
    (r"C:\R\RobloxPlayerBeta.exe", [r"C:\R\RobloxPlayerBeta.exe", "roblox://x"]),
    ("", None),
])
def test_roblox_is_started_as_the_registry_says(registry, command, expected):
    assert roblox_command("roblox://x") is None
    registry(command)
    assert roblox_command("roblox://x") == expected


def test_rejoining_on_windows_doesnt_ask_which_app(registry, make_game, monkeypatch):
    # Live (Dec 24) two programs were registered for the link: Windows asked which
    # one to use, and "Roblox did not open".
    from bssmacro import game as module

    game, ran, asked = make_game(), [], []
    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module.os, "startfile", asked.append, raising=False)
    monkeypatch.setattr(module.subprocess, "Popen", ran.append)
    game.launch_url("roblox://x")
    assert (ran, asked) == ([], ["roblox://x"])         # nothing registered: as before
    registry(r'"C:\R\RobloxPlayerBeta.exe" %1')
    game.launch_url("roblox://y")
    assert (ran, asked) == ([[r"C:\R\RobloxPlayerBeta.exe", "roblox://y"]], ["roblox://x"])


def test_private_link_code():
    link = "https://www.roblox.com/games/1537690962?privateServerLinkCode=abc-123"
    assert private_link_code(link) == "abc-123"
    assert private_link_code("") is None
    # What Roblox's own Share button gives now, and the one kind of it that is a server.
    assert private_link_code("https://www.roblox.com/share?code=0a1b2c&type=Server") == "0a1b2c"
    assert private_link_code("https://www.roblox.com/share-links?type=Server&code=0a1b2c") == "0a1b2c"
    assert private_link_code("https://www.roblox.com/share?code=0a1b2c&type=ExperienceDetails") is None


def test_a_private_server_is_joined_by_either_kind_of_link(make_game):
    game = make_game()
    for link, opened in (("https://www.roblox.com/games/1?privateServerLinkCode=abc", f"roblox://placeID={constants.PLACE_ID}&linkCode=abc"),
                         ("https://www.roblox.com/share?code=abc&type=Server",
                          "roblox://navigation/share_links?code=abc&type=Server"),   # as Natro opens it
                         ("", f"roblox://placeID={constants.PLACE_ID}")):
        game.cfg.reconnect.private_server_link = link
        assert game.join_url() == opened and not game.cfg.validate()
        assert bool(game.server()) == bool(link)


def test_a_link_that_leads_nowhere_is_said_before_starting(make_game):
    cfg = Config()
    cfg.reconnect.private_server_link = "https://www.roblox.com/games/1537690962"
    assert len(cfg.validate()) == 1 and "private server link" in cfg.validate()[0]


def test_choose_server_skips_full_and_visited():
    servers = [{"id": "a", "playing": 6, "maxPlayers": 6},
               {"id": "b", "playing": 2, "maxPlayers": 6},
               {"id": "c", "playing": 1, "maxPlayers": 6}]
    assert choose_server(servers, {"c"}) == "b"
    assert choose_server(servers, {"b", "c"}) is None


def test_choose_server_takes_the_emptiest_if_asked():
    servers = [{"id": n, "playing": p, "maxPlayers": 6} for n, p in (("a", 4), ("b", 1), ("c", 2))]
    assert choose_server(servers, set(), empty=True) == "b"
    assert choose_server(servers, {"b"}, empty=True) == "c"
    assert choose_server(servers, {"a", "b", "c"}, empty=True) is None


def test_choose_server_wants_two_free_spots_and_some_players():
    servers = [{"id": str(n), "playing": n, "maxPlayers": 6} for n in range(1, 7)]
    assert {choose_server(servers, set()) for _ in range(50)} == {"3", "4"}
    assert choose_server(servers, {"3", "4"}) == "2"
    assert choose_server(servers[4:], set()) is None        # one spot left, or none


def test_webhook_payload():
    hook = Webhook("https://discord.com/api/webhooks/x", ping_user_id="42")
    p = hook.build_payload("Hi", "body", "good", has_image=True, ping=True)
    assert p["content"] == "<@42>"
    assert p["embeds"][0]["image"]["url"] == "attachment://screen.jpg"
    assert not Webhook("").enabled


def test_required_routes_lists_everything():
    cfg = Config()
    cfg.collect.bug_runs["ladybug"] = True
    names = required_routes(cfg)
    assert "hive_to_pine tree" in names
    assert "dispenser_wealth clock" in names
    assert "hive_to_strawberry" in names
    assert len(names) == len(set(names))


def test_cli_init_and_check(tmp_path, capsys):
    preset = tmp_path / "p.yaml"
    assert main(["--preset", str(preset), "init"]) == 0
    assert main(["--preset", str(preset), "check"]) == 0
    assert "looks good" in capsys.readouterr().out


def test_reset_brings_roblox_to_front_first(make_game):
    game = make_game()
    state = {"front": False, "activated": 0}
    game.screen.is_foreground = lambda: state["front"]

    def activate():
        state["activated"] += 1
        state["front"] = True
        return True
    game.screen.activate = activate
    game.reset_character()
    assert state["activated"] == 1
    kinds = [e[0] for e in game.inp.events]
    # A click into the window comes before the first key press.
    assert kinds.index("mouse") < kinds.index("key")
    assert game.inp.pressed_keys()[:3] == ["esc", "r", "enter"]


def test_focus_reports_missing_roblox(make_game):
    game = make_game()
    game.screen.is_foreground = lambda: False
    game.screen.locate = lambda: False
    assert game.focus_roblox() is False


def test_convert_task_ignores_unreadable_meter(make_game):
    from bssmacro.tasks.system import ConvertTask

    game = make_game(frame_fn=lambda: blank_frame(value=120))
    assert game.backpack() is None
    assert ConvertTask().due(game) is False


def test_convert_gives_up_when_backpack_is_stuck(make_game, clock):
    cfg = Config()
    cfg.convert.balloon_wait = 0
    game = make_game(cfg, frame_fn=lambda: draw_backpack(blank_frame(), 85))
    game.at_hive = True
    t0 = clock.t
    game.convert()
    assert clock.t - t0 < 40                 # not the full 300 s timeout
    assert game.inp.pressed_keys().count("e") == 2


def _counter_frame(n, digits_move):
    f = draw_backpack(blank_frame(), 2)
    if digits_move:
        h, w = f.shape[:2]
        x = w // 2 + int(w * 0.02) + (n % 10) * 4
        f[int(h * 0.02):int(h * 0.035), x:x + 3] = 255   # a "digit" that moves
    return f


@pytest.mark.parametrize("digits_move,leaves", [(True, False), (False, True)])
def test_gather_stall_follows_the_pollen_digits(make_game, digits_move, leaves):
    from bssmacro.tasks.gather import GatherTrip, LeaveField
    count = {"n": 0}

    def frame():
        count["n"] += 1
        return _counter_frame(count["n"], digits_move)
    cfg = Config()
    cfg.gather.stuck_timeout = 30
    game = make_game(cfg, frame_fn=frame)
    trip = GatherTrip(game, FieldSlot(name="rose", gather_minutes=10, max_backpack=100))
    left = None
    for _ in range(40):                 # 80 s of checks; the meter never moves
        game.control.sleep(2.0)
        try:
            trip.check()
        except LeaveField as e:
            left = e.reason
            break
    assert (left == "backpack stopped changing (lost?)") is leaves


def _counter_text(frame):
    h, w = frame.shape[:2]
    frame[int(h * 0.02):int(h * 0.035), w // 2 + int(w * 0.03):w // 2 + int(w * 0.06)] = 255
    return frame


def test_only_a_test_round_looks_whether_we_are_in_the_field(make_game):
    game = make_game(Config(), frame_fn=lambda: _counter_text(blank_frame()))
    save_route(game, "hive_to_rose")
    resets = []
    game.reset_character = lambda *a, **k: resets.append(1)
    assert game.go_to_field("rose") and game.current_field == "rose" and len(resets) == 1
    game.check_arrival, game.current_field = True, None
    assert not game.go_to_field("rose")
    assert len(resets) == 3          # before each trip, and after the miss
    assert game.current_field is None
    assert not game.inp.held and not game.inp.mouse_held


def test_go_to_field_trusts_the_route_without_a_counter(make_game):
    game = make_game(Config())
    save_route(game, "hive_to_rose")
    assert game.go_to_field("rose")
    assert game.current_field == "rose"


def test_ai_gather_takes_good_tokens_and_skips_junk(make_game, monkeypatch):
    from bssmacro.core.tokens import Token
    from bssmacro.tasks import gather
    from bssmacro.tasks.gather import GatherTask, GatherTrip, LeaveField

    class Fake:
        calls = 0

        def detect(self, frame):
            Fake.calls += 1
            h, w = frame.shape[:2]
            # A blue boost 6 studs ahead every 5th look, junk otherwise.
            if Fake.calls % 5 == 0:
                return [Token(w // 2, int(h * 0.55 - 6 / 0.06), 10, "blue boost")]
            return [Token(w // 2 + 40, h // 2, 10, "generic")]
    monkeypatch.setattr(gather, "create_detector", lambda *a: Fake())
    cfg = Config()
    cfg.ai.hive_color = "white"     # a blue hive wants the tokens without a name
    game = make_game(cfg)
    slot = FieldSlot(name="pine tree", gather_minutes=1, max_backpack=100)
    trip = GatherTrip(game, slot)
    with pytest.raises(LeaveField):
        GatherTask()._ai_gather(game, slot, trip)
    assert game.stats.counters["tokens: blue boost"] >= 1
    assert "tokens: generic" not in game.stats.counters       # below min_priority
    assert not game.inp.held


def test_ai_gather_without_a_model_never_detours(make_game, monkeypatch):
    from bssmacro.core.tokens import CircleTokenDetector, Token
    from bssmacro.tasks import gather
    from bssmacro.tasks.gather import GatherTask, GatherTrip, LeaveField

    class Circles(CircleTokenDetector):
        def detect(self, frame):      # "sees" a blue boost everywhere
            h, w = frame.shape[:2]
            return [Token(w // 2, int(h * 0.55 - 100), 10, "blue boost")]
    monkeypatch.setattr(gather, "create_detector", lambda *a: Circles("blue"))
    game = make_game()
    slot = FieldSlot(name="pine tree", gather_minutes=1, max_backpack=100)
    with pytest.raises(LeaveField):
        GatherTask()._ai_gather(game, slot, GatherTrip(game, slot))
    assert "tokens: blue boost" not in game.stats.counters
    # Opting in hunts again, but at most hop_max_per_minute.
    game = make_game()
    game.cfg.ai.circle_detours = True
    with pytest.raises(LeaveField):
        GatherTask()._ai_gather(game, slot, GatherTrip(game, slot))
    # (the trip runs a little over its minute, so allow a second minute's worth)
    assert 1 <= game.stats.counters["tokens: blue boost"] <= 2 * game.cfg.ai.hop_max_per_minute


def test_resume_presses_held_keys_again():
    from bssmacro.core.input import FakeInput

    inp = FakeInput()
    inp.keys_down(["w", "d"])
    inp.suspend()
    assert not inp.held
    inp.restore()
    assert inp.held == {"w", "d"}
    inp.release_all()
    inp.restore()                         # nothing remembered after a stop
    assert not inp.held


def test_what_the_walk_does_as_a_pause_begins_or_ends_waits_for_the_end_of_it():
    from bssmacro.core.input import FakeInput

    inp = FakeInput()
    inp.keys_down(["w", "d"])
    inp.suspend()
    before = len(inp.events)
    inp.key_up("d")                       # the walk was just about to turn
    inp.key_down("a")
    inp.mouse_down()
    assert not inp.held and not inp.mouse_held and len(inp.events) == before
    inp.press("e")                        # a tap holds nothing down, and nobody would repeat it
    assert inp.events[before:] == [("key", "e", True), ("key", "e", False)]
    inp.suspend()                         # paused twice: what's remembered stays
    inp.restore()
    assert inp.held == {"w", "a"} and inp.mouse_held
    inp.suspend()
    inp.release_all()                     # and what lets go of all of it still pauses
    inp.key_down("s")
    assert not inp.held
    inp.restore()
    assert inp.held == {"s"} and not inp.mouse_held


def test_gather_trip_tilts_and_levels_the_camera(make_game):
    from bssmacro.config import FieldSlot
    from bssmacro.tasks.gather import GatherTask

    game = make_game()
    game.cfg.ai.camera_tilt = 2
    game.cfg.ai.overview = False
    game.cfg.gather.fields = [FieldSlot(name="pine tree", gather_minutes=0.01)]
    game.go_to_field = lambda name, **_k: True
    game.return_to_hive = lambda method: None
    game.convert = lambda **_: None
    GatherTask().run(game)
    keys = game.inp.pressed_keys()
    # PageUp looks down from above; PageDown levels the camera again.
    assert keys.count("pageup") == 2 and keys.count("pagedown") == 2
    assert keys.index("pageup") < keys.index("pagedown")


def _saturator_frame(x, y, w=1280, h=720):
    import numpy as np

    from bssmacro.core.vision import SATURATOR_RGB

    f = np.full((h, w, 3), 90, dtype=np.uint8)
    f[y - 15:y + 15, x - 15:x + 15] = SATURATOR_RGB
    return f


def test_find_saturator_picks_the_big_blob():
    import numpy as np

    from bssmacro.core import vision

    f = _saturator_frame(800, 400)
    f[300:302, 200:202] = vision.SATURATOR_RGB  # a speck from a bubble
    assert vision.find_saturator(f) == (799, 399) or vision.find_saturator(f) == (800, 400)
    assert vision.find_saturator(np.full((720, 1280, 3), 90, np.uint8)) is None


def test_correct_drift_walks_toward_the_saturator(make_game, clock):
    from bssmacro.tasks.gather import correct_drift

    # The saturator starts up and to the left of where we placed it and
    # comes back to the anchor as we walk W + A.
    pos = {"x": 500, "y": 300}

    def frame():
        held = game.inp.held
        if "a" in held:
            pos["x"] += 20
        if "w" in held:
            pos["y"] += 20
        return _saturator_frame(min(pos["x"], 640), min(pos["y"], 400))

    game = make_game(frame_fn=frame)
    import bssmacro.tasks.gather as gather_mod

    gather_mod.PLAYER_ANCHOR = (640 / 1280, 400 / 720)
    game.mover.x, game.mover.z = 7.0, -3.0
    assert correct_drift(game)
    assert game.mover.offset == (0.0, 0.0)
    assert {"a", "w"} <= set(game.inp.pressed_keys())
    assert not game.inp.held


def test_correct_drift_stops_when_the_target_moves_with_us(make_game, clock):
    import bssmacro.tasks.gather as gather_mod

    # Something neon blue that stays at the same spot on screen however we
    # walk is not the saturator: stop quickly instead of walking away.
    game = make_game(frame_fn=lambda: _saturator_frame(300, 200))
    gather_mod.PLAYER_ANCHOR = (0.5, 0.55)
    t0 = clock.t
    assert not gather_mod.correct_drift(game)
    assert clock.t - t0 < 0.6
    assert not game.inp.held


def test_convert_keeps_going_while_the_digits_count_down(make_game, clock):
    """A big bag stays in the 100% colour for a while; moving digits are progress."""
    cfg = Config()
    cfg.convert.balloon_wait = 0
    count = {"n": 0}

    def frame():
        count["n"] += 1
        f = draw_backpack(blank_frame(), 100 if count["n"] < 30 else 0)
        h, w = f.shape[:2]
        x = w // 2 + int(w * 0.02) + (count["n"] % 10) * 4
        f[int(h * 0.02):int(h * 0.035), x:x + 3] = 255
        return f

    game = make_game(cfg, frame_fn=frame)
    game.at_hive = True
    game.convert()
    assert game.inp.pressed_keys().count("e") == 1      # no "stuck" retry
    assert count["n"] >= 30                             # ran until the bag emptied


@pytest.mark.parametrize("honey_at, waited", [
    (lambda t: 1000 + 10 * min(int(t), 8), (12, 15)),   # comes in for 8 s, as live
    (lambda t: 1000, (5, 7)),                           # nothing left when the wait starts
    (lambda t: 1000 if t < 4 else 2000, (9, 11)),       # a slow start
    (lambda t: 1000 + int(t), (20, 21)),                # a big balloon: to the limit
    (lambda t: None, (20, 21)),                         # can't be read: as long as before
])
def test_wait_at_the_hive_ends_with_the_honey(make_game, clock, monkeypatch, honey_at, waited):
    from bssmacro.core import honey

    game = make_game()
    start = clock.t
    monkeypatch.setattr(honey, "honey_total", lambda frame: honey_at(clock.t - start))
    game._convert_balloon(20)
    assert waited[0] <= clock.t - start <= waited[1]


def _at_the_hive(says=None, message=False):
    """The hive while converting: ``says`` "e" (an E is offered) or "empty"."""
    from bssmacro.core import messages, pictures, vision

    frame = blank_frame(2560, 1529)
    if says == "e":
        rgb, on = pictures.load("e_button")
        frame[70:70 + rgb.shape[0], 1120:1120 + rgb.shape[1]][on] = rgb[on]
    elif says == "empty":
        vision.draw_hive_prompt(frame, claim=False, collect=True)
    if message:
        rgb, _ = pictures.load("hiveballoon")
        frame[1300:1321, 2200:2500] = messages.BLUE
        frame[1303:1303 + rgb.shape[0], 2350:2350 + rgb.shape[1]] = rgb
    return frame


@pytest.mark.parametrize("honey_until, look, waited, presses", [
    # a blue hive's balloon takes minutes, and its honey can stop for a while
    (999, lambda t: _at_the_hive("e", message=t >= 200), (200, 202), 0),
    (150, lambda t: _at_the_hive("e" if t < 158 else "empty"), (158, 161), 0),
    # it stopped making honey: E once more, then don't stand here for ever
    (60, lambda t: _at_the_hive("e"), (88, 92), 1),
    # no balloon: the pad says so
    (3, lambda t: _at_the_hive("empty"), (4, 7), 0),
])
def test_stays_until_the_balloon_is_done(make_game, clock, monkeypatch, honey_until, look, waited, presses):
    from bssmacro.core import honey

    start = clock.t
    game = make_game(frame_fn=lambda: look(clock.t - start))
    monkeypatch.setattr(honey, "honey_total", lambda frame: 1000 + int(min(clock.t - start, honey_until)))
    game._convert_balloon(600)
    assert waited[0] <= clock.t - start <= waited[1]
    assert game.inp.pressed_keys().count("e") == presses


def test_each_visit_to_the_hive_logs_the_honey_earned(make_game, clock, caplog, monkeypatch):
    from bssmacro.core import honey

    looks = []
    monkeypatch.setattr(honey, "honey_total", lambda frame: looks.pop(0) if looks else None)
    game = make_game()
    visits = [[171_000_000_000] * 2,
              [None, 171_299_000_000, 171_300_000_000],   # hidden, then still coming in
              [],                                         # nothing readable
              [17_300_000_000, 171_600_000_000, 171_600_000_000],   # one look misread
              [172_000_000] * 2,                          # both misread: no figure
              [171_900_000_000] * 2, [172_000_000_000] * 2]
    with caplog.at_level("DEBUG"):
        for i, visit in enumerate(visits):
            clock.t = 1000.0 + 300 * i
            looks[:] = visit
            game.count_honey()
    said = [r.getMessage() for r in caplog.records if "oney" in r.getMessage()]
    assert [m.split(" more")[0] for m in said] == [
        "Honey: 171,000,000,000",
        "Honey: 171,300,000,000, 300,000,000",
        "Couldn't read the honey counter: ''",
        "Honey: 171,600,000,000, 300,000,000",
        "Honey went from 171,600,000,000 to 172,000,000; not counted",
        "Honey went from 172,000,000 to 171,900,000,000; not counted",
        "Honey: 172,000,000,000, 100,000,000"]


@pytest.mark.parametrize("misread", [False, True])
def test_the_honey_of_a_big_balloon_is_counted(make_game, clock, caplog, monkeypatch, misread):
    from bssmacro.core import honey

    # live, Dec 25: 280 s at the hive took it from 72 to 120 billion
    before, after = 72_377_222_349, 120_194_902_367
    game = make_game(frame_fn=lambda: _at_the_hive("e"))
    start = clock.t
    looks = []

    def total(frame):
        looks.append(clock.t)
        if misread and len(looks) == 20:
            return 7_000_000_000                # one look that missed a digit
        return before + int((after - before) * min(1.0, (clock.t - start) / 280))

    monkeypatch.setattr(honey, "honey_total", total)
    game._honey = (before, start)
    with caplog.at_level("INFO"):
        game._convert_balloon(600)
        game.count_honey()
    assert any("Honey: 120,194,902,367, 47,817,680,018 more" in r.getMessage() for r in caplog.records)


def test_booster_reads_the_boosted_field_and_gathers_there(make_game, tmp_path):
    from bssmacro.tasks.collect import BoosterTask
    from bssmacro.tasks.gather import GatherTask

    routes = tmp_path / "routes"
    routes.mkdir()
    for name in ("booster_mountain_top_booster", "hive_to_pumpkin", "hive_to_sunflower"):
        (routes / f"{name}.yaml").write_text(f"name: {name}\nsteps: []\n")
    game = Stop(partial(make_game, routes_dir=routes)).game
    game.cfg.collect.field_boosters["mountain top booster"] = True
    reads = iter(["", 'Activated "Pumpkin Patch Boost" x 2'])
    game.read_text = lambda image: next(reads, "")
    BoosterTask("mountain top booster").run(game)
    assert game.boosted_field == "pumpkin"
    assert GatherTask().next_slot(game).name == "pumpkin"
    game.control.sleep(game.cfg.collect.boost_minutes * 60 + 1)
    assert GatherTask().next_slot(game).name != "pumpkin"


def test_booster_without_a_readable_announcement_keeps_the_rotation(make_game, tmp_path):
    from bssmacro.tasks.collect import BoosterTask

    routes = tmp_path / "routes"
    routes.mkdir()
    (routes / "booster_blue_field_booster.yaml").write_text("name: booster_blue_field_booster\nsteps: []\n")
    game = Stop(partial(make_game, routes_dir=routes)).game
    game.read_text = lambda image: ""
    BoosterTask("blue field booster").run(game)
    assert game.boosted_field is None


def test_a_boosted_stump_is_left_alone_because_its_way_home_empties_the_bag(make_game, tmp_path):
    from bssmacro.tasks.collect import BoosterTask
    from bssmacro.tasks.gather import GatherTask

    routes = tmp_path / "routes"
    routes.mkdir()
    for name in ("booster_blue_field_booster", "hive_to_stump", "hive_to_bamboo", "hive_to_pine tree"):
        (routes / f"{name}.yaml").write_text(f"name: {name}\nsteps: []\n")
    game = Stop(partial(make_game, routes_dir=routes)).game
    game.cfg.use_hive("blue")
    game.cfg.collect.field_boosters["blue field booster"] = True
    for announced, field in (("Stump Field", "pine tree"), ("Bamboo Field", "bamboo")):
        game.read_text = lambda image, text=announced: f'Activated "{text} Boost"'
        assert BoosterTask("blue field booster").use(game)
        assert GatherTask().next_slot(game).name == field


def test_booster_announcement_is_kept_while_the_first_read_is_slow(make_game):
    from bssmacro.tasks.collect import BoosterTask

    game = make_game()
    start = game.control.now()

    def grab():
        frame = np.zeros((1080, 1920, 3), np.uint8)
        t = game.control.now() - start
        frame[-1, -1] = 255 if 2.0 <= t <= 7.0 else 0     # the text is up a few seconds
        return frame

    def read_text(image, timeout=20.0):
        game.control.sleep(20.0)
        return 'Activated "Clover Field Boost" x 2' if image[-1, -1].any() else ""

    game.grab, game.read_text = grab, read_text
    assert BoosterTask._read_boost(game) == "clover"


@pytest.fixture
def powershell(monkeypatch):
    """A stand-in for the PowerShell that reads: it says each picture's name, and how
    many pictures it has read. "stop" as its second picture ends it, "slow" keeps it busy."""
    import sys

    from bssmacro.core import ocr

    code = """if True:
        import sys, time
        if len(sys.argv) > 2: print("once"); sys.exit()
        for n, name in enumerate(iter(sys.stdin.readline, ""), 1):
            if n == 2 and sys.argv[1] == "stop": sys.exit()
            if n == 2 and sys.argv[1] == "slow": time.sleep(60)
            print("read", n, name.strip()); print(%r, flush=True)
    """ % ocr.DONE
    how, started = ["fine"], []
    popen = ocr.subprocess.Popen

    def start(*args, **k):
        started.append(k.pop("creationflags", 0))
        return popen(*args, **k)
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "_command", lambda script, *rest: [
        sys.executable, "-c", code, how[0], *rest[:1]])
    monkeypatch.setattr(ocr.subprocess, "Popen", start)
    monkeypatch.setattr(ocr, "_broken", 0)
    ocr.close()
    yield ocr, how, started
    ocr.close()


DOT = np.zeros((4, 4, 3), np.uint8)


def test_one_powershell_reads_every_text(powershell):
    ocr, _, started = powershell
    assert [ocr.read_text(DOT) for _ in range(3)] == [f"read {n} {n}.png" for n in (1, 2, 3)]
    assert len(started) == 1 and started[0] & 0x8000      # above normal priority
    folder = ocr._reader.folder
    assert not list(folder.glob("*.png"))
    ocr.close()
    assert not folder.exists()


def test_a_reader_that_stopped_doesnt_cost_the_text(powershell):
    ocr, how, started = powershell
    how[0] = "stop"
    assert ocr.read_text(DOT).startswith("read 1")
    assert ocr.read_text(DOT) == "once"
    assert ocr.read_text(DOT).startswith("read 1")        # a new one stays open again


def test_a_slow_read_ends_in_time_and_doesnt_answer_the_next_one(powershell):
    ocr, how, _ = powershell
    how[0] = "slow"
    assert ocr.read_text(DOT).startswith("read 1")
    assert ocr.read_text(DOT, timeout=0.3) == ""
    assert ocr.read_text(DOT).startswith("read 1")


def test_boosted_field_names():
    from bssmacro.core import vision

    assert vision.boosted_field('Activated "Pumpkin Patch Boost" x 2') == "pumpkin"
    assert vision.boosted_field('Activated "Pine Tree Forest Boost" x 3') == "pine tree"
    assert vision.boosted_field('Activated "Blue Flower Field Boost" x2') == "blue flower"
    # the first boost has no "x 1" (live, Dec 25, the red field booster)
    assert vision.boosted_field("Activated 'Rose Field Boost'") == "rose"
    assert vision.boosted_field("+1 Blueberry\nActivated Mountain Top Field\nBoost") == "mountain top"
    assert vision.boosted_field('Activated "Blue Boost" x 10') is None
    assert vision.boosted_field("A honeystorm has been summoned!") is None


def _guarded_game(make_game, moving):
    from bssmacro.tasks.gather import FieldGuard, GatherTrip

    count = {"n": 0}

    def frame():
        count["n"] += 1
        f = _counter_text(draw_backpack(blank_frame(), 20))
        if moving:
            h, w = f.shape[:2]
            x = w // 2 + int(w * 0.07) + (count["n"] % 10) * 4
            f[int(h * 0.02):int(h * 0.035), x:x + 3] = 255
        return f
    game = make_game(Config(), frame_fn=frame)
    trip = GatherTrip(game, FieldSlot(name="clover", gather_minutes=10))
    trip.backpack = 20
    guard = FieldGuard(game, trip, 2.0)
    game.mover.guard = guard
    return game, guard


def test_field_guard_stops_a_walk_when_the_counter_stops(make_game):
    from bssmacro.tasks.gather import _OffField

    game, _ = _guarded_game(make_game, moving=False)
    start = game.control.now()
    with pytest.raises(_OffField) as off:
        game.mover.walk(0.0, 200.0)       # several seconds of walking
    assert off.value.keys and off.value.seconds >= 2.0
    assert game.control.now() - start < 4.0


def test_field_guard_lets_a_walk_on_flowers_finish(make_game):
    game, guard = _guarded_game(make_game, moving=True)
    game.mover.walk(0.0, 200.0)
    assert guard.trips == 0


def test_step_back_walks_the_opposite_way(make_game, monkeypatch):
    from bssmacro.tasks import gather

    game, guard = _guarded_game(make_game, moving=False)
    game.inp.held.clear()
    game.mover.guard = None
    monkeypatch.setattr(gather, "correct_drift", lambda g: False)
    held = []
    hold = game.mover.hold
    game.mover.hold = lambda keys, secs: (held.append((tuple(keys), secs)), hold(keys, secs))
    gather.step_back_onto_field(game, gather._OffField(("a", "w"), 2.5), guard)
    assert held[0][0] == ("d", "s") and held[0][1] == pytest.approx(1.5)
    assert all(k == ("d", "s") for k, _ in held)


def test_field_guard_sees_grass_round_the_player(make_game):
    from bssmacro.core import vision
    from bssmacro.tasks.gather import FieldGuard, GatherTrip, _OffField

    count = {"n": 0}

    def frame():
        count["n"] += 1
        f = _counter_text(draw_backpack(blank_frame(), 20))
        h, w = f.shape[:2]
        x = w // 2 + int(w * 0.07) + (count["n"] % 10) * 4
        f[int(h * 0.02):int(h * 0.035), x:x + 3] = 255     # pollen still ticking
        return vision.draw_off_field(f) if count["n"] > 3 else f
    game = make_game(Config(), frame_fn=frame)
    trip = GatherTrip(game, FieldSlot(name="clover", gather_minutes=10))
    game.mover.guard = FieldGuard(game, trip, 30.0)
    with pytest.raises(_OffField):
        game.mover.walk(-200.0, 0.0)


def test_field_box_pulls_in_the_side_we_walked_off(make_game):
    from bssmacro.tasks.gather import FieldBox

    game = make_game()
    box = FieldBox(game, "clover")
    right = box.x1
    box.walked_off(-20.0, 3.0, ("a",))
    assert box.x0 == pytest.approx(-15.0) and box.x1 == right
    assert box.clamp(-40.0, 0.0) == (-15.0, 0.0)
    assert not box.contains(-18.0, 0.0)
    again = FieldBox(game, "clover")            # remembered for the next trip
    assert again.x0 == pytest.approx(-15.0)
    box.walked_off(-15.0, 0.0, ("a",))          # never smaller than MIN_SIDE
    assert box.x1 - box.x0 >= FieldBox.MIN_SIDE


def test_view_still_tells_a_wall_from_walking():
    import numpy as np

    from bssmacro.core import vision

    rng = np.random.default_rng(1)
    ground = (rng.random((600, 900, 3)) * 255).astype(np.uint8)
    a = vision.ground_patch(ground)
    noisy = ground.copy()
    noisy[300:330, 400:440] = 255                    # a bee flying over
    assert vision.view_still(a, vision.ground_patch(noisy))
    walked = np.roll(ground, 60, axis=1)
    assert not vision.view_still(a, vision.ground_patch(walked))
    assert not vision.view_still(None, a)


def test_field_guard_backs_off_a_wall(make_game):
    import numpy as np

    from bssmacro.tasks.gather import FieldGuard, GatherTrip, _Blocked

    rng = np.random.default_rng(2)
    still = _counter_text(draw_backpack(blank_frame(), 20))
    h, w = still.shape[:2]
    still[int(h * 0.45):int(h * 0.85), int(w * 0.2):int(w * 0.8)] = (
        rng.random((int(h * 0.85) - int(h * 0.45), int(w * 0.8) - int(w * 0.2), 3)) * 255)
    count = {"n": 0}

    def frame():
        count["n"] += 1
        f = still.copy()
        x = w // 2 + int(w * 0.07) + (count["n"] % 10) * 4
        f[int(h * 0.02):int(h * 0.035), x:x + 3] = 255
        return f
    game = make_game(Config(), frame_fn=frame)
    trip = GatherTrip(game, FieldSlot(name="pine tree", gather_minutes=10))
    game.mover.guard = FieldGuard(game, trip, 30.0)
    with pytest.raises(_Blocked):
        game.mover.walk(0.0, 200.0)


def test_edge_ahead_sees_grass_only_the_way_we_walk():
    from bssmacro.core import vision

    f = blank_frame()
    h, w = f.shape[:2]
    f[:, int(w * 0.62):] = (80, 140, 55)          # grass a little to the right
    assert vision.edge_ahead(f, ("d",)) >= 0.25
    assert vision.edge_ahead(f, ("a",)) < 0.05
    assert vision.edge_ahead(f, ("w",)) < 0.05
    assert vision.edge_ahead(f, ()) == 0.0


def test_field_guard_turns_before_the_edge(make_game):
    from bssmacro.core import vision
    from bssmacro.tasks.gather import FieldGuard, GatherTrip, _EdgeAhead

    count = {"n": 0}

    def frame():
        count["n"] += 1
        f = _counter_text(draw_backpack(blank_frame(), 20))
        h, w = f.shape[:2]
        x = w // 2 + int(w * 0.07) + (count["n"] % 10) * 4
        f[int(h * 0.02):int(h * 0.035), x:x + 3] = 255
        f[int(h * 0.1):int(h * 0.9), int(w * 0.62):] = (80, 140, 55)
        f[int(h * 0.44):int(h * 0.62), int(w * 0.40):int(w * 0.60)] = (200, 60, 60)
        return f
    game = make_game(Config(), frame_fn=frame)
    trip = GatherTrip(game, FieldSlot(name="clover", gather_minutes=10))
    game.mover.guard = FieldGuard(game, trip, 30.0)
    with pytest.raises(_EdgeAhead):
        game.mover.walk(200.0, 0.0)
    assert vision.off_field_score(frame()) < vision.OFF_FIELD_SCORE


def test_a_walk_cut_short_counts_what_was_walked(make_game):
    game = make_game()
    game.mover.speed = None
    start = game.control.now()

    class Stop(Exception):
        pass

    def guard():
        if game.control.now() - start >= 0.5:
            raise Stop
    game.mover.guard = guard
    with pytest.raises(Stop):
        game.mover.walk(0.0, 100.0)
    x, z = game.mover.offset
    assert x == 0.0 and z == pytest.approx((game.control.now() - start) * game.mover.walkspeed)
    game.mover.guard = None
    game.mover.hold(["s"], 0.25)            # stepping back counts too
    assert game.mover.z == pytest.approx(z - 0.25 * game.mover.walkspeed)


def test_way_back_goes_where_the_flowers_are(make_game):
    from bssmacro.tasks.gather import FieldBox, way_back

    frame = blank_frame()
    frame[:] = (80, 140, 55)                       # grass everywhere...
    frame[:, :int(frame.shape[1] * 0.45)] = 120    # ...but flowers to the left
    game = make_game(frame_fn=lambda: frame)
    # We slid off to the right while walking up: undoing "w" would be wrong.
    assert "a" in way_back(game, ("w",))
    # Grass all round: toward the middle by dead reckoning, else undo the keys.
    frame[:] = (80, 140, 55)
    box = FieldBox(game, "clover")
    game.mover.x, game.mover.z = 0.0, 45.0
    assert way_back(game, ("s",), box) == ["s"]
    assert way_back(game, ("s",)) == ["w"]



def test_overview_camera_looks_straight_down_then_restores_the_reset_pitch(make_game):
    from bssmacro.config import FieldSlot
    from bssmacro.core import vision
    from bssmacro.tasks.gather import GatherTask

    game = make_game()
    game.cfg.ai.overview = True
    game.cfg.ai.overview_pitch = 10
    game.cfg.character.camera_pitch = 4
    game.cfg.gather.fields = [FieldSlot(name="pine tree", gather_minutes=0.01)]
    game.go_to_field = lambda name, **_k: True
    game.return_to_hive = lambda method: None
    game.convert = lambda **_: None
    GatherTask().run(game)
    keys = game.inp.pressed_keys()
    first_down = keys.index("pagedown")
    assert keys[:first_down].count("pageup") == 10        # straight down to gather
    assert keys[first_down:].count("pagedown") == 10      # bottom limit, then
    assert keys[first_down:].count("pageup") == 4         # the reset pitch for the route home
    assert vision.view() is vision.VIEWS["tilted"]
    assert "." not in keys and "," not in keys            # no look-arounds


def test_overview_checks_use_the_top_down_geometry():
    from bssmacro.core import vision

    f = blank_frame()
    h, w = f.shape[:2]
    f[:, int(w * 0.58):] = (80, 140, 55)          # grass 8% of the width to the right
    try:
        vision.set_view("overview")
        assert vision.edge_ahead(f, ("d",)) >= 0.25
        assert vision.off_field_score(f) < vision.OFF_FIELD_SCORE
        assert vision.off_field_score(vision.draw_off_field(f)) >= vision.OFF_FIELD_SCORE
    finally:
        vision.set_view("tilted")
    assert vision.edge_ahead(f, ("a",)) < 0.05


def test_tokens_on_grass_are_not_targets():
    from bssmacro.core import vision

    f = blank_frame()
    f[100:200, 100:200] = (80, 140, 55)
    assert vision.on_plain_ground(f, 150, 150)
    assert not vision.on_plain_ground(f, 400, 400)


def test_go_to_field_counts_a_refused_sprinkler_as_a_miss(make_game):
    cfg = Config()
    cfg.gather.sprinkler = "basic"
    game = make_game(cfg)
    save_route(game, "hive_to_rose")
    resets = []
    game.reset_character = lambda *a, **k: resets.append(1)
    game.read_text = lambda image, **k: "You must be standing in a field to build a Sprinkler."
    game.check_arrival = True
    assert not game.go_to_field("rose", sprinklers=True)
    assert game.current_field is None
    game.read_text = lambda image, **k: "+3,807 Honey (from Rose Field)"
    assert game.go_to_field("rose", sprinklers=True)
    assert game.current_field == "rose"


def test_field_colour_check():
    from bssmacro.core import vision

    assert vision.field_colour_check((0.0, 25.0, 2.0), "blue") is True
    assert vision.field_colour_check((7.0, 0.0, 2.9), "blue") is False      # mushroom
    assert vision.field_colour_check((16.0, 0.0, 3.0), "red") is True
    assert vision.field_colour_check((0.0, 12.0, 1.5), "red") is False      # bamboo
    assert vision.field_colour_check((1.8, 2.6, 8.3), "blue") is None       # sunflower-ish
    assert vision.field_colour_check((0.0, 25.0, 2.0), "white") is None


def test_go_to_field_trusts_the_flowers_over_the_counter(make_game, monkeypatch):
    from bssmacro.core import vision

    game = make_game(Config(), frame_fn=lambda: _counter_text(blank_frame()))
    save_route(game, "hive_to_bamboo")
    game.check_arrival = True
    game.reset_character = lambda *a, **k: None
    monkeypatch.setattr(vision, "flower_signature", lambda frame: (0.0, 20.0, 2.0))
    assert game.go_to_field("bamboo")            # counter never moves, but it's plainly bamboo
    monkeypatch.setattr(vision, "flower_signature", lambda frame: (7.0, 0.0, 2.0))
    game.in_a_field = lambda: True
    assert not game.go_to_field("bamboo")        # counter moves, but these are mushroom's flowers


def _gather_once(game, field, where):
    from bssmacro.config import FieldSlot
    from bssmacro.tasks.gather import GatherTask

    game.cfg.ai.overview = False
    game.cfg.gather.fields = [FieldSlot(name=field, gather_minutes=0.01)]
    game.go_to_field = lambda name, **_k: True
    game.field_we_are_in = lambda name: where
    homes, resets = [], []
    game.return_to_hive = lambda method: homes.append(game.current_field)
    game.reset_character = lambda *a, **k: resets.append(1)
    game.convert = lambda **_: None
    game.current_field = field
    GatherTask().run(game)
    return homes, resets


def test_walks_home_from_the_field_it_fell_into(make_game):
    homes, resets = _gather_once(make_game(), "clover", "blue flower")
    assert homes == ["blue flower"] and not resets


def test_resets_when_it_left_the_field_for_somewhere_unknown(make_game):
    homes, resets = _gather_once(make_game(), "clover", None)
    assert not homes and resets


def test_walks_home_when_it_had_landed_beside_the_field(make_game, monkeypatch):
    """No flowers under us at the end is no reason to reset, and lose the bag,
    if there were none where we landed and the walk knew its way back there."""
    from bssmacro.tasks import gather

    class Beside(gather.GatherTrip):
        def __init__(self, *args):
            super().__init__(*args)
            self.place_known = self.start_outside = True

    monkeypatch.setattr(gather, "GatherTrip", Beside)
    homes, resets = _gather_once(make_game(), "clover", None)
    assert homes == ["clover"] and not resets


def test_the_map_knows_better_than_blue_balloons_over_clover(make_game, monkeypatch):
    """Live, Dec 27: 1 stud from the start of the way home, place known, but it
    took clover for blue flower and lost the bag."""
    from bssmacro.tasks import gather

    class Known(gather.GatherTrip):
        def __init__(self, *args):
            super().__init__(*args)
            self.place_known = True

    monkeypatch.setattr(gather, "GatherTrip", Known)
    homes, resets = _gather_once(make_game(), "clover", "blue flower")
    assert homes == ["clover"] and not resets
    homes, resets = _gather_once(make_game(), "clover", None)
    assert not homes and resets


@pytest.mark.parametrize("field, where, how", [
    ("stump", "stump", "reset"), ("stump", None, "reset"), ("blue flower", "stump", "reset"),
    ("clover", "clover", "walk")])
def test_goes_home_from_stump_by_reset(make_game, monkeypatch, field, where, how):
    """andrew, Dec 24: "For stump just do reset". The preset still says walk."""
    from bssmacro.config import FieldSlot
    from bssmacro.tasks import gather

    game, how_home, back = make_game(), [], []
    monkeypatch.setattr(gather, "_back_to_start", lambda *a: back.append(1))
    game.cfg.ai.overview = False
    game.cfg.gather.fields = [FieldSlot(name=field, gather_minutes=0.01, return_method="walk")]
    game.go_to_field = lambda name, **_k: True
    game.field_we_are_in = lambda name: where
    game.return_to_hive = how_home.append
    game.convert = lambda **_: None
    gather.GatherTask().run(game)
    assert how_home == [how]
    assert bool(back) == (field != "stump")     # no walk to the start of a walk home


def test_a_reset_home_plays_no_route(make_game, caplog):
    game, played = make_game(), []
    game.travel = lambda *a, **k: played.append(a)
    game.current_field = "stump"
    with caplog.at_level("INFO"):
        game.return_to_hive("reset")
    assert not played and game.at_hive and game.inp.pressed_keys().count("r") == 1
    assert "Going home from stump by reset" in caplog.text


def test_walks_home_as_usual_from_its_own_field(make_game):
    homes, resets = _gather_once(make_game(), "clover", "clover")
    assert homes == ["clover"] and not resets


def test_field_we_are_in(make_game, monkeypatch):
    from bssmacro.core import vision

    game = make_game()
    monkeypatch.setattr(vision, "flower_signature", lambda frame: (0.0, 25.0, 2.0))
    assert game.field_we_are_in("clover") == "blue flower"
    assert game.field_we_are_in("pine tree") == "pine tree"
    monkeypatch.setattr(vision, "flower_signature", lambda frame: (7.0, 0.0, 2.0))
    assert game.field_we_are_in("pine tree") is None
    assert game.field_we_are_in("clover") == "clover"


def test_walk_to_prompt_stops_where_the_prompt_shows(make_game, monkeypatch):
    game = make_game()
    looks = iter([False, False, True])
    monkeypatch.setattr(game, "prompt_says", lambda text: next(looks))
    assert game.walk_to_prompt("yellow cannon", ["d"], ["a"], 6) is True
    keys = game.inp.pressed_keys()
    assert keys.count("e") == 1 and "a" not in keys


def test_walk_to_prompt_sweeps_back_then_presses_anyway(make_game, monkeypatch):
    game = make_game()
    monkeypatch.setattr(game, "prompt_says", lambda text: False)
    assert game.walk_to_prompt("yellow cannon", ["d"], ["a"], 1) is False
    assert game.inp.pressed_keys().count("e") == 1



def test_the_walk_home_is_natros(make_game, monkeypatch):
    """The path to its end, then a along the hives until our own prompt shows.
    Another player's prompt doesn't stop us: live (lap 7, Dec 24) two walks
    home ended at hive 1, whose player we could trade with, and ours was next."""
    from bssmacro.core import vision

    game = make_game()
    held_a = {"s": 0.0}
    sleep = game.control._sleeper

    def count(seconds):
        held_a["s"] += seconds * ("a" in game.inp.held)
        sleep(seconds)
    monkeypatch.setattr(game.control, "_sleeper", count)

    def frame(rect=None):
        walked = held_a["s"] * game.cfg.character.walkspeed / 4         # tiles
        f = blank_frame(w=2560, h=1529, value=60)
        if walked >= 9:
            vision.draw_hive_prompt(f, claim=False, make=True)
        elif 4 <= walked < 6:
            vision.draw_hive_prompt(f, claim=False)
        return f if rect is None else f[rect.top:rect.top + rect.height, rect.left:rect.left + rect.width]
    game.screen.rect = type(game.screen.rect)(0, 0, 2560, 1529)
    monkeypatch.setattr(game.screen, "grab", frame)
    assert game.find_own_hive() is True
    assert held_a["s"] * game.cfg.character.walkspeed / 4 == pytest.approx(9, abs=0.2)
    assert set(game.inp.pressed_keys()) == {"a"} and not game.inp.held


def test_stands_still_for_our_prompt_before_looking_along_the_hives(make_game, monkeypatch):
    """Live (Dec 31, 9:05 PM) the walk home ended on our pad, but the prompt wasn't up yet, and
    the search walked away from it: the bag was lost."""
    from bssmacro.core import vision

    game = make_game()
    begin = game.control.now()

    def frame():
        f = blank_frame(w=2560, h=1529, value=60)
        if game.control.now() - begin >= 0.3 and not game.inp.held:
            vision.draw_hive_prompt(f, claim=False, make=True)
        return f
    game.screen.rect = type(game.screen.rect)(0, 0, 2560, 1529)
    game.screen.frame_fn = frame
    assert game.find_own_hive() is True and not game.inp.pressed_keys()


def test_only_the_prompt_box_is_looked_at_with_a_key_held(make_game, monkeypatch):
    """Whole windows took too long on a busy PC: we ran past our hive (live)."""
    from bssmacro.core import vision

    game = make_game()
    whole = np.full((1529, 2560, 3), 40, np.uint8)
    vision.draw_hive_prompt(whole, claim=False, make=True)
    shown = {"after": 100}          # standing still it isn't up yet
    blank = np.full_like(whole, 40)
    game.screen.rect = type(game.screen.rect)(0, 0, 2560, 1529)
    rects = []

    def grab(rect=None):
        rects.append(rect)
        shown["after"] -= 1
        frame = blank if shown["after"] >= 0 else whole
        return frame if rect is None else frame[rect.top:rect.top + rect.height,
                                                rect.left:rect.left + rect.width]
    monkeypatch.setattr(game.screen, "grab", grab)
    assert vision.make_honey_prompt_visible(whole)
    assert game.find_own_hive() is True
    assert rects and all(r is not None and r.width * r.height < 100_000 for r in rects)
    assert set(game.inp.pressed_keys()) == {"a"} and not game.inp.held


def test_a_hive_natro_wouldnt_find_means_a_reset(make_game, caplog):
    """Natro holds a for 15 s at most and then resets; no search of our own."""
    game = make_game()
    game.current_field, game._travel_home = "clover", lambda field: True
    resets, start = [], game.control.now()
    game.reset_character = lambda: resets.append(game.control.now() - start)
    game.return_to_hive("walk")
    assert resets == [pytest.approx(15 + 0.6, abs=0.5)]   # 0.6 s standing still first
    assert set(game.inp.pressed_keys()) == {"a"} and not game.inp.held
    assert "Couldn't walk back to the hive from clover; resetting" in caplog.text


def test_cactus_arrival_rejects_mushroom_flowers(make_game, monkeypatch):
    from bssmacro.core import vision

    game = make_game()
    monkeypatch.setattr(vision, "flower_signature", lambda f: (5.6, 0.0, 5.2))   # mushroom, live
    assert game.field_colour("cactus") is False
    monkeypatch.setattr(vision, "flower_signature", lambda f: (8.4, 5.3, 15.2))  # cactus, live
    assert game.field_colour("cactus") is None
    assert game.field_colour("clover") is None


def test_refused_sprinkler_mid_landing_tries_again(make_game, monkeypatch):
    from bssmacro.core import vision

    game = make_game()
    game.cfg.gather.sprinkler = "supreme"
    game.check_arrival = True
    monkeypatch.setattr(game, "travel", lambda *a, **k: True)
    monkeypatch.setattr(game, "in_a_field", lambda: True)
    monkeypatch.setattr(game, "place_sprinklers", lambda: None)
    monkeypatch.setattr(game, "sprinkler_refused", lambda: True)
    monkeypatch.setattr(vision, "flower_signature", lambda f: (8.3, 5.3, 15.6))   # cactus, live
    assert game.go_to_field("cactus", sprinklers=True)
    monkeypatch.setattr(vision, "flower_signature", lambda f: (0.0, 0.1, 8.0))    # hive pads, live
    resets = []
    monkeypatch.setattr(game, "reset_character", lambda: resets.append(1))
    assert not game.go_to_field("cactus", sprinklers=True)


def test_cactus_arrival_needs_cactus_flowers(make_game, monkeypatch):
    game = make_game()
    game.check_arrival = True
    monkeypatch.setattr(game, "travel", lambda route, **k: True)
    monkeypatch.setattr(game, "field_colour", lambda name: None)
    monkeypatch.setattr(game, "in_a_field", lambda: True)
    monkeypatch.setattr(game, "reset_character", lambda: None)
    monkeypatch.setattr(game, "_on_flowers", lambda name: False)
    assert game.go_to_field("cactus") is False
    monkeypatch.setattr(game, "_on_flowers", lambda name: True)
    assert game.go_to_field("cactus") is True
    assert "o" in game.inp.pressed_keys()  # zoomed out before looking


def test_cactus_arrival_from_the_cannon(make_game, monkeypatch):
    """Good cannon landings by night (live, lap 5, Dec 23) counted as misses,
    as they would by day; still no flowers by the red
    cannon or in Blue HQ."""
    from pathlib import Path

    import cv2
    import numpy as np

    game = make_game()
    strips = cv2.imread(str(Path(__file__).parent / "data" / "night_ground.png"))[:, :, ::-1]

    def there(strip) -> bool:
        frame = np.zeros((382, 640, 3), np.uint8)
        frame[210:362, 128:512] = strip
        monkeypatch.setattr(game, "grab", lambda: frame)
        return game._on_flowers("cactus")

    landed1, landed2, cannon, blue_hq = np.split(strips, 4)
    assert there(landed1) and there(landed2)
    assert not there(cannon) and not there(blue_hq)
    for strip in (landed1, landed2):
        assert there(np.clip(strip * 2.2, 0, 255))


def test_natros_honey_text(make_game):
    """Natro's nm_activeHoney on andrew's screen: "(+N/sec)" shows while honey
    comes in, and not with a bag that has just been emptied."""
    from pathlib import Path

    import cv2

    from bssmacro.core import vision

    meter = Path(__file__).parent / "data" / "meter"
    for name, coming in (("green_45pct", True), ("red_field_89pct", True), ("overfull", True),
                         ("cactus_empty", False), ("mountain_top_flowers_empty", False)):
        assert vision.honey_coming_in(cv2.imread(str(meter / f"{name}.png"))[:, :, ::-1]) is coming, name
    white = blank_frame()
    white[30:34, white.shape[1] // 2 + 220:white.shape[1] // 2 + 230] = 255
    assert vision.honey_coming_in(white, few_bees=True) and not vision.honey_coming_in(white)


@pytest.mark.parametrize("seen, bag", [(True, 40), (False, 40), (True, 100)])
def test_thirty_seconds_without_honey_end_the_trip(make_game, monkeypatch, seen, bag):
    """Natro's "Inactive Honey". A text we have never seen may just be hidden,
    and a full bag stops the honey too: that one is walked home."""
    from bssmacro.core import vision
    from bssmacro.tasks.gather import NO_HONEY_REASON, GatherTrip, LeaveField

    shows = {"text": seen}

    def frame():
        f = blank_frame()
        if shows["text"]:
            f[30:36, f.shape[1] // 2 - 60:f.shape[1] // 2 - 40] = (255, 226, 128)
        return f

    game = make_game(Config(), frame_fn=frame)
    game.cfg.convert.max_backpack = 101
    monkeypatch.setattr(vision, "backpack_percent", lambda *a, **k: bag)
    trip = GatherTrip(game, FieldSlot(name="rose", gather_minutes=10, max_backpack=101))
    for _ in range(20):                 # 40 s with it (or never)
        game.control.sleep(2.0)
        trip.check()
    shows["text"] = False
    start, left = game.control.now(), None
    for _ in range(20):
        game.control.sleep(2.0)
        try:
            trip.check()
        except LeaveField as e:
            left = e.reason
            break
    if seen:
        assert left == (NO_HONEY_REASON if bag < 95 else "backpack full, no more honey")
        assert 29.9 <= game.control.now() - start <= 34
    else:
        assert left is None


def test_trips_that_never_see_honey_count_as_misses(make_game, monkeypatch):
    """The field's own times were the only sign of it: three minutes in the wrong place, a
    reset, and again. A trip that had honey and then lost it did reach the field."""
    from bssmacro.tasks.gather import LOST_REASON, NO_HONEY_REASON, LeaveField

    game = make_game(Config())
    monkeypatch.setattr(game, "go_to_field", lambda *a, **k: True)
    ends = iter([(LOST_REASON, False), (NO_HONEY_REASON, False), (NO_HONEY_REASON, True),
                 (LOST_REASON, False), ("time limit", False), (NO_HONEY_REASON, False), (NO_HONEY_REASON, False)])

    def gather(self, game, slot, trip):
        reason, trip.honey_came = next(ends)
        raise LeaveField(reason)

    monkeypatch.setattr(GatherTask, "_ai_gather", gather)
    for _ in range(6):
        assert not game.troubles
        GatherTask().run(game)
    GatherTask().run(game)
    assert list(game.troubles)[0] == "Keeps missing the field"


def test_a_petal_quest_does_without_honey(make_game, monkeypatch):
    """It takes no tokens, so the honey says nothing as long as we know our place."""
    from bssmacro.core import vision
    from bssmacro.tasks.gather import NO_HONEY_REASON, GatherTrip, LeaveField
    game = make_game(Config(), frame_fn=blank_frame)
    game.honey_text_seen = True
    monkeypatch.setattr(vision, "backpack_percent", lambda *a, **k: None)
    trip = GatherTrip(game, FieldSlot(name="rose", gather_minutes=10, max_backpack=101))
    for _ in range(40):
        game.control.sleep(2.0)
        trip.at_blooms = game.control.now()
        trip.check()
    with pytest.raises(LeaveField, match=NO_HONEY_REASON):
        for _ in range(20):             # lost it: then the honey does count
            game.control.sleep(2.0)
            trip.check()


def test_a_trip_logs_how_the_honey_grows(make_game, monkeypatch, caplog):
    from bssmacro.core import honey, vision
    from bssmacro.tasks.gather import GatherTrip

    totals = iter([None, 1_000_000_000, 1_060_000_000])
    monkeypatch.setattr(honey, "honey_total", lambda frame: next(totals))
    monkeypatch.setattr(vision, "backpack_percent", lambda *a, **k: 75)
    game = make_game(Config())
    trip = GatherTrip(game, FieldSlot(name="rose", gather_minutes=10))
    with caplog.at_level("DEBUG"):
        for wait in (3, 3, 3, 9):       # the number can't be read at first, then not due yet
            game.control.sleep(wait)
            trip.check()
    assert [m for m in caplog.messages if m.startswith("After")] == [
        "After 6 s in the field: honey 1,000,000,000, bag 75%, 0 stacks",
        "After 18 s in the field: honey 1,060,000,000, bag 75%, 0 stacks"]


def test_a_trip_without_honey_ends_in_a_reset(make_game, monkeypatch):
    from bssmacro.tasks import gather

    def no_honey(self, game, slot, trip):
        raise gather.LeaveField(gather.NO_HONEY_REASON)

    monkeypatch.setattr(gather.GatherTask, "_ai_gather", no_honey)
    homes, resets = _gather_once(make_game(), "clover", "clover")
    assert not homes and resets == [1]


def test_an_amulet_popup_is_closed_with_keep_old(make_game):
    """Live (round all9) a Stick Bug amulet popup sat mid-screen for the
    rest of the round; the search walked past our pad under it."""
    from bssmacro.core import vision

    plain = blank_frame(w=2560, h=1600, value=60)
    assert vision.amulet_keep_old(plain) is None
    popup = vision.draw_amulet_popup(plain)
    x, y = vision.amulet_keep_old(popup)
    assert 0.45 * 2560 < x < 0.53 * 2560 and 0.50 * 1600 < y < 0.53 * 1600
    game = make_game(frame_fn=lambda: popup)
    clicks = []
    game.click_in_window = lambda cx, cy: clicks.append((cx, cy))
    game.read_text = lambda img: "+175,000 Capacity +50,000 Capacity"
    assert game.close_reward_popup(popup)
    assert clicks == [(x, y)]
    game.cfg.character.amulet_popup = "leave"
    assert not game.close_reward_popup(popup)
    assert clicks == [(x, y)]


# ------------------------------------------------- hotbar items by their moment
def _items(cfg, *moments, every=600):
    cfg.hotbar = [HotbarSlot(slot=i, enabled=True, every_seconds=every, when=when)
                  for i, when in enumerate(moments, 2)]
    return cfg


def _used(game):
    return [k for k, v in game.stats.counters.items() if k.startswith("used slot")]


def test_hotbar_items_of_old_presets_keep_their_moment():
    cfg = Config.from_dict({"hotbar": [
        {"slot": 2, "only_while_gathering": True}, {"slot": 3, "only_while_gathering": False},
        {"slot": 4, "when": "bag full", "only_while_gathering": False}]})
    assert [s.when for s in cfg.hotbar] == ["in a field", "any time", "bag full"]
    assert not cfg.validate()
    cfg.hotbar[0].when = "never"
    assert "hotbar item" in cfg.validate()[0]


def test_hotbar_items_are_used_on_the_way_and_at_the_hive(make_game, clock):
    game = make_game(_items(Config(), "travelling", "going home", "making honey", "bag full"),
                     lambda: draw_backpack(blank_frame(), 50))
    game.cfg.convert.convert_timeout, game.cfg.convert.balloon_wait = 5, 0
    save_route(game, "hive_to_rose")
    save_route(game, "rose_to_hive")
    game.travel("hive_to_rose")
    assert _used(game) == ["used slot 2"]
    game.current_field = "rose"
    game.find_own_hive = lambda: True
    game.return_to_hive()
    assert _used(game) == ["used slot 2", "used slot 3"]    # the way home isn't travelling
    game.convert()
    assert _used(game) == ["used slot 2", "used slot 3", "used slot 4"]
    assert game.stats.counters["used slot 4"] == 1          # its time isn't up again yet


@pytest.mark.parametrize("bag_limit", ["field", "convert"])
def test_an_item_for_a_full_bag_can_save_the_trip_home(make_game, clock, bag_limit):
    """A Micro-Converter empties the bag, so we stay; with none ready we go home."""
    bag = {"pct": 96}
    cfg = _items(Config(), "bag full")
    slot = FieldSlot(name="pine tree", max_backpack=95 if bag_limit == "field" else 100)
    cfg.convert.max_backpack = 100 if bag_limit == "field" else 95
    game = make_game(cfg, lambda: draw_backpack(blank_frame(), bag["pct"]))
    trip, press = GatherTrip(game, slot), game.inp.press

    def pressed(key, *a, **k):
        press(key, *a, **k)
        if key == "2":
            bag["pct"] = 0
    game.inp.press = pressed
    for _ in range(20):
        game.control.sleep(0.5)
        trip.check()
    assert game.stats.counters["used slot 2"] == 1 and trip.backpack < 10
    bag["pct"] = 96
    with pytest.raises(LeaveField):
        for _ in range(20):
            game.control.sleep(0.5)
            trip.check()
    assert game.stats.counters["used slot 2"] == 1


# ------------------------------------------------------------- field boosters
def test_one_boost_at_a_time(make_game, clock):
    from bssmacro.tasks.collect import BoosterTask

    game, task = make_game(), BoosterTask("blue field booster")
    game.boosted_field, game.boost_until = "rose", game.control.now() + 900
    assert task.due(game)
    game.cfg.collect.stagger_boosts = True
    assert not task.due(game)
    game.quest_timers = {task.key}          # a quest asks for this one
    assert task.due(game)
    game.quest_timers = set()
    clock.t += 901
    assert task.due(game)


def test_gathers_only_in_the_boosted_fields_picked(make_game):
    from bssmacro.tasks.collect import BoosterTask

    game = Stop(make_game).game
    game.cfg.collect.boost_fields = ["pine tree"]
    for announced, field in (("Bamboo Field", None), ("Pine Tree Forest", "pine tree")):
        game.read_text = lambda image, text=announced: f'Activated "{text} Boost"'
        assert BoosterTask("blue field booster").use(game)
        assert game.boosted_field == field


# --------------------------------------------------------- the private server
@pytest.mark.parametrize("fallback", [True, False])
def test_a_private_server_that_wont_let_us_in(make_game, fallback):
    game, opened, broken = make_game(), [], [True]
    game.cfg.reconnect.private_server_link = "https://x?privateServerLinkCode=abc"
    game.cfg.reconnect.fallback_public = fallback
    game.close_roblox, game.launch_url = lambda: None, opened.append
    game.ensure_hive = lambda: True
    game.disconnected = lambda: "linkCode" in opened[-1] and broken[0]
    joined = [game.rejoin() for _ in range(6)]
    assert joined == [False] * 5 + [fallback]
    assert ["linkCode" in url for url in opened] == [True] * 5 + [not fallback]
    broken[0] = False                   # and the next time it's the private one again
    assert game.rejoin() and "linkCode=abc" in opened[-1]
