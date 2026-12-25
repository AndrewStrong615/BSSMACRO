"""The bosses: telling their health bars and the game's news, and the fights."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from bssmacro import constants
from bssmacro.config import Config
from bssmacro.core import mobs, pictures, priority, vision
from bssmacro.proving import rounds
from bssmacro.scheduler import Scheduler
from bssmacro.tasks import bosses

from .conftest import blank_frame
from .window import H, W, Window

LIVE = Path(__file__).parent / "data" / "mobs"


def live(name):
    """A cut of andrew's screen (Dec 21-22)."""
    return np.asarray(Image.open(LIVE / f"{name}.png").convert("RGB"))


def on_screen(name, corner=False):
    """The same, on an otherwise empty screen; ``corner`` at the bottom right."""
    cut, frame = live(name), blank_frame(1280, 720)
    h, w = cut.shape[:2]
    frame[-h:, -w:] = cut if corner else frame[-h:, -w:]
    if not corner:
        frame[200:200 + h, 300:300 + w] = cut
    return frame


# ------------------------------------------------------------- seeing them
@pytest.mark.parametrize("name,percent", [("snail", 64), ("crab", 86), ("planter", 100)])
def test_reads_health_bars_off_andrews_screen(name, percent):
    bars = mobs.health_bars(live(name))
    assert len(bars) == 1 and bars[0].percent == pytest.approx(percent, abs=1)


def test_a_bloom_is_no_mob():
    assert (live("bloom") == mobs.HEALTH).all(axis=2).sum() > 500      # the same green
    assert mobs.health_bars(live("bloom")) == []


def test_only_the_right_half_when_asked():
    frame = on_screen("snail")
    assert mobs.health_bars(frame) and not mobs.health_bars(frame, right_half=True)


def test_reads_the_news_by_its_shape():
    died = on_screen("died", corner=True)
    assert pictures.find(died, "news_died", 70) is None     # not Natro's to the pixel
    assert mobs.news(died, "died")
    for word in ("king", "crab", "tunnel", "chick", "fled"):
        assert not mobs.news(died, word)
        assert not mobs.news(on_screen("news", corner=True), word)
    assert not mobs.news(on_screen("news", corner=True), "died")
    assert not mobs.news(blank_frame(), "died")


def test_you_died_also_while_it_fades_away():
    assert mobs.news(on_screen("died_fading", corner=True), "died")


@pytest.mark.parametrize("scale", [0.8, 1.0, 1.3])
def test_tells_a_ripe_planter_from_a_mob_by_hp(scale):
    """Without reading, which took up to 8 s in front of the crab (live, Dec 24)."""
    for name, mob in (("snail", True), ("crab", True), ("planter", False)):
        cut = Image.fromarray(live(name))
        cut = np.asarray(cut.resize([round(n * scale) for n in cut.size], Image.NEAREST))
        assert mobs.is_mobs(cut, mobs.health_bars(cut)[0]) is mob


def test_a_bar_too_narrow_for_its_words_is_nothing():
    """It crashed two bug runs (live, Dec 25)."""
    frame = blank_frame(value=10)
    frame[100:140, 50:80] = mobs.HEALTH
    assert mobs.is_mobs(frame, mobs.Bar(50, 100, 30, 40, 100.0)) is False


def test_finds_a_plain_block():
    frame = blank_frame(value=10)
    frame[100:125, 50:75] = (130, 140, 140)
    assert mobs.plain_block(frame, (133, 142, 143), 25, 15, "top")
    assert not mobs.plain_block(frame, (133, 142, 143), 25, 15, "bottom")
    assert not mobs.plain_block(frame, (133, 142, 143), 26, 15, "top")


# ------------------------------------------------------------- pretend ones
class Lair(Window):
    """A place with a boss in it. ``health`` falls by ``hurt`` a second."""

    def __init__(self, make_game, boss, health=100.0, hurt=5.0, news=None, dies_at=None, cfg=None):
        cfg = cfg or Config()
        cfg.collect.bosses[boss] = True
        cfg.character.hive_bees = 50
        cfg.gather.sprinkler = "supreme"
        self.boss, self.full, self.hurt, self.news = boss, health, hurt, news
        self.dies_at = dies_at          # s into the first fight that we die
        self.trips, self.arrived, self.popup = [], None, False
        self.there = self.hp = True     # hp: its bar says so
        self.floor = None               # what shows that we're there
        super().__init__(lambda c, frame_fn: make_game(c, frame_fn=frame_fn, builtin_routes=True), cfg)
        self.game.travel = self.travel
        self.game.interrupt_check = lambda: False

    def travel(self, name, **k):
        self.trips.append(name)
        self.arrived = self.game.control.now()
        return True

    @property
    def here(self):
        return 0.0 if self.arrived is None else self.game.control.now() - self.arrived

    @property
    def health(self):
        return max(0.0, self.full - self.hurt * self.here) if self.there else 0.0

    def paint(self, frame):
        frame[:34, W // 2 - 60:W // 2 - 50] = vision.HONEY_TEXT_GOLD
        if self.arrived is None:
            return
        if self.floor:
            top, colour = self.floor
            frame[top:top + 60, 20:80] = colour
        if self.dies_at is not None and len(self.trips) == 1 and self.here >= self.dies_at:
            pictures.draw(frame, "news_died", W - 200, H - 60)
        elif self.health > 0:
            frame[300:336, 800:1000] = mobs.DAMAGE
            frame[300:336, 800:800 + int(2 * self.health)] = mobs.HEALTH
            if self.hp and self.health > 40:
                pictures.draw(frame, "bar_hp", 815, 309)
        elif self.there and self.news and self.here < self.full / self.hurt + 8:
            pictures.draw(frame, f"news_{self.news}", W - 200, H - 60)
        if self.popup and self.there and self.health == 0:
            frame[:] = vision.draw_amulet_popup(frame)

    def clicked(self, x, y):
        if self.popup and y > H * 0.4:
            self.popup = False


@pytest.fixture
def lair(make_game):
    return lambda *a, **k: Lair(make_game, *a, **k)


PLACES = {
    "king beetle": (bosses.KingBeetleTask, "king", (H - 100, bosses.KingBeetleTask.FLOOR)),
    "tunnel bear": (bosses.TunnelBearTask, "tunnel", (20, bosses.TunnelBearTask.WALLS[0])),
    "stump snail": (bosses.StumpSnailTask, None, None),
    "commando chick": (bosses.CommandoChickTask, "chick", None),
    "coconut crab": (bosses.CoconutCrabTask, "crab", None),
}


def at(lair, boss, **k):
    task, news, floor = PLACES[boss]
    k.setdefault("hurt", 2.0)
    place = lair(boss, news=news, **k)
    place.floor = floor
    place.popup = boss in ("king beetle", "stump snail")
    return place, task()


@pytest.mark.parametrize("boss", PLACES)
def test_beats_the_boss_once_and_waits_for_the_next(lair, clock, boss):
    place, task = at(lair, boss)
    game = place.game
    assert task.enabled(game) and task.due(game)
    task.run(game)
    assert game.stats.counters[f"boss {boss}"] == 1 and len(place.trips) == 1
    assert not place.popup                              # the old amulet was kept
    assert not game.inp.mouse_held and not game.inp.held
    clock.t += constants.MOB_COOLDOWNS[boss] - 600
    assert not task.due(game)
    clock.t += 600
    assert task.due(game)


@pytest.mark.parametrize("boss", PLACES)
def test_goes_again_after_dying(lair, boss):
    place, task = at(lair, boss, dies_at=25, hurt=2.0)
    task.run(place.game)
    assert len(place.trips) == 2 and place.game.stats.counters[f"boss {boss}"] == 1


@pytest.mark.parametrize("boss", PLACES)
def test_looks_again_later_for_a_boss_that_isnt_there(lair, clock, boss):
    place, task = at(lair, boss)
    place.there = place.popup = False
    task.run(place.game)
    assert len(place.trips) == 2                # not six times for the crab
    assert not any(k.startswith("boss") for k in place.game.stats.counters)
    again = min(2 * 3600, constants.MOB_COOLDOWNS[boss])
    clock.t += again - 60
    assert not task.due(place.game)
    clock.t += 60
    assert task.due(place.game)


@pytest.mark.parametrize("boss", ["king beetle", "tunnel bear"])
def test_not_in_the_lair_is_a_miss(lair, boss):
    place, task = at(lair, boss)
    place.floor = None
    task.run(place.game)
    assert len(place.trips) == 2 and place.game.stats.counters["missed stops"] == 1


@pytest.mark.parametrize("boss", ["king beetle", "tunnel bear", "coconut crab"])
def test_a_missed_message_is_no_matter(lair, boss):
    place, task = at(lair, boss)
    place.news = None
    task.run(place.game)
    assert place.game.stats.counters[f"boss {boss}"] == 1


@pytest.mark.parametrize("boss,minutes", [("stump snail", "snail_minutes"),
                                          ("commando chick", "chick_minutes")])
def test_leaves_in_time_and_comes_back(lair, clock, boss, minutes):
    cfg = Config()
    setattr(cfg.collect, minutes, 1)
    place, task = at(lair, boss, hurt=0.01, cfg=cfg)
    began = clock.t
    task.run(place.game)
    assert 60 <= clock.t - began < 3 * 60 and len(place.trips) == 1
    assert not task.due(place.game)
    clock.t += 30 * 60
    assert task.due(place.game)


def test_a_disconnect_or_mondo_ends_the_snail_for_now(lair):
    place, task = at(lair, "stump snail", hurt=0.01)
    place.game.interrupt_check = lambda: place.here > 60
    task.run(place.game)
    assert place.here < 90 and task.due(place.game)     # right after


def test_a_ripe_planter_is_no_snail(lair):
    place, task = at(lair, "stump snail", hurt=0.0)
    place.hp = False
    task.run(place.game)
    assert not any(k.startswith("boss") for k in place.game.stats.counters)


def test_no_honey_means_we_left_the_stump_field(lair):
    place, task = at(lair, "stump snail", hurt=0.0)
    place.full = 50.0
    paint = place.paint

    def no_honey(frame):
        paint(frame)
        frame[:34] = 120
        if place.here > 10:             # and he's out of view
            frame[300:336, 800:1000] = 120
    place.paint = no_honey
    task.run(place.game)
    assert len(place.trips) == 2 and place.game.stats.counters["boss stump snail (failed)"] == 1


def test_the_crabs_dance_takes_as_long_as_natros(lair, clock):
    place, task = at(lair, "coconut crab", hurt=0.0)
    task.fight = bosses.Fight(place.game, "crab")
    for _ in range(3):
        began = clock.t
        assert task._dance(place.game) is None
        assert clock.t - began == pytest.approx(24.0, abs=0.1)
        assert place.game.mover.offset == pytest.approx((0, -10), abs=0.5)


def test_waits_for_baby_love_if_asked(lair, clock):
    place, _ = at(lair, "king beetle")
    began = clock.t
    bosses.wait_for_baby_love(place.game)
    assert clock.t == began
    place.game.cfg.collect.boss_baby_love = True
    bosses.wait_for_baby_love(place.game)
    assert clock.t - began == pytest.approx(30, abs=1.5)
    paint, began = place.paint, clock.t
    place.paint = lambda f: (paint(f), pictures.draw(f, "baby_love", 380, 67))
    bosses.wait_for_baby_love(place.game)
    assert clock.t == began


# --------------------------------------------------------------- around them
def test_bosses_are_off_until_switched_on_and_have_a_way_there(make_game):
    cfg = Config()
    game = make_game(cfg, builtin_routes=True)
    tasks = [t for t in Scheduler(game).tasks if isinstance(t, bosses.BossTask)]
    assert {t.name for t in tasks} == set(constants.BOSSES) == set(cfg.collect.bosses)
    assert not any(t.enabled(game) for t in tasks)
    cfg.collect.bosses = dict.fromkeys(constants.BOSSES, True)
    for cfg.character.move_method in ("walk", "cannon"):
        assert all(t.enabled(game) for t in tasks)
    assert not any(rounds.round_config(cfg, ["rose"], 3).collect.bosses.values())


def test_mobs_come_back_sooner_with_the_bonus():
    assert constants.mob_cooldown("king beetle") == 24 * 3600
    assert constants.mob_cooldown("king beetle", 25) == 18 * 3600


@pytest.mark.parametrize("walkspeed,first", [(28.0, 5.5), (36.0, 4.5)])
def test_the_climb_to_the_chick_goes_by_our_speed(make_game, walkspeed, first):
    cfg = Config()
    cfg.character.walkspeed, cfg.character.move_method = walkspeed, "walk"
    game = make_game(cfg, builtin_routes=True)
    walked, hold = [], game.mover.hold
    game.mover.hold = lambda keys, s: (walked.append(round(s * walkspeed / 4, 2)), hold(keys, s))
    game.travel("boss_commando chick", from_reset=False)
    assert walked.count(first) == 1


def test_a_boss_can_be_tried_like_any_stop():
    cfg, timers = rounds.stops_config(Config(), ["king beetle"])
    assert timers == {"king beetle": "mob:king beetle"} and cfg.collect.bosses["king beetle"]


# ------------------------------------------------- what went wrong live (Dec 24)
def test_dying_to_the_bear_is_never_a_kill(lair, clock):
    """His fur, or something as dark, stayed in view when we died: we stepped
    back again and again without a look, and the message was gone by then."""
    w, task = at(lair, "tunnel bear", hurt=0.0, dies_at=10.0)
    paint = w.paint

    def dark_too(frame):
        paint(frame)
        if 6 < w.here:
            frame[60:120, 400:500] = task.FUR
            if w.here > 14:             # the message has gone
                frame[-80:, -240:] = 60
    w.paint = dark_too
    walk = w.game.walk_steps
    w.game.walk_steps = lambda steps, *a: (walk(steps, *a), clock.sleep(0.5))
    task.tries = 1
    task.run(w.game)
    assert not w.game.stats.counters["boss tunnel bear"]
    assert w.game.stats.counters["boss tunnel bear (failed)"] == 1


def test_a_look_that_takes_long_is_not_long_without_him(lair, clock):
    w, task = at(lair, "king beetle")
    fight = bosses.Fight(w.game, gone=15.0)
    w.arrived = w.game.control.now()
    assert fight.find() == "found"
    w.there = False
    clock.sleep(20)
    assert fight.look() is None and fight.unseen <= 1.0
    assert fight.wait(16) == "dead"


def test_the_crab_that_killed_us_is_not_absent(lair):
    w, task = at(lair, "coconut crab", hurt=0.0, dies_at=5.0)
    travel = w.game.travel

    def gone_later(name, **k):
        w.there = not w.trips
        return travel(name, **k)
    w.game.travel = gone_later
    task.run(w.game)
    assert len(w.trips) == task.tries
    assert w.game.stats.counters["boss coconut crab (failed)"] == 1


def test_the_snail_in_view_without_honey_is_fought_on(lair):
    w, task = at(lair, "stump snail", hurt=0.0)
    w.game.cfg.collect.snail_minutes = 3
    paint = w.paint

    def no_honey(frame):
        paint(frame)
        frame[:34] = 60
    w.paint = no_honey
    task.run(w.game)
    assert len(w.trips) == 1
    assert w.game.control.now() - w.arrived > 170


def test_every_task_runs_at_a_higher_priority(make_game, monkeypatch):
    """At normal priority a look took up to 6 s, and the Tunnel Bear had us (live, Dec 24)."""
    had, during = [], []
    monkeypatch.setattr(priority, "_set", lambda to: had.append(to))
    task = bosses.TunnelBearTask()
    task.enabled = task.due = lambda game: True
    task.run = lambda game: during.append(had[-1])
    Scheduler(make_game(), [task]).step()
    assert during == [priority.ABOVE_NORMAL] and had[-1] is None
