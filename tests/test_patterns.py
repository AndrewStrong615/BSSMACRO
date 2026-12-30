"""Fixed gathering patterns: what a script can say, that it can do nothing else, and
that the walk keeps to it without leaving the field."""

from __future__ import annotations

import logging
import math
import time

import pytest

from bssmacro import config, constants
from bssmacro.config import Config, FieldSlot, PatternCard
from bssmacro.core import scripts
from bssmacro.core.lua import Script, ScriptError, text_of
from bssmacro.tasks import fixed, gather

BUILTIN = ["auryn", "cornerxsnake", "diamonds", "e_lol", "fork", "lines", "slimline", "snake",
           "squares", "stationary", "supercat", "xsnake"]


@pytest.fixture(autouse=True)
def own(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PATTERN_DIR", tmp_path / "patterns")
    (tmp_path / "patterns").mkdir()
    return tmp_path / "patterns"


def said(source: str) -> list[str]:
    out = []
    Script(source).run({"out": lambda *a: out.append(" ".join(map(text_of, a)))})
    return out


def play(source: str, speed: float = 10.0, up: int = 0, turn: int = 1, **card) -> scripts.Moves:
    return scripts.Pattern(source).play(PatternCard(**card), speed, up, turn)


def rounded(steps):
    return [(s[0], *(round(v, 2) + 0.0 if isinstance(v, float) else v for v in s[1:])) for s in steps]


# ----------------------------------------------------------------- the language
@pytest.mark.parametrize("source, says", [
    ("local a, b = 1, 2 a, b = b, a out(a, b)", ["2 1"]),
    ("out(7 % 3, -7 % 3, 2 ^ 3 ^ 2, -2 ^ 2, 'x' .. 1 + 1, #'abc', 7 / 2)", ["1 2 512 -4 x2 3 3.5"]),
    ("out(1 / 0, 1 == '1', not nil, nil and 1, false or 'b', 0 and 'zero is true')",
     ["inf false true nil b zero is true"]),
    ("local t = {1, 2, x = 5, ['y z'] = 6} t.x = t.x + 1 t[3] = 9 out(#t, t.x, t['y z'])", ["3 6 6"]),
    ("for i, v in ipairs({4, 5}) do out(i, v) end for k, v in pairs({a = 1}) do out(k, v) end",
     ["1 4", "2 5", "a 1"]),
    ("local function f(n) if n <= 1 then return 1 end return n * f(n - 1) end out(f(5))", ["120"]),
    ("local function two() return 1, 2 end out(two()) out(two(), two()) out((two()))",
     ["1 2", "1 1 2", "1"]),
    ("for i = 3, 1, -1 do if i == 1 then break end out(i) end for i = 1, 0 do out('no') end", ["3", "2"]),
    ("local i = 0 while true do i = i + 1 if i > 4 then break end end out(i)", ["5"]),
    ("local i = 3 repeat local last = i == 1 i = i - 1 until last out(i)", ["0"]),
    ("if 1 > 2 then out(1) elseif 2 > 1 then out(2) else out(3) end", ["2"]),
    ("--[[ long\n comment ]] out(string.format('%5.1f|%s|%d%%', 2.26, true, 3)) -- end", ["  2.3|true|3%"]),
    ("local x = 1 do local x = 2 end out(x) y = 5 local function g() y = 6 end g() out(y)", ["1", "6"]),
    ("out(math.floor(2.7), math.max(1, 5, 3), math.sqrt(-1), tonumber('0.5'), tonumber('q'))",
     ["2 5 nan 0.5 nil"]),
])
def test_the_lua_that_patterns_use(source, says):
    assert said(source) == says


@pytest.mark.parametrize("source, line, why", [
    ("Walk(Forward, 4", 1, "before the end of the script"),
    ("x = 1\nx = = 2", 2, "doesn't belong here"),
    ("\n\nfoo(1)", 3, "foo isn't something a pattern can call"),
    ("local t = {}\nt.a.b = 1", 2, "t.a doesn't exist"),
    ("local x = nil + 1", 1, "should be a number, not nil"),
    ("Walk(Forwrd, 4)", 1, "needs a way to go"),
    ("Walk(Forward, 'far')", 1, "distance of Walk should be a number"),
    ("Walk(Forward, 0 / 0)", 1, "isn't a number that can be used"),
    ("Sleep()", 1, "should be a number, not nil"),
    ("KeyPress('e')", 1, "doesn't know that key"),
    ("SetPosition('moon')", 1, "takes one of"),
    ("math.pi = 3", 1, "can only be read"),
    ("Pattern.Length = 3", 1, "can only be read"),
    ("goto there", 1, "goto isn't supported"),
    ("error('no such luck')", 1, "no such luck"),
    ("SetName('Lazy')", 0, "neither walks nor waits"),
])
def test_what_is_wrong_is_said_with_its_line(source, line, why):
    with pytest.raises(ScriptError) as exc:
        play(source)
    assert why in str(exc.value) and exc.value.line == line


@pytest.mark.parametrize("source", [
    "while true do end",
    "for i = 1, 1e300 do end",
    "local function f() f() end f()",
    "local s = 'aaaaaaaa' while true do s = s .. s end",
    "local t = {} for i = 1, 1e9 do t[i] = i end",
    "local t = {x = 1} for i = 1, 999 do t[i] = i end while true do local n = #t end",
    "x = 1" + " + 1" * 15_000,
    "x = " + "(" * 20_000,
    "x = " + "{" * 20_000,
    "[" * 60_000,
    "--[[" * 15_000,
    "x = '" + "a" * 70_000 + "'",
    "x = 0x" + "f" * 60_000,
    "x = string.format('%99999999d', 1)" + "Sleep(1e400 - 1e400)",
    "do " * 10_000,
])
def test_a_script_cant_use_up_the_pc(source):
    began = time.perf_counter()
    with pytest.raises(ScriptError):
        play(source)
    assert time.perf_counter() - began < 3.0        # a third of a second here


@pytest.mark.parametrize("name", [
    "os", "io", "require", "load", "loadstring", "dofile", "debug", "package", "_G", "getfenv",
    "getmetatable", "setmetatable", "rawget", "coroutine", "__builtins__", "print.__globals__",
    "math.__class__", "('x').__class__", "Walk.__globals__", "Pattern.__init__"])
def test_a_script_reaches_nothing_but_its_own_calls(name):
    with pytest.raises(ScriptError):
        play(f"Sleep(500) local x = {name} x.y = 1")


def test_a_script_that_never_ends_is_cut_off_and_still_walks():
    for source in ("while not Pattern.Interrupt do Walk(Left, 4) Walk(Right, 4) end",
                   "while true do Sleep(1e12) end", "while true do Jump() end"):
        moves = play(source)
        assert len(moves.steps) <= 2 * scripts.MOST_MOVES and moves.seconds <= scripts.MOST_SECONDS + 1


# ------------------------------------------------------------------- the calls
def test_keys_held_together_walk_a_diagonal_no_faster():
    d = 10 / math.sqrt(2)
    same = [("go", round(-d, 2), round(d, 2))]
    assert rounded(play("Walk({Forward, Left}, 10)").steps) == same
    assert rounded(play("WalkAsync(Left, 10) Walk(Forward, 10)").steps) == same
    assert rounded(play("KeyDown(Key.Left) KeyDown(Key.Forward) SleepStuds(10) KeyUp(Key.Left) "
                        "KeyUp(Key.Forward)").steps) == same
    # The one that goes on for longer goes on alone.
    assert rounded(play("WalkAsync(Left, 20) Walk(Forward, 10)").steps) == [
        *same, ("go", round(-d - 10, 2), round(d, 2))]
    assert rounded(play("WalkAsync(Left, 5) Walk(Right, 10)").steps) == [("wait", 0.5), ("go", 5.0, 0.0)]


def test_waits_jumps_and_words():
    moves = play("Status('off we go') Walk(Forward, 5) Walk(Forward, 5) Sleep(250) Sleep(250) "
                 "KeyPress(Key.Space) Jump({Direction = {Right}, Delay = 100, Distance = 2}) Exit() Walk(Left, 9)")
    assert rounded(moves.steps) == [("say", "off we go"), ("go", 0.0, 10.0), ("wait", 0.5), ("jump",), ("jump",),
                                    ("wait", 0.1), ("go", 2.0, 10.0)]
    assert moves.seconds == pytest.approx(1.8)


def test_setyaw_goes_by_the_hives_whichever_way_we_look():
    # Away from the hives is up where we look that way, and down where we look at them.
    assert rounded(play("SetYaw(0) Walk(Forward, 10)", up=0).steps) == [("go", 0.0, 10.0)]
    assert rounded(play("SetYaw(0) Walk(Forward, 10)", up=4).steps) == [("go", 0.0, -10.0)]
    assert rounded(play("SetYaw(2) Walk(Forward, 10)", up=0).steps) == [("go", 10.0, 0.0)]
    assert rounded(play("Walk(Forward, 10) KeyPress(Key.RotRight) KeyPress(Key.RotRight) Walk(Forward, 10)"
                        ).steps) == [("go", 0.0, 10.0), ("go", 10.0, 10.0)]


def test_the_way_we_look_is_what_the_routes_turn():
    from bssmacro.core.routes import BUILTIN_ROUTE_DIR, RouteBook

    def turns(steps):
        return sum(s.get("turn", 0) + turns(s.get("then") or []) for s in steps)
    book = RouteBook(BUILTIN_ROUTE_DIR, BUILTIN_ROUTE_DIR)
    for name, field in constants.FIELDS.items():
        for end in ("", "_cannon"):         # they start facing the hives, which is 4
            route = book.get(f"hive_to_{name}{end}")
            assert route is None or (turns(route.steps) + 4) % 8 == field["looks"], name


def test_the_fields_sizes_count_before_the_scripts():
    source = "SetLength(3) SetWidth(2) for i = 1, Pattern.Width do Walk(Forward, Pattern.Length) Sleep(100) end"
    assert play(source).spots[-1] == pytest.approx((0, 6))
    assert play(source, length=5.0).spots[-1] == pytest.approx((0, 10))
    assert play(source, width=4.0).spots[-1] == pytest.approx((0, 12))
    assert play("Walk(Forward, Pattern.Iteration * 2)", turn=3).spots[-1] == pytest.approx((0, 6))
    assert play("Walk(Forward, 5) Walk(Right, 3)", flip_sides=True, flip_ends=True).spots[-1] \
        == pytest.approx((-3, -5))
    assert play("Walk(Forward, 5)", rotation=2).spots[-1] == pytest.approx((5, 0))


def test_items_are_never_a_scripts_to_use():
    moves = play("KeyPress(Key.One) KeyDown(Key.Seven) KeyPress(Key.ZoomIn) Walk(Left, 5)")
    assert rounded(moves.steps) == [("go", -5.0, 0.0)]
    assert moves.left_out == {"items from the hotbar", "zoom and shift lock"}


@pytest.mark.parametrize("position, left, bottom", [
    ("center", -10, -5), ("top-right", 40 - 20 - 3, 30 - 10 - 3), ("bottom-left", -40 + 3, -30 + 3),
    ("left", -40 + 3, -5)])
def test_a_pattern_lies_where_it_is_for(position, left, bottom):
    moves = play(f"SetPosition('{position}') SetDistance(3) Walk(Right, 20) Walk(Backward, 10)")
    x, z = scripts.place(moves, (40, 30))
    assert (x, z - 10) == pytest.approx((left, bottom))


# ------------------------------------------------------------------ the files
def test_every_ready_made_pattern_plays():
    assert sorted(scripts.files()) == BUILTIN
    for key in BUILTIN:
        assert scripts.title(key).lower() == key
        for size in (0.5, 1.0, 2.0):
            assert scripts.load(key).play(PatternCard(length=size, width=2)).seconds >= 1.0


@pytest.mark.parametrize("key, across, high, studs", [
    # Measured on Natro's own files, size 1 and width 2, with our tracer of Dec 21 (a9646b3f).
    ("auryn", 61.9, 55.2, 985.4),
    ("cornerxsnake", 72.5, 83.3, 578.7),
    ("diamonds", 39.6, 39.6, 208.0),
    ("e_lol", 27.1, 21.2, 290.0),
    ("fork", 30.0, 21.8, 160.0),
    ("lines", 16.0, 44.0, 384.0),
    ("slimline", 32.0, 0.0, 64.4),
    ("snake", 44.0, 16.0, 384.0),
    ("squares", 28.0, 28.0, 208.0),
    ("supercat", 46.0, 39.4, 518.6),
    ("xsnake", 32.0, 37.2, 917.4)])
def test_the_ready_made_ones_are_natros(key, across, high, studs):
    spots = scripts.load(key).play(PatternCard(length=1.0, width=2.0)).spots
    size = [max(s[i] for s in spots) - min(s[i] for s in spots) for i in (0, 1)]
    walked = sum(map(math.dist, spots, spots[1:]))
    assert (*size, walked) == pytest.approx((across, high, studs), abs=0.06)


def test_adding_a_script_checks_it_first(own, tmp_path):
    good, bad = tmp_path / "Snake.lua", tmp_path / "bad.lua"
    good.write_text("SetName('My way') Walk(Left, 4) Walk(Right, 4)", encoding="utf-8")
    bad.write_text("Walk(", encoding="utf-8")
    assert scripts.add(good) == "snake 2"           # Natro's keeps its name
    assert scripts.title("snake 2") == "My way" and scripts.is_own("snake 2") and not scripts.is_own("snake")
    with pytest.raises(ScriptError):
        scripts.add(bad)
    (tmp_path / "picture.lua").write_bytes(b"\xff\xfe\x00\x81" * 100)
    with pytest.raises(ScriptError, match="can't be read"):
        scripts.add(tmp_path / "picture.lua")
    assert [p.name for p in own.iterdir()] == ["Snake 2.lua"]


def test_a_preset_cant_name_a_file_elsewhere(tmp_path):
    (tmp_path / "secret.lua").write_text("Walk(Left, 4)", encoding="utf-8")
    with pytest.raises(ScriptError, match="gone"):
        scripts.load("../secret")


def test_presets_keep_the_pattern_and_old_ones_load():
    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="rose", walk=PatternCard(name="snake", width=2.0, flip_ends=True))]
    assert Config.from_dict(cfg.to_dict()).gather.fields[0].walk == cfg.gather.fields[0].walk
    # From before Dec 21, when "pattern" meant something else.
    old = Config.from_dict({"gather": {"fields": [{"name": "rose", "pattern": "snake", "size": 1.0}]}})
    assert old.gather.fields[0].walk == PatternCard()
    cfg.gather.fields[0].walk.position = "moon"
    assert any("can't be at" in p for p in cfg.validate())


# ------------------------------------------------------------------- the walk
def game_with(make_game, **card):
    cfg = Config()
    cfg.gather.fields = [FieldSlot(name="rose", walk=PatternCard(**card)), FieldSlot(name="clover")]
    return make_game(cfg)


def test_the_ai_gathers_when_a_pattern_cant(make_game, own, caplog):
    slot = lambda g: g.cfg.gather.fields[0]     # noqa: E731
    game = game_with(make_game, name="snake")
    assert fixed.follower(game, slot(game)).name == "snake"
    assert fixed.follower(game, game.cfg.gather.fields[1]) is None      # has none
    game.quest_field = "rose"
    assert fixed.follower(game, slot(game)) is None
    game.quest_field, game.quest_tokens = None, frozenset({"focus"})
    assert fixed.follower(game, slot(game)) is None
    (own / "broken.lua").write_text("Sleep(500)\nWlk(Left, 4)", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        for name, why in (("broken", "Line 2: Wlk isn't"), ("lost", "its file is gone")):
            game = game_with(make_game, name=name)
            assert fixed.follower(game, slot(game)) is None
            assert why in caplog.messages[-1] and "the AI gathers instead" in caplog.messages[-1]


def test_a_pattern_is_only_for_its_own_field(make_game):
    game = game_with(make_game, name="snake")
    game.field_override = "rose"
    assert gather.GatherTask().next_slot(game).walk.name == "snake"
    game.field_override = "pumpkin"
    slot = gather.GatherTask().next_slot(game)
    assert slot.name == "pumpkin" and not slot.walk.name
    assert game.cfg.gather.fields[0].walk.name == "snake"


def test_all_of_a_pattern_can_be_bigger_and_says_how_big():
    small, big = (play("Walk(Forward, 10) Walk(Right, 4) Sleep(500)", size=n) for n in (1, 2.5))
    assert small.box == pytest.approx((0, 0, 4, 10)) and big.box == pytest.approx((0, 0, 10, 25))
    assert small.lap(10) == pytest.approx(1.9) and big.lap(10) == pytest.approx(4.0)


@pytest.mark.parametrize("card, spot", [
    ({}, (0, 0)), ({"sprinkler": "landing"}, None), ({"sprinkler": "center"}, (0, 0)),
    ({"position": "top-right", "distance": 3}, (40 - 3 - 2, 60 - 3 - 5)),     # with the pattern
    ({"position": "top-right", "sprinkler": "bottom-left", "sprinkler_distance": 8}, (-32, -52)),
    ({"position": "left", "distance": 500}, (40, 0)),                       # stays in the field
])
def test_the_sprinkler_goes_where_the_card_says(card, spot):
    moves = play("Walk(Forward, 10) Walk(Right, 4)", **card)
    at = scripts.sprinkler(moves, PatternCard(**card), (40.0, 60.0))
    assert at == (spot if spot is None else pytest.approx(spot))


def test_sprinklers_go_down_before_the_pattern_or_where_we_land(make_game, monkeypatch):
    for kind, spot, first in (("golden", "", 3), ("supreme", "", 1), ("none", "", 0), ("golden", "landing", 0)):
        game = game_with(make_game, name="snake", sprinkler=spot)
        game.cfg.gather.sprinkler, game.cfg.gather.sprinkler_spacing = kind, 12.0
        assert len(fixed.follower(game, game.cfg.gather.fields[0]).sprinklers) == first
        asked = []
        monkeypatch.setattr(game, "go_to_field", lambda _n, sprinklers: asked.append(sprinklers))
        gather.GatherTask().run(game)
        assert asked == [not first]
    game.cfg.gather.sprinkler = "golden"
    assert game.sprinkler_spots() == [(-6, -6), (6, -6), (6, 6)]


def test_a_field_can_go_on_until_the_bag_is_full(make_game):
    game = game_with(make_game)
    slot = game.cfg.gather.fields[0]
    slot.gather_minutes = 0
    assert not game.cfg.validate()
    trip = gather.GatherTrip(game, slot)
    game.control.sleep(5000)
    trip.backpack = 10
    trip.check(force=True)          # no LeaveField


def test_out_of_range_settings_are_said(make_game):
    for card, word in (({"size": 0}, "size"), ({"sprinkler": "roof"}, "sprinkler"),
                       ({"sprinkler_distance": -1}, "range")):
        cfg = Config()
        cfg.gather.fields = [FieldSlot(walk=PatternCard(name="snake", **card))]
        assert any(word in p for p in cfg.validate()), card


def trip(monkeypatch, name, field="pine tree", minutes=0.4, seed=1, put=None, **card):
    """A trip on a pretend field: its score, the way we went, and where the pattern was to go.
    ``put`` gets (where the sprinkler was put down, where we knew it to stand at the end)."""
    from bssmacro.tasks import roam
    from bssmacro.training import sim

    went, laid = [], []
    step, begin = roam.Roamer.step, fixed.Follower._begin

    def stepped(self):
        step(self)
        if not self.homing:
            went.append(self.mover.offset)

    def begun(self, r):
        begin(self, r)
        ends = max((i for i, s in enumerate(self.steps) if s[0] == "sprinkler"), default=-1)
        laid.append([(self.start[0] + s[1], self.start[1] + s[2]) for s in list(self.steps)[ends + 1:] if s[0] == "go"])
    down = roam.Roamer.put_sprinkler

    def placed(self):
        down(self)
        put.append((self.mover.offset, self))
    if put is not None:
        monkeypatch.setattr(roam.Roamer, "put_sprinkler", placed)
    monkeypatch.setattr(roam.Roamer, "step", stepped)
    monkeypatch.setattr(fixed.Follower, "_begin", begun)
    cfg = Config()
    cfg.gather.fields = [FieldSlot(walk=PatternCard(name=name, **card))]
    return sim.run_trip(field, cfg, sim.World.live(), minutes, seed=seed), went, laid


def test_the_walk_goes_over_every_corner_again_and_again(monkeypatch):
    score, went, laid = trip(monkeypatch, "squares", width=1.0)
    assert score.left == score.lost == 0 and len(laid) >= 4
    for corner in laid[-2]:
        assert min(math.dist(corner, w) for w in went) < 3.5, corner


def test_a_wild_script_doesnt_get_us_off_the_field(monkeypatch, own):
    (own / "wild.lua").write_text("for i = 1, 8 do SetYaw(i) Walk(Forward, 400) Jump() end", encoding="utf-8")
    score, went, _laid = trip(monkeypatch, "wild")
    assert score.left == score.lost == 0 and score.off_field == 0
    assert max(math.dist(a, b) for a in went[::20] for b in went[::20]) > 40      # it does go places


def test_a_script_that_breaks_later_hands_over_to_the_ai(monkeypatch, own, caplog):
    (own / "later.lua").write_text("if Pattern.Iteration > 2 then oops() end Walk(Left, 8) Walk(Right, 8)",
                                   encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        score, _went, laid = trip(monkeypatch, "later", minutes=0.3)
    assert len(laid) == 2 and sum("oops isn't" in m for m in caplog.messages) == 1
    assert score.left == score.lost == 0 and score.taken > 0


@pytest.mark.parametrize("field, corner", [("pine tree", "top-right"), ("sunflower", "bottom-left")])
def test_it_walks_to_put_the_sprinkler_down_and_still_finds_home(monkeypatch, field, corner):
    put = []
    score, went, laid = trip(monkeypatch, "squares", field, minutes=0.6, put=put, position=corner,
                             distance=10, sprinkler=corner, sprinkler_distance=24)
    assert score.left == score.lost == score.astray == 0 and len(put) == 1 and len(laid) >= 2
    at, r = put[0]
    assert math.hypot(*at) > 8                              # not where we landed
    assert r.start is not None and math.dist(r.start, at) < 6   # seen again there, and gone by
    assert r.trip.place_known
