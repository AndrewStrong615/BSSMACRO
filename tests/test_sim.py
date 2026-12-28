"""The pretend field: the real AI gather code has to stay on it and take tokens."""

from bssmacro.config import Config
from bssmacro.training import sim


def test_ai_gather_stays_in_and_takes_tokens():
    scores = sim.run_fields(["mountain top", "blue flower"], minutes=0.8, trips=2)
    t = sim.total(scores)
    assert t.trips == 4 and t.seconds > 4 * 45
    assert t.lost == 0
    assert t.off_field_share < 2
    assert t.taken > 20 and 0 < t.takes <= 100
    assert "all" in sim.report(scores)


def test_same_seed_same_score():
    a, b = (sim.run_trip("clover", minutes=0.5, seed=3) for _ in range(2))
    assert a == b


def test_walls_stop_the_player():
    cfg = Config()
    p = sim.PretendField("clover", cfg, sim.World(walls="d", arrival_error=0), 0)
    p.inp = sim._SimInput(p)
    p.inp.key_down("d")
    p.sleep(30)
    assert p.x == p.hx and p.score.walls_hit == 1 and p.score.off_field == 0


def test_a_filmed_field_shows_things_that_arent_there_and_drops_the_same_tokens():
    clean, filmed = (sim.PretendField("clover", Config(), sim.World.filmed(flashes=f, land=False), 5) for f in (0, 600))
    seen = []
    for p in clean, filmed:
        looks = 0
        for _ in range(100):
            p.t += 0.1
            p._drop_tokens()
            looks += len(p.detect(None))
        seen.append(looks)
    assert [(d.x, d.z, d.kind) for d in clean.drops] == [(d.x, d.z, d.kind) for d in filmed.drops]
    assert seen[1] > seen[0] and filmed.flashes and not clean.flashes
    assert sim.World.blue().balloons and not sim.World.blue().precise and sim.World.blue(balloons=0).flashes
