"""The pretend field: the real AI gather code has to stay on it and take tokens."""

from bssmacro.config import Config
from bssmacro.training import sim


def test_ai_gather_stays_in_and_takes_tokens():
    scores = sim.run_fields(["mountain top", "blue flower"], minutes=1.5, trips=2)
    t = sim.total(scores)
    assert t.trips == 4 and t.seconds > 4 * 60
    assert t.lost == 0
    assert t.off_field_share < 2
    assert t.taken > 20 and 0 < t.takes <= 100
    assert "all" in sim.report(scores)


def test_same_seed_same_score():
    a, b = (sim.run_trip("clover", minutes=0.5, seed=3) for _ in range(2))
    assert a == b


def test_longer_reach_takes_more_of_what_it_sees():
    near, far = Config(), Config()
    near.ai.hop_reach, far.ai.hop_reach = 3.0, 14.0
    far.ai.hop_max_per_minute = near.ai.hop_max_per_minute = 60
    got = [sim.total(sim.run_fields(["pine tree"], c, minutes=1.5, trips=2)).takes
           for c in (near, far)]
    assert got[1] > got[0]


def test_walls_stop_the_player():
    cfg = Config()
    p = sim.PretendField("clover", cfg, sim.World(walls="d", arrival_error=0), 0)
    p.inp = sim._SimInput(p)
    p.inp.key_down("d")
    p.sleep(30)
    assert p.x == p.hx and p.score.walls_hit == 1 and p.score.off_field == 0
