"""Auto Field Boost, against a pretend buff bar that drains like the game's."""

import numpy as np
import pytest

from bssmacro import constants
from bssmacro.config import Config, FieldSlot
from bssmacro.core import pictures
from bssmacro.core.buffs import TILE, TILE_TOP
from bssmacro.core.routes import Route
from bssmacro.tasks import fieldboost
from bssmacro.tasks.collect import BoosterTask
from bssmacro.tasks.gather import GatherTrip

from .conftest import blank_frame, draw_backpack

MINUTE = 60.0


def draw_tile(frame, place, field, left=1.0, ground=(0xD0, 0xBE, 0x58)):
    """A field's boost in the buff bar with this share of its time left."""
    x = place * TILE
    frame[TILE_TOP:TILE_TOP + TILE, x:x + TILE] = ground
    picture, _ = pictures.load(f"boost_{field.replace(' ', '')}")
    h, w = picture.shape[:2]
    frame[TILE_TOP + 4:TILE_TOP + 4 + h, x + 1:x + 1 + w] = picture
    gone = round(TILE * (1 - left))
    frame[TILE_TOP:TILE_TOP + gone, x:x + TILE] //= 2       # what's over is darker
    return frame


class Hotbar:
    """The game's side of it: slot 3 has dice, slot 4 Glitter."""

    def __init__(self, make_game, dice=(), **settings):
        cfg = Config()
        cfg.gather.fields = [FieldSlot(name="pine tree")]
        cfg.field_boost.enabled = True
        for name, value in settings.items():
            setattr(cfg.field_boost, name, value)
        self.dice, self.boosts, self.glitter_at = iter(dice), {}, float("-inf")
        self.used = {"dice": 0, "glitter": 0}
        self.game = make_game(cfg, frame_fn=self.frame)
        press = self.game.inp.press

        def pressed(key, **how):
            press(key, **how)
            now = self.game.control.now()
            if key == "3" and (field := next(self.dice, None)):
                self.boosts[field] = now
                self.used["dice"] += 1
            if key == "4" and now - self.glitter_at > 905:
                self.boosts["pine tree"] = self.glitter_at = now
                self.used["glitter"] += 1
        self.game.inp.press = pressed

    def frame(self):
        frame = draw_backpack(blank_frame(), 20)
        for i, (field, at) in enumerate(self.boosts.items()):
            left = 1 - (self.game.control.now() - at) / 900
            if left > 0:
                draw_tile(frame, i, field, left)
        return frame

    def gather(self, minutes, field="pine tree"):
        end = self.game.control.now() + minutes * MINUTE
        while self.game.control.now() < end:
            self.game.field_boost.in_field(field, self.game.grab())
            self.game.control.sleep(1.0)
        return self

    @property
    def pressed(self):
        return [k for k in self.game.inp.pressed_keys() if k in "34"]


@pytest.mark.parametrize("field", constants.FIELDS)
def test_knows_a_new_boost_of_every_field_from_an_old_one(field):
    assert fieldboost.new_boosts(draw_tile(blank_frame(), 3, field)) == {field}
    assert fieldboost.new_boosts(draw_tile(blank_frame(), 3, field, left=0.6)) == set()
    winds = draw_tile(blank_frame(), 3, field, ground=(0xC0, 0xCC, 0xD2))
    assert fieldboost.new_boosts(winds) == set()
    assert fieldboost.new_boosts(blank_frame()) == set()


def test_off_until_switched_on_and_then_only_with_something_to_use(make_game):
    cfg = Config()
    assert not cfg.field_boost.enabled and not cfg.validate()
    bar = Hotbar(make_game, dice=["pine tree"], enabled=False, dice_slot=3, glitter_slot=4)
    assert bar.gather(1).pressed == []
    cfg.field_boost.enabled = True
    assert any("Auto Field Boost needs" in p for p in cfg.validate())
    cfg.field_boost.dice_slot = 3
    assert not cfg.validate()
    cfg.field_boost.glitter_slot = 3
    assert any("one each" in p for p in cfg.validate())
    cfg.field_boost.glitter_slot = cfg.gather.sprinkler_slot
    assert any("sprinkler's" in p for p in cfg.validate())


def test_rolls_until_its_own_field_comes_up_and_no_further(make_game):
    bar = Hotbar(make_game, dice=["rose", "clover", "rose", "pine tree", "rose"], dice_slot=3)
    bar.gather(5)
    assert bar.used["dice"] == 4 and bar.game.field_boost.on("pine tree")
    assert bar.game.stats.counters["field dice used"] == 4


def test_dice_and_glitter_take_turns_before_the_boost_is_over(make_game):
    bar = Hotbar(make_game, dice=["pine tree"] * 9, dice_slot=3, glitter_slot=4)
    start, seen = bar.game.control.now(), []
    boosted = bar.game.field_boost._boosted
    bar.game.field_boost._boosted = lambda by: (
        seen.append((by, round((bar.game.control.now() - start) / MINUTE, 1))), boosted(by))
    bar.gather(45)
    assert [by for by, _ in seen] == ["dice", "glitter", "dice", "glitter"]
    gaps = np.diff([at for _, at in seen])
    assert (gaps >= 12.4).all() and (gaps < 13).all()       # never lapsed
    assert bar.used == {"dice": 2, "glitter": 2}


def test_dice_alone_wait_until_the_boost_is_over(make_game):
    """As Revolution: another dice doesn't stack on the last."""
    bar = Hotbar(make_game, dice=["pine tree"] * 9, dice_slot=3)
    assert bar.gather(14.5).used["dice"] == 1
    assert bar.gather(1).used["dice"] == 2


def test_never_uses_more_than_the_limit_a_day_not_even_after_a_restart(make_game):
    bar = Hotbar(make_game, dice=["rose"] * 99, dice_slot=3, dice_limit=7)
    bar.gather(5)
    assert bar.pressed == ["3"] * 7
    bar.game.state.load()
    bar.game.field_boost = fieldboost.FieldBoost(bar.game)
    assert len(bar.gather(5).pressed) == 7
    bar.game.control.sleep(24 * 60 * MINUTE)
    assert len(bar.gather(5).pressed) == 14


def test_glitter_goes_on_once_the_dice_are_used_up(make_game):
    bar = Hotbar(make_game, dice=["rose"] * 99, dice_slot=3, dice_limit=6, glitter_slot=4)
    assert bar.gather(3).used == {"dice": 6, "glitter": 1}


def test_no_more_dice_when_they_do_nothing(make_game):
    """None left, another slot, or a buff bar we can't read. Glitter goes on."""
    bar = Hotbar(make_game, dice=[], dice_slot=3, dice_limit=0)
    told = []
    bar.game.notify = lambda title, *a, **k: told.append(title)
    bar.gather(30)
    assert bar.pressed == ["3"] * fieldboost.BLIND_ROLLS
    assert told == ["Auto Field Boost"]
    bar.game.cfg.field_boost.glitter_slot = 4
    assert bar.gather(1).used == {"dice": 0, "glitter": 1}


def test_glitter_that_does_nothing_is_tried_again_later_and_then_left(make_game):
    bar = Hotbar(make_game, glitter_slot=4, glitter_limit=0)
    bar.glitter_at = float("inf")
    bar.gather(10)
    assert len(bar.pressed) == fieldboost.GLITTER_TRIES
    bar.gather(60)
    assert len(bar.pressed) == 2 * fieldboost.GLITTER_TRIES


def test_stops_after_the_hours_given(make_game):
    bar = Hotbar(make_game, dice=["pine tree"] * 99, dice_slot=3, stop_after_hours=1.0)
    assert bar.gather(180).used["dice"] == 4 and "hours" in bar.game.field_boost.stopped


def test_only_for_the_first_field(make_game):
    bar = Hotbar(make_game, dice=["pine tree"] * 9, dice_slot=3, glitter_slot=4)
    assert bar.gather(2, field="rose").pressed == []


def test_it_runs_while_gathering(make_game):
    bar = Hotbar(make_game, dice=["rose", "pine tree"], dice_slot=3)
    trip = GatherTrip(bar.game, bar.game.cfg.gather.fields[0])
    for _ in range(5):
        bar.game.control.sleep(2.1)
        trip.check()
    assert bar.used["dice"] == 2 and bar.game.field_boost.on("pine tree")


def test_at_the_hive_dice_are_rolled_and_glitter_ends_the_wait_for_the_balloon(make_game):
    bar = Hotbar(make_game, dice=["pine tree"], dice_slot=3, glitter_slot=4)
    boost, game = bar.game.field_boost, bar.game
    assert not boost.at_hive(game.grab()) and bar.used["dice"] == 1
    game.control.sleep(fieldboost.EVERY + 0.1)
    assert not boost.at_hive(game.grab()) and boost.on("pine tree")
    game.control.sleep(13 * MINUTE)
    start = game.control.now()
    game._convert_balloon(600)
    assert game.control.now() - start < 3 and bar.used["glitter"] == 0
    game.quest_field = "rose"           # Glitter wouldn't help there
    assert not boost.at_hive(game.grab())


def test_the_free_booster_goes_first_and_dice_follow_if_it_picks_another_field(make_game, monkeypatch):
    bar = Hotbar(make_game, dice=["pine tree"] * 9, dice_slot=3, use_booster=True)
    game, task = bar.game, BoosterTask("blue field booster")
    assert not task.enabled(game)       # no way there: it mustn't hold up the dice
    assert game.field_boost.due() == "dice"
    for name in ("booster_blue field booster", "hive_to_bamboo", "hive_to_pine tree"):
        Route(name=name, steps=[{"wait": 0.1}]).save(game.routes.directory)
    game.routes.reload()
    assert game.field_boost.due() == "booster" and task.enabled(game) and task.due(game)
    assert not BoosterTask("red field booster").enabled(game)
    monkeypatch.setattr("bssmacro.tasks.collect.take", lambda *a: True)
    monkeypatch.setattr(BoosterTask, "_read_boost", staticmethod(lambda game: "bamboo"))
    assert task.use(game)
    game.state.mark(task.key)
    assert game.boosted_field is None and game.field_boost.due() == "dice"
    bar.gather(1)
    assert bar.used["dice"] == 1 and not task.enabled(game)
    monkeypatch.setattr(BoosterTask, "_read_boost", staticmethod(lambda game: "pine tree"))
    game.control.sleep(45 * MINUTE)
    assert task.due(game) and task.use(game)
    game.state.mark(task.key)
    assert game.field_boost.on("pine tree") and game.field_boost.due() is None
