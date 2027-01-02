"""Items used from the hotbar while gathering."""

import pytest

from bssmacro.fielditems import ITEMS, lasts
from bssmacro.config import FieldItem, Config, FieldSlot, HotbarSlot
from bssmacro.tasks.gather import GatherTrip

from .conftest import blank_frame, draw_backpack
from .test_fieldboost import MINUTE, draw_tile


class Field:
    """A trip to Pine Tree with these items, as (item, slot, again)."""

    def __init__(self, make_game, *items, seen=False, only_boosted=True, **settings):
        cfg = Config()
        cfg.gather.fields = [FieldSlot(name="pine tree")]
        cfg.field_items.enabled, cfg.field_items.only_boosted = True, only_boosted
        cfg.field_items.items = [FieldItem(*i) for i in items]
        for name, value in settings.items():
            setattr(cfg.collect, name, value)
        assert not cfg.validate()
        self.seen = seen
        self.game = make_game(cfg, frame_fn=self.frame)
        self.start = self.game.control.now()

    def frame(self):
        frame = draw_backpack(blank_frame(), 20)
        return draw_tile(frame, 2, "pine tree") if self.seen else frame

    def boost(self, field="pine tree", minutes=15):
        self.game.boosted_field = field
        self.game.boost_until = self.game.control.now() + minutes * MINUTE
        return self

    def gather(self, minutes, field="pine tree"):
        """The minutes at which each slot was pressed."""
        now, out = self.game.control.now, []
        end = now() + minutes * MINUTE
        while now() < end:
            before = len(self.game.inp.pressed_keys())
            self.game.field_items.in_field(field, self.game.grab())
            out += [(k, round((now() - self.start) / MINUTE))
                    for k in self.game.inp.pressed_keys()[before:]]
            self.game.control.sleep(1.0)
        return out


def test_off_until_switched_on(make_game):
    field = Field(make_game, ("oil", 3)).boost()
    field.game.cfg.field_items.enabled = False
    assert field.gather(5) == [] and not Config().field_items.enabled


def test_in_any_field_boosted_or_not(make_game):
    assert not Config().field_items.only_boosted
    field = Field(make_game, ("blue extract", 3, True), ("enzymes", 4), only_boosted=False)
    assert field.gather(15) == [("3", 0), ("4", 0), ("3", 10)]
    # Another field, and a boost in between, change nothing about it.
    field.boost("rose")
    assert field.gather(20, "rose") == [("3", 20), ("3", 30)]
    # After the next Start the other is used once more.
    field.game.field_items = type(field.game.field_items)(field.game)
    assert field.gather(4, "rose") == [("4", 35)]


def test_only_in_a_boosted_field_if_thats_on(make_game):
    field = Field(make_game, ("oil", 3, True))
    assert field.gather(3) == []
    field.boost("rose")
    assert field.gather(3) == []
    assert field.gather(3, "rose") == [("3", 6)]


def test_another_once_the_buff_is_over_if_thats_on(make_game):
    field = Field(make_game, ("blue extract", 3, True), ("enzymes", 4)).boost(minutes=25)
    assert field.gather(40) == [("3", 0), ("4", 0), ("3", 10), ("3", 20)]
    # A new boost: what's used once in each goes in again.
    field.boost()
    assert field.gather(5) == [("3", 40), ("4", 40)]


def test_a_boost_renewed_while_were_away_is_the_same_one(make_game):
    field = Field(make_game, ("oil", 3)).boost()
    assert field.gather(14) == [("3", 0)]
    field.game.control.sleep(2 * MINUTE)
    field.boost()
    assert field.gather(14) == []


def test_not_for_the_last_seconds_of_a_boost(make_game):
    field = Field(make_game, ("oil", 3, True), ("stinger", 4, True)).boost(minutes=10.5)
    used = field.gather(12)
    assert used.count(("3", 0)) == 1 and [k for k, _ in used].count("3") == 1
    assert [k for k, _ in used].count("4") >= 19        # every 30 seconds


def test_a_smoothie_isnt_mixed_with_what_it_replaces(make_game):
    field = Field(make_game, ("blue extract", 3, True), ("super smoothie", 4),
                  ("marshmallow bee", 5, True)).boost(minutes=45)
    assert sorted(field.gather(45)) == [("3", 20), ("3", 30), ("3", 40), ("4", 0), ("5", 0), ("5", 30)]


def test_a_smoothie_waits_for_the_extract_thats_on_and_then_goes_first(make_game):
    field = Field(make_game, ("blue extract", 3, True)).boost(minutes=45)
    field.gather(5)
    field.game.cfg.field_items.items.append(FieldItem("super smoothie", 4))
    assert field.gather(30) == [("4", 10), ("3", 30)]


def test_a_balloon_waits_for_its_cooldown(make_game):
    assert Field(make_game, ("pink balloon", 3, True)).boost().gather(14) == [("3", 0), ("3", 5), ("3", 10)]


def test_no_more_than_so_many_a_day(make_game):
    field = Field(make_game, ("stinger", 3, True, 4)).boost()
    assert len(field.gather(10)) == 4
    field.game.control.sleep(24 * 3600)
    field.boost()
    assert len(field.gather(10)) == 4


def test_sees_a_boost_that_someone_else_made(make_game):
    field = Field(make_game, ("oil", 3, True), seen=True)
    assert field.gather(1) == [("3", 0)]
    field.seen = False                  # its tile has drained too far to tell
    assert field.gather(20) == [("3", 10)]


def test_staying_longer_than_a_boost_lasts_isnt_a_boost(make_game):
    field = Field(make_game, ("oil", 3, True), boost_minutes=30).boost(minutes=30)
    assert field.gather(30) == [("3", 0), ("3", 10)]


def test_remembers_a_buff_over_a_restart(make_game):
    field = Field(make_game, ("super smoothie", 3, True)).boost()
    field.gather(2)
    type(field.game.state).load(field.game.state)
    field.game.field_items = type(field.game.field_items)(field.game)
    assert field.gather(10) == []


def test_a_trip_uses_them(make_game):
    field = Field(make_game, ("oil", 3), only_boosted=False)
    trip = GatherTrip(field.game, field.game.cfg.gather.fields[0])
    for _ in range(10):
        field.game.control.sleep(0.5)
        trip.check()
    assert field.game.stats.counters["used oil"] == 1
    assert field.game.inp.pressed_keys().count("3") == 1


def test_says_whats_wrong_with_the_list():
    def wrong(*items, change=lambda cfg: None):
        cfg = Config()
        cfg.field_items.enabled = True
        cfg.field_items.items = [FieldItem(*i) for i in items]
        change(cfg)
        return " ".join(cfg.validate())
    assert "at least one" in wrong() and "at least one" in wrong(("none",))
    assert "slot of your oil" in wrong(("oil",))
    assert "slot of your oil" in wrong(("oil", 8))
    assert "doesn't know how long 'milk'" in wrong(("milk", 3))
    assert "twice" in wrong(("oil", 3), ("oil", 4))
    assert "both oil and glue" in wrong(("oil", 3), ("glue", 3))
    assert "the sprinkler and oil" in wrong(("oil", 1), change=lambda c: setattr(c.gather, "sprinkler", "basic"))
    assert "under Hotbar items and oil" in wrong(
        ("oil", 3), change=lambda c: setattr(c, "hotbar", [HotbarSlot(slot=3, enabled=True)]))

    def dice(cfg):
        cfg.field_boost.enabled, cfg.field_boost.dice_slot = True, 3
    assert "Field Dice and oil" in wrong(("oil", 3), change=dice)
    assert not wrong(("oil", 4), change=dice)


def test_settings_are_kept():
    cfg = Config()
    cfg.field_items.items = [FieldItem("oil", 3, True, 5)]
    assert Config.from_dict(cfg.to_dict()).field_items == cfg.field_items


@pytest.mark.parametrize("name", ITEMS)
def test_every_item_has_a_time_and_covers_known_ones(name):
    assert ITEMS[name].lasts >= 30 and lasts(name)
    assert set(ITEMS[name].covers) <= set(ITEMS)
