from pathlib import Path

import cv2
import numpy as np
import pytest

from bssmacro.core import buffs
from bssmacro.core.control import Control
from bssmacro.core.input import FakeInput
from bssmacro.core.movement import Mover


DATA = Path(__file__).parent / "data"


# (haste, coconut haste) in each row of haste_bars.png
BARS = [(10, False), (10, False), (1, True), (10, True), (3, False), (3, False),
        (2, False), (3, False), (2, False), (2, False), (3, False)]


def _picture(name):
    return cv2.imread(str(DATA / name))[:, :, ::-1].copy()


def _frame_with_haste(stacks=None, x=190, second_x=None, h=1529, w=1200):
    """A frame with haste tiles as in the game (live crops of x1 to x10)."""
    f = np.full((h, w, 3), (70, 120, 180), np.uint8)  # sky
    tiles, top, n = _picture("haste_tiles.png"), buffs.TILE_TOP, buffs.TILE
    for tx, count in [(x, stacks or 1)] + ([(second_x, 1)] if second_x is not None else []):
        f[top : top + n, tx : tx + n] = tiles[:, (count - 1) * n : count * n]
    return f


def _frame_with_precision(stacks=1, x=342, colour=(1, 1, 1), gone=0):
    f = _frame_with_haste(4)
    n, y = buffs.TILE, buffs.TILE_TOP
    pick = np.where(buffs._PICKED > 0, buffs._PICK, 120)[:, :, None] / 137
    f[y : y + n, x : x + n] = np.array((150, 82, 180)) * colour * pick
    f[y : y + gone, x : x + n] = np.array((130, 140, 142)) * pick[:gone]
    if stacks > 1:      # the count looks the same on every buff
        count = _picture("haste_tiles.png")[24:, (stacks - 1) * n + 10 : stacks * n]
        f[y + 24 : y + n, x + 10 : x + n] = count
    return f


@pytest.mark.parametrize("stacks", range(1, 11))
def test_precision_stacks_are_read_wherever_the_icon_sits(stacks):
    for x in (0, 76, 342, 532):
        f = _frame_with_precision(stacks, x)
        assert buffs.read_precision(f) == (stacks, 60.0)
        assert buffs.read_precision((f * 0.6).astype(np.uint8)) == (stacks, 60.0)


def test_the_time_precision_lasts_is_read_from_its_purple():
    for gone in (15, 19, 27):
        stacks, left = buffs.read_precision(_frame_with_precision(10, gone=gone))
        assert stacks == 10 and left == pytest.approx(60 * (38 - gone) / 38)


def test_no_precision_without_its_icon():
    assert buffs.read_precision(_frame_with_haste(3)) == (0, 0.0)
    # The same shape on green is not Precision.
    assert buffs.read_precision(_frame_with_precision(colour=(0.6, 2.0, 0.4))) == (0, 0.0)


def test_no_haste_reads_zero():
    f = np.full((1529, 1200, 3), (70, 120, 180), np.uint8)
    assert buffs.read_speed_buffs(f) == buffs.SpeedBuffs()


def test_one_stack_has_no_number():
    assert buffs.read_speed_buffs(_frame_with_haste()).haste == 1


def test_reads_haste_stacks():
    for n in range(2, 11):
        assert buffs.read_speed_buffs(_frame_with_haste(n)).haste == n


def test_reads_haste_over_any_ground():
    # The tile is see-through. Over grey, gold and green it read as no haste,
    # and x10 as one stack: that sent walks home wrong (live, Dec 21-22).
    bars, read = _picture("haste_bars.png"), []
    for i in range(0, len(bars), 52):
        f = np.zeros((1529, 640, 3), np.uint8)
        f[50:102] = bars[i : i + 52]
        read.append(buffs.read_speed_buffs(f))
    assert [(b.haste, b.coconut) for b in read] == BARS


def test_reads_haste_when_the_screen_goes_dark_or_red():
    f = _frame_with_haste(3)
    assert buffs.read_speed_buffs((f * 0.4).astype(np.uint8)).haste == 3
    red = (f * [0.9, 0.45, 0.45] + [25, 0, 0]).astype(np.uint8)
    assert buffs.read_speed_buffs(red).haste == 3


def test_coconut_haste_is_boosted_by_a_gifted_hasty_bee():
    # 33.35 is 29 with a gifted Hasty Bee; Natro reckons (29 + 10) * 1.15.
    assert buffs.SpeedBuffs(coconut=True).factor(33.35) == pytest.approx(39 * 1.15 / 33.35)
    assert buffs.SpeedBuffs(coconut=True).factor(20) == pytest.approx(1.5)


def test_a_bear_morph_and_the_drinks_count_as_natro_counts_them():
    def frame(*rows):
        f = np.full((400, 2560, 3), 90, np.uint8)
        for n, row in enumerate(rows):
            pixels = np.frombuffer(bytes.fromhex(row), np.uint8).reshape(-1, 3)
            y = buffs.TILE_TOP + 38
            f[y, 100 + 40 * n : 100 + 40 * n + len(pixels)] = pixels
        return f

    assert buffs.read_speed_buffs(frame()) == buffs.SpeedBuffs()
    for row in buffs.BEAR_ROWS:
        read = buffs.read_speed_buffs(frame(row))
        assert read == buffs.SpeedBuffs(bear=True)
        assert read.factor(33.35) == pytest.approx(33 / 29)     # (29 + 4) * 1.15
    read = buffs.read_speed_buffs(frame(buffs.OIL_ROW, buffs.SMOOTHIE_ROW, buffs.HASTE_PLUS_ROW))
    assert read == buffs.SpeedBuffs(oil=True, smoothie=True, haste_plus=True)
    assert read.factor(33.35) == pytest.approx(3.0)


def test_a_bear_morph_is_seen_in_real_pictures():
    # Panda, polar, brown and mother bear, cut out of saved live pictures. They
    # were looked for 22 rows too high, so none was ever seen, and every walk
    # under one ran 14% too far (bamboo's walk home, lap 3, Dec 23).
    def bears(name, tolerance=30):       # most were saved as JPEG
        bars, seen = _picture(name), ""
        for i in range(0, len(bars), 52):
            f = np.zeros((1529, 640, 3), np.uint8)
            f[50:102] = bars[i : i + 52]
            seen += "x" if buffs.read_speed_buffs(f, tolerance).bear else "."
        return seen

    assert bears("bear_bars.png") == "xxxx"
    assert bears("haste_bars.png") == "xxxxx..x..x"     # just as they show a bear's face
    # Straight off the screen, as in play, it fits at Natro's own tolerance.
    assert bears("haste_bars.png", buffs.BEAR_TOLERANCE) == "..x.x..x..x"


def test_what_only_looks_like_a_bear_morph_is_none():
    """Live (Dec 25) a morph came and went within a second on the way home from
    pine tree. Walking x1.14 ends every leg an eighth short, and the cannon home
    was missed. Natro allows 8 a colour; we allowed 30."""
    for row in buffs.BEAR_ROWS:
        pixels = np.frombuffer(bytes.fromhex(row), np.uint8).reshape(-1, 3).astype(int)
        for off, bear in ((8, True), (9, False), (25, False)):
            f = np.full((400, 2560, 3), 90, np.uint8)
            f[buffs.TILE_TOP + 38, 100 : 100 + len(pixels)] = np.where(
                pixels > 127, pixels - off, pixels + off)
            assert buffs.read_speed_buffs(f).bear == bear


def test_second_runner_is_coconut_haste():
    b = buffs.read_speed_buffs(_frame_with_haste(3, x=190, second_x=266))
    assert b.haste == 3 and b.coconut


def test_speed_factor():
    assert buffs.SpeedBuffs().factor(30) == 1.0
    assert abs(buffs.SpeedBuffs(haste=5).factor(30) - 1.5) < 1e-9
    assert abs(buffs.SpeedBuffs(haste=10, coconut=True).factor(20) - 3.0) < 1e-9


def test_mover_walks_shorter_when_hasted(clock):
    control = Control(clock=clock.now, sleeper=clock.sleep)
    plain = Mover(FakeInput(), control, walkspeed=20)
    t0 = clock.t
    plain.walk(0, 40)  # 2 s at 20 studs/s
    plain_time = clock.t - t0
    fast = Mover(FakeInput(), control, walkspeed=20, speed=lambda: 2.0)
    t0 = clock.t
    fast.follow([(0, 40)])
    assert abs(plain_time - 2.0) < 1e-6
    assert abs((clock.t - t0) - 1.0) < 0.05
    assert fast.offset == (0, 40)


def test_speed_reader_caches_and_survives_errors(clock):
    control = Control(clock=clock.now, sleeper=clock.sleep)
    calls = []

    def grab():
        calls.append(1)
        raise RuntimeError("window gone")

    r = buffs.SpeedReader(grab, control, 30, every=0.5)
    assert r() == 1.0 and r() == 1.0
    assert len(calls) == 1


def test_speed_reader_needs_two_misses_to_drop_haste(clock):
    control = Control(clock=clock.now, sleeper=clock.sleep)
    frames = [
        _frame_with_haste(5),
        np.full((1529, 1200, 3), 90, np.uint8),
        np.full((1529, 1200, 3), 90, np.uint8),
    ]
    r = buffs.SpeedReader(lambda: frames.pop(0), control, 30, every=0.5)
    assert abs(r() - 1.5) < 1e-9
    clock.sleep(0.5)
    assert abs(r() - 1.5) < 1e-9  # one miss: keep it
    clock.sleep(0.5)
    assert r() == 1.0


def _coin_frame():
    import cv2

    f = np.full((1529, 2560, 3), (60, 140, 60), np.uint8)  # grass
    # honey token: gold coin with an orange-brown drop
    cv2.ellipse(f, (1000, 700), (40, 34), 0, 0, 360, (240, 190, 30), -1)
    cv2.ellipse(f, (1000, 705), (16, 20), 0, 0, 360, (190, 110, 20), -1)
    # a gold star with no drop isn't a token
    cv2.circle(f, (1600, 700), 35, (250, 205, 25), -1)
    # treat token: brown biscuit in a cyan rim
    cv2.circle(f, (1300, 900), 44, (90, 215, 230), -1)
    cv2.circle(f, (1300, 900), 34, (150, 100, 20), -1)
    return f


def test_coin_detector_finds_honey_and_treat_not_stars():
    from bssmacro.core.tokens import CoinTokenDetector

    found = {
        (t.kind, round(t.x, -2), round(t.y, -2))
        for t in CoinTokenDetector().detect(_coin_frame())
    }
    assert ("honey", 1000, 700) in found
    assert ("treat", 1300, 900) in found
    assert not any(x == 1600 for _, x, _ in found)


def test_hold_lets_go_sooner_under_haste():
    """Route legs are base-speed distances: x1.2 haste means 1/1.2 of the time."""
    from bssmacro.core.movement import Mover

    class Clock:
        t = waited = 0.0

        def now(self):
            return self.t

        def sleep(self, s):
            self.t += s

    class Inp:
        def __init__(self):
            self.log = []

        def keys_down(self, k):
            self.log.append(("down", clock.t))

        def keys_up(self, k):
            self.log.append(("up", clock.t))

    clock, inp = Clock(), Inp()
    m = Mover(inp, clock, 30.0, speed=lambda: 1.2)
    m.hold(["w"], 1.2)
    assert inp.log[1][1] - inp.log[0][1] == pytest.approx(1.0, abs=0.02)


def test_in_the_field_a_drop_in_haste_must_last(clock):
    # The bar shifts and hides: 69 false drops in one round (Dec 22).
    control = Control(clock=clock.now, sleeper=clock.sleep)
    bare, shown = np.full((1529, 1200, 3), 90, np.uint8), [_frame_with_haste(5)]
    r = buffs.SpeedReader(lambda: shown[0], control, 30, every=0.5)
    r.patience = 3.0
    assert abs(r() - 1.5) < 1e-9
    shown[0] = bare
    for _ in range(5):
        clock.sleep(0.5)
        assert abs(r() - 1.5) < 1e-9 and r.doubt is not None
    shown[0] = _frame_with_haste(5)
    clock.sleep(0.5)
    assert abs(r() - 1.5) < 1e-9 and r.doubt is None
    shown[0] = bare
    clock.sleep(0.5)
    r()
    for _ in range(9):
        r.deny()                        # we walk as fast as ever
        clock.sleep(0.5)
        assert abs(r() - 1.5) < 1e-9
    r.believe()                         # the walking says so too
    assert r() == 1.0
    shown[0] = _frame_with_haste(5)
    clock.sleep(0.5)
    assert abs(r() - 1.5) < 1e-9        # faster is believed at once
    shown[0] = bare
    for _ in range(8):
        clock.sleep(0.5)
        last = r()
    assert last == 1.0                  # it lasted


def test_on_a_route_a_haste_drop_believed_late_is_walked_back(clock):
    # Pine Tree and Strawberry (Dec 23): the walk home began with haste that
    # ran out in the first leg; the 3 s doubt counted those seconds at the
    # old speed and the leg ended short, in the flower fields.
    control = Control(clock=clock.now, sleeper=clock.sleep)
    bare, shown = np.full((1529, 1200, 3), 90, np.uint8), [_frame_with_haste(10)]
    r = buffs.SpeedReader(lambda: shown[0], control, 30, every=0.5)
    assert abs(r() - 2.0) < 1e-9
    r.patience, r.repay = 3.0, True
    r.start_route()

    class Inp:
        def keys_down(self, k):
            shown[0] = bare             # the haste runs out as the leg begins

        def keys_up(self, k):
            pass

    m = Mover(Inp(), control, 30.0, speed=r)
    start = clock.now()
    m.hold(["w"], 10.0)                 # 10 s at x1 (300 studs)
    walked = clock.now() - start
    # Without the payback: 3 s counted as 6, so 7 s. With it: about 10 s.
    assert walked == pytest.approx(10.0, abs=0.6)
    assert r.owed == 0.0


def test_a_haste_flicker_on_a_route_owes_nothing(clock):
    control = Control(clock=clock.now, sleeper=clock.sleep)
    bare = np.full((1529, 1200, 3), 90, np.uint8)
    frames = [_frame_with_haste(7), bare, bare] + [_frame_with_haste(7)] * 10
    r = buffs.SpeedReader(lambda: frames.pop(0), control, 30, every=0.5)
    r()
    r.patience, r.repay = 3.0, True
    r.start_route()
    for _ in range(6):
        clock.sleep(0.5)
        assert abs(r() - 1.7) < 1e-9
    assert r.owed == 0.0


def test_a_pause_on_a_route_isnt_paid_back(clock):
    # Live (all19, pine tree) the payback counted the wall clock: 8.75 s,
    # about 70 tiles too far. Only seconds walking under doubt count.
    control = Control(clock=clock.now, sleeper=clock.sleep)
    bare, shown = np.full((1529, 1200, 3), 90, np.uint8), [_frame_with_haste(10)]
    r = buffs.SpeedReader(lambda: shown[0], control, 30, every=0.5)
    r()
    r.patience, r.repay = 3.0, True
    r.start_route()
    shown[0] = bare
    clock.sleep(0.5)
    assert abs(r() - 2.0) < 1e-9 and r.doubt is not None
    for _ in range(10):                 # 1 s of walking, asked every 0.1 s
        clock.sleep(0.1)
        r()
    clock.sleep(8.0)                    # a pause: no walking, no asks
    r()                                 # believed now
    assert r() == 1.0
    assert r.take_owed() == pytest.approx(1.0, abs=0.01)
