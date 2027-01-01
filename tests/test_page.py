"""The web page (docs/index.html) shows what the macro does."""

import json
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from bssmacro import planting
from bssmacro.config import NECTAR_PRESETS, NectarGoal, PlanterSettings
from bssmacro.constants import FIELDS
from bssmacro.planterdata import FIELD_PLANTERS, NECTAR_FIELDS, PLANTERS
from bssmacro.updater import DISCORD

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "packaging"))
import page_data  # noqa: E402


def test_its_numbers_are_the_macros():
    assert page_data.on_page() == page_data.packed(), "run python packaging/page_data.py"


def test_every_picture_is_there():
    page, docs = page_data.PAGE.read_text(encoding="utf-8"), page_data.PAGE.parent
    pictures = {p for p in re.findall(r'<img [^>]*?src="([^"]+)"', page) if "$" not in p}
    assert "app.webp" in pictures
    fields = {f.replace(" ", "_") for f in FIELDS}
    assert set(re.findall(r'data-f="(\w+)"', page)) == fields
    pictures |= {f"game/{f}{end}" for f in fields for end in ("_c.webp", "_s.jpg")}
    comb = page[page.index("const CELLS = "):page.index("const comb = ")]       # at the top
    pictures |= {f"game/{f}_c.webp" for f in re.findall(r"'(\w+)'", comb)}
    pictures |= {f"game/planter_{p.replace(' ', '_')}.png" for p in PLANTERS}
    pictures |= {f"game/nectar_{n}.png" for n in NECTAR_FIELDS}
    assert [p for p in sorted(pictures) if not (docs / p).is_file()] == []


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_it_plans_planters_as_the_macro_does(tmp_path):
    page = page_data.PAGE.read_text(encoding="utf-8")
    start = page.index("const forecast = ")
    code = page[start:page.index("const planters = ", start)]
    dice, cases, wanted = random.Random(4), [], []
    for hive in list(NECTAR_PRESETS) * 8:
        own = dice.sample(PLANTERS, dice.randint(1, len(PLANTERS)))
        fields = NECTAR_PRESETS[hive][1]
        goals = [(n, dice.choice((p, 0, 50, 100))) for n, p in NECTAR_PRESETS[hive][0].items()]
        cfg = PlanterSettings(enabled=True, goals=[NectarGoal(*g) for g in goals],
                              allowed_planters={p: p in own for p in PLANTERS},
                              allowed_fields={f: f in fields for f in FIELD_PLANTERS})
        bars, course = planting.forecast(cfg, planting.Garden(), {}, 0.0, 48)
        cases.append([48, goals, fields, own])
        wanted.append(([(b.cycle, b.start, b.planter, b.field) for b in bars], course))
    script = tmp_path / "plan.js"
    script.write_text(f"""const D = {page_data.packed()};
{code}
console.log(JSON.stringify({json.dumps(cases)}.map(([h, g, f, o]) => forecast(h, g, f, new Set(o)))));
""", encoding="utf-8")
    out = json.loads(subprocess.run(["node", str(script)], capture_output=True, text=True,
                                    check=True, timeout=60).stdout)
    for got, (bars, course) in zip(out, wanted, strict=True):
        assert [(b["lane"], b["start"], b["planter"], b["field"]) for b in got["bars"]] == bars
        for nectar, line in course.items():
            assert got["course"][nectar] == pytest.approx(line, abs=0.5)


def test_the_discord_link_goes_to_our_invite():
    rules = [line.split() for line in (page_data.PAGE.parent / "_redirects").read_text().splitlines()
             if not line.startswith("#")]
    assert [r[0] for r in rules] == ["/discord"] and rules[0][1].startswith("https://discord.gg/")
    assert DISCORD.endswith("/discord") and 'href="/discord"' in page_data.PAGE.read_text(encoding="utf-8")
