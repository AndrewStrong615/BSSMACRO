"""Puts the macro's own numbers in the web page: ``python packaging/page_data.py``.

The animation and the planter planner on docs/index.html work with these, so
that the page shows what the macro does. tests/test_page.py fails when they differ.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "index.html"
BLOCK = re.compile(r'(<script type="application/json" id="data">)(.*?)(</script>)', re.S)


def data() -> dict:
    from bssmacro.config import NECTAR_PRESETS, AIGatherSettings
    from bssmacro.core.tokens import HIVE_PRIORITY
    from bssmacro.planterdata import FIELD_PLANTERS, NECTAR_FIELDS, PLANTERS
    from bssmacro.tasks.choose import Buffs

    return {
        "priority": AIGatherSettings().token_priority,
        "hive": HIVE_PRIORITY,
        "once": Buffs.ONCE,
        "stacks": Buffs.STACKS,
        "planters": PLANTERS,
        "grow": FIELD_PLANTERS,
        "nectars": NECTAR_FIELDS,
        "goals": NECTAR_PRESETS,
    }


def packed() -> str:
    return json.dumps(data(), separators=(",", ":"))


def on_page() -> str:
    return BLOCK.search(PAGE.read_text(encoding="utf-8"))[2]


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    text = PAGE.read_text(encoding="utf-8")
    PAGE.write_text(BLOCK.sub(lambda m: m[1] + packed() + m[3], text), encoding="utf-8")
