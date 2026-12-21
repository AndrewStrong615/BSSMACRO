import numpy as np

from bssmacro.core import buffs
from bssmacro.core.buff_glyphs import DIGITS
from bssmacro.core.control import Control
from bssmacro.core.input import FakeInput
from bssmacro.core.movement import Mover


def _frame_with_haste(stacks=None, x=190, second_x=None, h=1529, w=1200):
    """A frame with haste tiles drawn as in the game: light tile, grey runner,
    white "xN" digits in the corner."""
    f = np.full((h, w, 3), (70, 120, 180), np.uint8)  # sky
    icon = buffs._ICON
    for tx in [x] + ([second_x] if second_x is not None else []):
        top = buffs.TILE_TOP
        f[top : top + buffs.TILE, tx : tx + buffs.TILE] = 240
        f[top : top + buffs.TILE, tx : tx + buffs.TILE][icon] = 150
    if stacks:
        gx = x + 22
        for ch in str(stacks):
            g = np.array([[c == "#" for c in r] for r in DIGITS[int(ch)][0]])
            gy = buffs.TILE_TOP + 23
            f[gy - 1 : gy + g.shape[0] + 1, gx - 1 : gx + g.shape[1] + 1] = (
                30  # dark outline
            )
            f[gy : gy + g.shape[0], gx : gx + g.shape[1]][g] = 255
            gx += g.shape[1] + 2
    return f


def test_no_haste_reads_zero():
    f = np.full((1529, 1200, 3), (70, 120, 180), np.uint8)
    assert buffs.read_speed_buffs(f) == buffs.SpeedBuffs()


def test_one_stack_has_no_number():
    assert buffs.read_speed_buffs(_frame_with_haste()).haste == 1


def test_reads_haste_stacks():
    for n in (2, 4, 7, 9):
        assert buffs.read_speed_buffs(_frame_with_haste(n)).haste == n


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
