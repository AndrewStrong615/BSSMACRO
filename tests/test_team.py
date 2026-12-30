"""Several accounts: the line between them, over real connections, and what each does for
the others. Set RELAY_SITE to the address of `npx wrangler dev` in site/ to try the
website's side of it too."""

import os
import socket
import time

import numpy as np
import pytest

from bssmacro import relay
from bssmacro.config import Config, FieldSlot, RelaySettings
from bssmacro.constants import FIELDS
from bssmacro.core import pinned
from bssmacro.engine import Engine
from bssmacro.game import RobloxLog
from bssmacro.relay import Person, Relay, Room
from bssmacro.scheduler import Scheduler
from bssmacro.tasks import bugs, vichop
from bssmacro.tasks.gather import TEAM_RESET_REASON, GatherTask, GatherTrip, LeaveField
from bssmacro.tasks.team import FollowTask, RoboBearTask
from bssmacro.team import Bee, Team, same_link, share_out, wanted

from . import test_hopping, test_vichop
from .conftest import blank_frame, draw_backpack
from .test_fieldboost import Hotbar

CODE = "ABCD-EFGH-JKMN"
LINK = "https://www.roblox.com/games/1?privateServerLinkCode=abc123"


# --------------------------------------------------------------- the line itself
def until(true, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if true():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture(params=["host"] + ["website"] * ("RELAY_SITE" in os.environ))
def lines(request, monkeypatch):
    """Opens lines; the first one hosts, unless they meet at a website."""
    monkeypatch.setattr(relay, "LOOK", 0.05)
    monkeypatch.setattr(relay, "RETRY", 0.1)
    code = relay.new_code()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    opened = []

    def line(name, card=None, code=code, mode=None):
        card = card if card is not None else {}
        mode = mode or ("website" if request.param == "website" else "join" if opened else "host")
        made = Relay(RelaySettings(mode=mode, name=name, code=code, address="127.0.0.1",
                                   site=os.environ.get("RELAY_SITE", ""), port=port),
                     lambda: dict(card))
        opened.append(made)
        made.open()
        return made

    yield line
    for made in opened:
        made.close()


def names(line):
    return [p.name for p in line.people()]


def test_accounts_see_each_other_and_what_changes(lines):
    card = {"field": "rose"}
    main, one = lines("Main", card), lines("One", {"field": "clover"})
    assert until(lambda: names(main) == ["One"] and names(one) == ["Main"])
    two = lines("Two")
    assert until(lambda: names(main) == ["One", "Two"] and names(two) == ["Main", "One"])
    assert {p.card["field"] for p in two.people() if p.card} == {"rose", "clover"}
    began = time.monotonic()
    card["field"] = "pepper"
    assert until(lambda: one.people()[0].card["field"] == "pepper"
                 and two.people()[0].card["field"] == "pepper")
    assert time.monotonic() - began < 2             # nobody waits for the next question
    assert abs(one.people()[0].ago(time.time())) < 1
    two.close()
    assert until(lambda: names(main) == ["One"])


def test_a_name_can_only_be_used_once_and_the_code_has_to_be_right(lines):
    main = lines("Main")
    assert until(lambda: main.connected)
    twin = lines("main")
    assert until(lambda: "called" in twin.problem) and not names(main)
    if main.host:                                   # at a website they'd just never meet
        stranger = lines("Stranger", code="ABCD-EFGH-JKMP")
        assert until(lambda: "code" in stranger.problem) and not stranger.connected


def test_a_line_comes_back_once_the_host_does(lines, monkeypatch):
    main = lines("Main")
    if not main.host:
        pytest.skip("the website is always there")
    one = lines("One")
    assert until(lambda: names(one) == ["Main"])
    main.close()
    assert until(lambda: "Can't reach" in one.problem)
    again = lines("Main", mode="host")
    assert until(lambda: not again.problem and names(again) == ["One"] and not one.problem, 12)


@pytest.mark.parametrize("change, says", [
    ({"name": " "}, "name"), ({"code": "ABC"}, "code"), ({"mode": "join"}, "address"),
    ({"mode": "join", "address": "http://a b"}, "address"),
    ({"mode": "website", "site": "http://example.com"}, "website")])
def test_what_is_missing_is_said(change, says):
    line = Relay(RelaySettings(**{"mode": "host", "name": "Main", "code": CODE, "port": 0,
                                  **change}), dict)
    line.open()
    assert says in line.problem and not line.connected and not line.people()


def test_new_settings_open_a_new_line_on_the_same_port(monkeypatch):
    monkeypatch.setattr(Relay, "_shared", None)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        settings = RelaySettings(mode="host", name="Main", code=CODE, port=s.getsockname()[1])
    first = Relay.for_settings(settings, dict)
    assert Relay.for_settings(settings, dict) is first and until(lambda: first.connected)
    settings.name = "Other"
    second = Relay.for_settings(settings, dict)
    assert second is not first and until(lambda: second.connected) and not second.problem
    settings.mode = "off"
    assert Relay.for_settings(settings, dict) is None


def test_a_second_host_on_a_pc_is_refused(lines):
    main = lines("Main")
    if not main.host:
        pytest.skip("nobody hosts")
    second = lines("Other", mode="host")
    assert "taken" in second.problem


def test_who_is_silent_is_gone_and_late_cards_are_ignored():
    t = [0.0]
    room = Room(lambda: t[0])

    def visit(who, n, **card):
        return room.visit({"id": who, "name": who, "n": n, "card": card, "now": 100.0 + t[0]})
    visit("a", 5, field="rose")
    visit("a", 4, field="clover")
    (a,) = visit("b", 1)["people"]
    assert a["card"] == {"field": "rose"}
    t[0] = 50.0
    visit("b", 2)
    t[0] = 70.0
    assert visit("b", 3)["people"] == []


def test_codes():
    code = relay.new_code()
    assert len(relay.plain(code)) == relay.CODE and code != relay.new_code()
    assert relay.room_of(code) == relay.room_of(code.lower().replace("-", " "))
    assert relay.plain(code) not in relay.room_of(code).upper()


# --------------------------------------------------------------- pretend others
class Others:
    """In place of the line: whoever a test puts there."""

    def __init__(self, *people):
        self.there = list(people)

    def people(self):
        return self.there


def account(name, ahead=0.0, **card):
    return Person(name, {"running": True, **card}, ahead)


def join_in(game, *people, name="Me"):
    game.cfg.relay.name = name
    game.team.relay = Others(*people)
    return game.team.relay


def helping(job="tad sync", field_boosted=None, server=None, left=600, **card):
    if field_boosted:
        card["boost"] = {"field": field_boosted, "until": time.time() + left}
    return account("Main", roles={job: "main"}, server=server, **card)


@pytest.fixture
def helper(make_game):
    def make(job="tad sync", **settings):
        cfg = Config()
        cfg.gather.fields = [FieldSlot(name="sunflower"), FieldSlot(name="rose")]
        part = cfg.tad_sync if job == "tad sync" else cfg.robo_bear
        part.enabled, part.role = True, "helper"
        for key, value in settings.items():
            setattr(part, key, value)
        game = make_game(cfg, builtin_routes=True)
        return game
    return make


# --------------------------------------------------------------- Tad Sync
def test_a_helper_gathers_where_the_main_account_is_boosted(helper):
    game = helper()
    task = GatherTask()
    assert task.next_slot(game).name == "sunflower"
    there = join_in(game, helping(field_boosted="pine tree"))
    assert task.next_slot(game).name == "pine tree"
    there.there = [helping(field_boosted="pine tree", left=-5)]     # it's over
    assert task.next_slot(game).name == "rose"
    there.there = [account("Main", ahead=700, roles={"tad sync": "main"},   # ... by its own clock
                           boost={"field": "pine tree", "until": time.time() + 600})]
    assert game.team.field() is None
    there.there = [helping(field_boosted="pine tree", orders={"Me": {"field": "bamboo"}})]
    assert task.next_slot(game).name == "bamboo"        # sent there by hand
    there.there = [helping("robo bear", field_boosted="pine tree")]
    assert game.team.field() is None


@pytest.mark.parametrize("reset", [True, False])
def test_a_helper_leaves_its_field_for_the_boosted_one(helper, reset):
    game = helper(reset_to_field=reset)
    there = join_in(game, helping())
    trip = GatherTrip(game, FieldSlot(name="sunflower"))
    trip.check(force=True)
    there.there = [helping(field_boosted="sunflower")]
    trip.check(force=True)
    there.there = [helping(field_boosted="pine tree")]
    with pytest.raises(LeaveField) as left:
        trip.check(force=True)
    assert (left.value.reason == TEAM_RESET_REASON) == reset == (not trip.walks_home)


def test_a_helper_stays_out_of_fields_it_is_too_small_for(helper):
    game = helper()
    game.cfg.character.hive_bees = 12
    join_in(game, helping(field_boosted="pepper"))
    assert game.team.field() is None and game.team.field() is None
    assert GatherTask().next_slot(game).name == "sunflower"


@pytest.mark.parametrize("card", [
    {"roles": 5}, {"roles": {"tad sync": "main"}, "boost": 5},
    {"roles": {"tad sync": "main"}, "boost": {"field": ["rose"], "until": time.time() + 99}},
    {"roles": {"tad sync": "main"}, "boost": {"field": "moon", "until": time.time() + 99}},
    {"roles": {"tad sync": "main"}, "orders": {"Me": {"field": {}, "reset": "now"}}},
    {"roles": {"tad sync": "main"}, "server": {"id": "x&placeId=5"}},
    {"roles": {"tad sync": "main"}, "server": {"id": 7, "link": [1]}, "been": 3}])
def test_nonsense_from_another_account_does_nothing(helper, card):
    game = helper()
    join_in(game, account("Main", **card))
    team = game.team
    assert team.field() is None and not team.told_to_reset() and team.server_wanted() is None
    assert team.been() == set() and team.next_bee() is None


def test_the_boost_is_told_once_and_not_all_the_time(make_game, clock):
    game = make_game()
    game.cfg.tad_sync.enabled = True
    game.team.playing = lambda: True
    assert "boost" not in game.team.card()
    game.boosted_field, game.boost_until = "clover", clock.t + 900
    card = game.team.card()
    assert card["boost"]["field"] == "clover" and 890 < card["boost"]["until"] - time.time() <= 900
    assert game.team.card() == card
    game.boost_until += 600
    assert game.team.card() != card
    clock.t += 5000
    assert "boost" not in game.team.card()


def test_auto_field_boosts_field_is_told_too(make_game):
    bar = Hotbar(make_game, ["rose", "pine tree"], dice_slot=3)
    bar.game.cfg.tad_sync.enabled = True
    bar.game.team.playing = lambda: True
    assert "boost" not in bar.game.team.card()
    bar.gather(1)
    assert bar.game.team.card()["boost"]["field"] == "pine tree"


class Sparkling(Hotbar):
    """A booster has just boosted pine tree, and Tad Sync's Glitter goes on top."""

    def __init__(self, make_game, **settings):
        super().__init__(make_game, enabled=False, glitter_slot=4)
        tad = self.game.cfg.tad_sync
        tad.enabled = tad.glitter_extend = True
        for name, value in settings.items():
            setattr(tad, name, value)
        now = self.game.control.now()
        self.game.boosted_field, self.game.boost_until = "pine tree", now + 900
        self.boosts["pine tree"] = now


def test_glitter_extends_a_boost_just_before_it_ends(make_game):
    bar = Sparkling(make_game)
    bar.gather(13.5)
    assert not bar.pressed
    bar.gather(1.4)
    assert bar.used["glitter"] == 1
    assert bar.game.boost_until - bar.game.control.now() > 800      # so we, and helpers, stay
    assert bar.game.field_boost._used("glitter") == 1


@pytest.mark.parametrize("why, change", [
    ("another field", lambda b: b.game.cfg.tad_sync.glitter_fields.append("rose")),
    ("a helper", lambda b: setattr(b.game.cfg.tad_sync, "role", "helper")),
    ("off", lambda b: setattr(b.game.cfg.tad_sync, "glitter_extend", False)),
    ("no slot", lambda b: setattr(b.game.cfg.field_boost, "glitter_slot", 0)),
    ("used up", lambda b: setattr(b.game.cfg.field_boost, "glitter_limit", 1) or
     b.game.field_boost._count("glitter"))])
def test_no_glitter_when_it_should_not_be_used(make_game, why, change):
    bar = Sparkling(make_game)
    change(bar)
    assert not bar.gather(15).pressed, why


def test_stays_in_the_field_for_the_glitter_if_asked(make_game, clock):
    bar = Sparkling(make_game, glitter_stay=True)
    boost = bar.game.field_boost
    assert not boost.keeps_us("pine tree")
    clock.t += 900 - 100
    assert boost.keeps_us("pine tree") and not boost.keeps_us("rose")
    trip = GatherTrip(bar.game, FieldSlot(name="pine tree", gather_minutes=0.5))
    clock.t += 40
    trip.check(force=True)
    bar.game.cfg.tad_sync.glitter_stay = False
    with pytest.raises(LeaveField):
        trip.check(force=True)


# --------------------------------------------------------------- the main one's server
def test_a_helper_follows_to_the_main_accounts_server(helper, monkeypatch, clock):
    game, went = helper(), []
    monkeypatch.setattr(game, "join_server", lambda s, t: went.append(s) or s != "full")
    monkeypatch.setattr(game, "ensure_hive", lambda: True)
    monkeypatch.setattr(game, "rejoin", lambda: went.append("home") or True)
    monkeypatch.setattr(game, "server", lambda: {"id": "a"})
    task = FollowTask()
    there = join_in(game, helping(server={"id": "a"}))
    assert task.enabled(game) and not task.due(game)
    there.there = [helping(server={"id": "b"})]
    assert task.due(game)
    task.run(game)
    assert went == ["b"]
    there.there = [helping(server={"id": "full"})]
    task.run(game)
    assert went == ["b", "full", "home"] and not task.due(game)
    clock.t += 301
    assert task.due(game)


def test_only_the_same_private_server_is_followed(helper):
    game = helper()
    join_in(game, helping(server={"link": same_link("abc123")}))
    assert game.team.server_wanted() is None            # we haven't got the link
    game.cfg.reconnect.private_server_link = LINK
    assert game.server() == {"link": same_link("abc123")} and game.team.server_wanted() is None
    game.join_url("elsewhere")
    assert game.server() == {"id": "elsewhere"}
    assert game.team.server_wanted() == {"link": same_link("abc123")}
    game.join_url()
    assert game.team.server_wanted() is None
    assert "abc123" not in str(game.team.card())


def test_robloxs_log_says_which_public_server_it_is(tmp_path, make_game):
    ids = [f"{n}" * 8 + "-0000-0000-0000-000000000000" for n in "12"]
    old, new = tmp_path / "a_Player_1.log", tmp_path / "b_Player_2.log"
    line = "2026-12-30T10:00:00Z [FLog::Output] ! Joining game '{}' place 1537690962 at 10.0.0.1\n"
    look = RobloxLog(tmp_path)
    assert look.server() is None
    old.write_text(line.format(ids[0]))
    os.utime(old, (1, 1))
    look = RobloxLog(tmp_path)
    look.EVERY = 0
    assert look.server() == ids[0]
    new.write_text("nothing yet\n" + line.format(ids[1])[:70])
    assert look.server() is None
    new.write_text("nothing yet\n" + line.format(ids[1]) + "x" * 500)
    assert look.server() == ids[1]
    game = make_game()
    game._roblox_log = look
    assert game.server() == {"id": ids[1]}


def test_a_helper_resets_once_when_told_to(helper, monkeypatch):
    game, resets = helper(), []
    monkeypatch.setattr(game, "reset_character", lambda: resets.append(1))
    main = make_leader(game.cfg)
    main.reset("Me")
    join_in(game, helping(orders=main.orders))
    task = FollowTask()
    assert task.due(game)
    task.run(game)
    assert resets == [1] and not task.due(game)
    old = {"Me": {"reset": time.time() - 100}}          # before we were there
    join_in(game, helping(orders=old))
    assert not task.due(game)


# --------------------------------------------------------------- Vic Hop
def test_a_searcher_finds_the_bee_and_leaves_it_to_the_main_account(make_game, monkeypatch):
    w = test_vichop.Below(make_game, monkeypatch, {"2": "rose", "3": None}, servers=4)
    w.game.cfg.vichop.role, w.game.team.playing = "searcher", lambda: True
    assert not w.task.due(w.game)                       # for nobody
    join_in(w.game, account("Main", roles={"vic hop": "main"}, been=["1"]))
    assert w.task.due(w.game) and w.task.interrupts(w.game)
    told, found = [], w.game.team.found_bee
    monkeypatch.setattr(w.game.team, "found_bee", lambda *bee: told.append(bee) or found(*bee))
    w.task.run(w.game)
    assert told == [("2", "rose")] and not w.attacks
    assert w.joined[:3] and "1" not in w.joined[:3]     # the main one has been there
    assert not w.game.stats.counters["vicious bees"]
    card = w.game.team.card()
    assert card["bee"]["server"] == "2" and "2" in card["been"]


def test_a_searcher_without_a_detector_leaves_once_it_is_attacked(make_game, monkeypatch):
    w = test_vichop.World(make_game, monkeypatch, {"1": "clover"}, servers=1)
    w.game.cfg.vichop.role = "searcher"
    join_in(w.game, account("Main", roles={"vic hop": "main"}))
    vichop.VicHopTask().run(w.game)
    assert w.game.team._bee["field"] == "clover" and not test_vichop.killed(w)


def bee(server, field, ago=10.0, name="Alt"):
    return account(name, roles={"vic hop": "searcher"},
                   bee={"server": server, "field": field, "at": time.time() - ago})


def test_the_main_account_gathers_until_a_bee_is_found_and_kills_it(make_game, monkeypatch):
    w = test_vichop.World(make_game, monkeypatch, {"3": "rose"})
    w.game.cfg.vichop.role = "main"
    w.game.cfg.reconnect.private_server_link = LINK
    home = []
    monkeypatch.setattr(w.game, "rejoin", lambda: home.append(1))
    task = vichop.VicHopTask()
    there = join_in(w.game, account("Alt", roles={"vic hop": "searcher"}))
    assert task.enabled(w.game) and not task.due(w.game) and not task.interrupts(w.game)
    there.there = [bee("3", "rose"), bee("4", "pepper", ago=200, name="Late")]
    assert task.due(w.game) and task.interrupts(w.game)
    task.run(w.game)
    assert w.joined == ["3"] and w.trips == ["rose"] and test_vichop.killed(w) == 1
    assert home and not task.due(w.game)                # not the same one again


def test_the_newest_bee_goes_first():
    cfg = Config()
    cfg.vichop.enabled, cfg.vichop.role = True, "main"
    team = Team(cfg)
    team.relay = Others(bee("1", "rose", 50), bee("2", "clover", 5, "Two"),
                        bee("5", "moon", 1, "Three"))
    assert team.next_bee() == Bee("2", "clover")
    team.take_bee(Bee("2", "clover"))
    assert team.next_bee() == Bee("1", "rose")


def test_the_main_account_may_hop_too(make_game, monkeypatch):
    w = test_vichop.World(make_game, monkeypatch, {"3": "rose", "9": "clover"}, servers=3)
    w.game.cfg.vichop.role, w.game.cfg.vichop.hop_meanwhile = "main", True
    there, join = join_in(w.game), w.game.join_server
    monkeypatch.setattr(w.game, "join_server", lambda server, seconds: (
        there.there.append(bee("9", "clover")) if len(w.joined) == 1 else None, join(server, seconds))[1])
    task = vichop.VicHopTask()
    assert task.due(w.game) and not task.interrupts(w.game)
    task.run(w.game)
    assert w.joined[2] == "9" and test_vichop.killed(w) == 2


# --------------------------------------------------------------- Mondo Hop
def test_searchers_fight_mondo_and_leave_the_loot(make_game, monkeypatch, clock):
    w = test_hopping.World(make_game, monkeypatch, clock)
    w.game.cfg.mondo_hop.role = "searcher"
    told = []
    monkeypatch.setattr(w.game.team, "met_mondo", lambda s: told.append(s))
    bugs.MondoHopTask().run(w.game)
    assert "0" not in w.fought and w.killed and not w.looted
    assert told[:4] == [w.joined[0], None, w.joined[1], None]


def test_the_main_account_joins_the_fight_that_began_first(make_game, monkeypatch, clock):
    w = test_hopping.World(make_game, monkeypatch, clock)
    w.game.cfg.mondo_hop.role = "main"

    def fight(name, server, ago):
        return account(name, roles={"mondo hop": "searcher"}, been=[server, "3"],
                       mondo={"server": server, "at": time.time() - ago})
    join_in(w.game, fight("One", "7", 20), fight("Two", "9", 90))
    bugs.MondoHopTask().run(w.game)
    assert w.fought[0] == "0" and w.joined[:2] == ["9", "7"]
    assert "3" not in w.joined and w.looted             # somebody was there already


# --------------------------------------------------------------- Robo Bear
def make_leader(cfg=None):
    cfg = cfg or Config()
    team = Team(cfg)
    return team


@pytest.mark.parametrize("quests, order, fields", [
    ([("rose", 0.1), ("pepper", 0.0)], "hard first", ["pepper", "rose"]),
    ([("rose", 0.1), ("pepper", 0.0)], "easy first", ["rose", "pepper"]),
    ([("rose", 0.1), ("pepper", 0.85)], "hard first", ["rose"]),
    ([("rose", 0.9), ("pepper", 0.85)], "hard first", ["pepper", "rose"]),
    ([], "hard first", [])])
def test_which_fields_robo_bears_helpers_go_to(quests, order, fields):
    assert wanted(quests, order, 80) == fields


def test_helpers_are_shared_out_and_stay_where_they_are_right():
    bees = dict.fromkeys("abc", 50)
    now = dict.fromkeys("abc", "")
    first = share_out(["pepper", "rose"], now, bees, 2)
    assert sorted(first.values()) == ["pepper", "pepper", "rose"]
    assert share_out(["pepper", "rose"], first, bees, 2) == first
    then = share_out(["rose"], first, bees, 2)          # pepper is done
    assert list(then.values()).count("rose") == 2
    assert share_out([], first, bees, 2) == first
    small = share_out(["pepper", "rose"], now, {**bees, "a": 20}, 2)
    assert small["a"] == "rose" and small["b"] == small["c"] == "pepper"
    assert share_out(["pepper"], {"a": "clover"}, {"a": 10}, 2) == {"a": "clover"}


class Challenge:
    """Robo Bear's quests, pinned to the edge of a field: (words, how full) a bar."""

    def __init__(self, make_game, title, *bars):
        cfg = Config()
        cfg.robo_bear.enabled = True
        self.title, self.bars, self.reads = title, list(bars), 0
        self.game = make_game(cfg, frame_fn=self.frame)
        self.game.read_text = self.read
        self.task = RoboBearTask()

    def frame(self):
        frame = draw_backpack(blank_frame(), 20)
        y, across = 180, pinned.ACROSS
        wide = across.stop - across.start
        frame[y:y + 20, across] = np.array(pinned.PALE[0]) + pinned.PALE[1] * frame[y, across]
        for i, (_, part) in enumerate(self.bars):
            top = y + pinned.TITLE + 23 * i
            for paint, start, end in ((pinned.RED, 0, wide), (pinned.GREEN, 0, round(part * wide))):
                frame[top:top + 20, across.start + start:across.start + end] = \
                    np.array(paint[0]) + paint[1] * 120.0
        return frame

    def read(self, image, timeout=20.0):
        self.reads += 1
        return "\n".join([self.title, *(words for words, _ in self.bars)])

    def go(self, *people):
        self.game.team.relay = Others(*people)
        self.task.run(self.game)
        return {name: order["field"] for name, order in self.game.team.orders.items()}


def alt(name, bees=50):
    return account(name, roles={"robo bear": "helper"}, bees=bees)


def test_reads_robo_bears_quests_and_sends_the_helpers(make_game):
    c = Challenge(make_game, "Robo Bear Challenge", ("Collect 5,000,000 Pollen from the Pepper Patch.", 0.1),
                  ("Collect 9,000,000 Blue Pollen.", 0.2), ("Collect 1,000,000 Pollen.", 0.0))
    assert c.task.enabled(c.game) and Scheduler(c.game).next_task().name == "robo bear"
    assert c.go(alt("A"), alt("B"), alt("C")) == {"A": "pepper", "B": "pepper", "C": "blue flower"}
    reads = c.reads
    c.bars[0] = c.bars[0][0], 0.9                       # nearly done: on to the next
    assert set(c.go(alt("A"), alt("B"), alt("C")).values()) == {"blue flower", "pepper"}
    assert c.reads == reads                             # how full they are needs no reading
    assert not c.game.inp.pressed_keys()                # the player plays


def test_quests_for_any_pollen_count_only_by_themselves(make_game):
    c = Challenge(make_game, "Robo Bear Challenge", ("Collect 1,000,000 Pollen.", 0.0),
                  ("Defeat 5 Mantises.", 0.0))
    assert c.go(alt("A")) == {"A": "mushroom"}


def test_other_quests_that_are_pinned_are_left_out(make_game):
    c = Challenge(make_game, "Polar Bear: Trail Mix", ("Collect 5,000 Pollen from the Rose Field.", 0.1))
    assert c.go(alt("A")) == {}


def test_robo_bear_never_presses_a_key_when_reading_fails(make_game):
    c = Challenge(make_game, "Robo Bear Challenge", ("Collect 1,000,000 Pollen.", 0.0))
    c.game.read_text = lambda *a, **k: 1 / 0
    c.go(alt("A"))
    assert not c.game.inp.pressed_keys() and not c.game.team.orders


def test_starting_as_robo_bears_main_account_leaves_the_character_alone(make_game):
    c = Challenge(make_game, "Robo Bear Challenge", ("Collect 5,000,000 Pollen from the Rose Field.", 0.1))
    c.game.cfg.relay.mode, c.game.cfg.relay.name, c.game.cfg.relay.code = "host", "Main", CODE
    engine = Engine(c.game.cfg, game_factory=lambda cfg, control: c.game)
    rounds = []
    engine.on_task_done = lambda task: rounds.append(task.name) or (
        engine.control.stop() if len(rounds) == 3 else None)
    c.game.control = engine.control
    engine.control._sleep = lambda s: None
    engine.start()
    engine.thread.join(20)
    assert rounds[:3] == ["robo bear"] * 3
    assert not c.game.inp.pressed_keys()


def test_by_hand_and_by_key_on_the_main_account():
    cfg = Config()
    cfg.robo_bear.enabled, cfg.robo_bear.order = True, "by hand"
    team = Team(cfg)
    team.relay = Others(alt("A"), alt("B"), account("C"))
    team.send("B", "rose")
    team.tell("B", next="clover")
    team.move_on(1)
    team.move_on(7)
    assert team.orders["B"] == {"field": "clover", "next": ""}
    team.move_on(1)
    assert team.orders["B"]["field"] == "clover"
    assert team.card()["orders"] == team.orders


# --------------------------------------------------------------- settings
def ready(**parts):
    cfg = Config()
    cfg.relay.mode = "host"
    for name, values in parts.items():
        for key, value in values.items():
            setattr(getattr(cfg, name), key, value)
    return cfg


@pytest.mark.parametrize("parts, says", [
    ({"tad_sync": {"enabled": True}, "relay": {"mode": "off"}}, "Connect your accounts"),
    ({"vichop": {"enabled": True, "role": "searcher"}, "relay": {"mode": "off"}}, "Connect your"),
    ({"tad_sync": {"enabled": True}, "robo_bear": {"enabled": True}}, "at the same time"),
    ({"tad_sync": {"enabled": True}, "vichop": {"enabled": True}}, "at the same time"),
    ({"tad_sync": {"enabled": True, "glitter_extend": True}}, "Glitter's hotbar slot"),
    ({"robo_bear": {"threshold": 0}}, "1 to 100"), ({"robo_bear": {"red_field": "moon"}}, "moon"),
    ({"mondo_hop": {"role": "boss"}}, "role"), ({"relay": {"mode": "x"}}, "relay.mode")])
def test_settings_that_cannot_work_are_refused(parts, says):
    problems = ready(**parts).validate()
    assert len(problems) == 1 and says in problems[0]


def test_settings_that_work():
    for parts in ({}, {"tad_sync": {"enabled": True}}, {"robo_bear": {"enabled": True, "role": "helper"}},
                  {"vichop": {"enabled": True, "role": "main"}, "mondo_hop": {"enabled": True}}):
        assert ready(**parts).validate() == []
    assert Config.from_dict(ready().to_dict()).to_dict() == ready().to_dict()
    assert all(f in FIELDS for f in ("mushroom", "dandelion", "blue flower"))
