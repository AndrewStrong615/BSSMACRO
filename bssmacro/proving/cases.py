"""The list of live failures, and whether a test replays each of them.

``tests/live/cases.yaml`` has one entry per failure seen in a live round::

    - id: cactus-stay-1222
      field: cactus
      check: stay
      cause: fell or lost its place
      seen: [final17 06:40:24]
      frames: frames/final17/cactus     # on the claude/live-frames branch
      state: open                       # or fixed

and the tests that replay it carry its id: ``@pytest.mark.live_case("cactus-stay-1222")``.
While a case is open its tests must fail (that shows they do replay the
failure); the change that fixes it sets ``state: fixed``, and from then on
they must pass, for good. A fix gets time on the PC once the case it is for is
fixed here: ``python -m bssmacro cases cactus`` shows what is still missing.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import yaml

from ..config import ROOT
from ..core.vision import cv2
from .scoreboard import CHECKS, TITLES

LEDGER = ROOT / "tests" / "live" / "cases.yaml"
FRAMES_BRANCH = "origin/claude/live-frames"
HEAD = """# Live failures and whether a test replays them. See bssmacro/proving/cases.py.
"""


@dataclass
class Case:
    id: str
    field: str
    check: str
    cause: str
    seen: list[str] = field(default_factory=list)       # round and time of day
    frames: str = ""
    state: str = "open"
    note: str = ""

    def __post_init__(self) -> None:
        if self.check not in CHECKS or self.state not in ("open", "fixed"):
            raise ValueError(f"Case {self.id}: check {self.check!r}, state {self.state!r}")


def load(path: Path = LEDGER) -> dict[str, Case]:
    cases = [Case(**c) for c in yaml.safe_load(path.read_text(encoding="utf-8")) or []]
    if len({c.id for c in cases}) != len(cases):
        raise ValueError(f"Two cases in {path} have the same id")
    return {c.id: c for c in cases}


def save(cases: dict[str, Case], path: Path = LEDGER) -> None:
    plain = [{k: v for k, v in asdict(c).items() if v} for c in cases.values()]
    path.write_text(HEAD + yaml.safe_dump(plain, sort_keys=False, allow_unicode=True, width=100),
                    encoding="utf-8")


def add_round(folder: Path, cases: dict[str, Case]) -> list[Case]:
    """Put a round's failures (``round.json``) on the list. One that is open
    already is noted there; one that was fixed is opened again under a new id,
    since its test didn't catch what happened this time."""
    data = json.loads((folder / "round.json").read_text(encoding="utf-8"))
    touched = []
    for p in data["problems"]:
        seen = [f"{folder.name} {at}" for at in p["at"]]
        case = next((c for c in cases.values() if c.state == "open" and
                     (c.field, c.check, c.cause) == (p["field"], p["check"], p["cause"])), None)
        if case is None:
            stem = f"{p['field'].replace(' ', '-')}-{p['check']}-" + \
                re.sub(r"\D", "", data["started"])[4:8]
            name, n = stem, 1
            while name in cases:
                n += 1
                name = f"{stem}-{n}"
            shots = f"{p['at'][0].replace(':', '')}-{p['field'].replace(' ', '_')}-{p['check']}"
            case = cases[name] = Case(name, p["field"], p["check"], p["cause"],
                                      frames=f"rounds/{folder.name}/failures/{shots}")
        case.seen += [s for s in seen if s not in case.seen]
        touched.append(case)
    return touched


# ------------------------------------------------------------- pictures
def _git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True,
                          timeout=120).stdout


def _show(name: str) -> bytes:
    """A file of the pictures' branch. Git downloads each one when it's first asked
    for, so one broken connection in a thousand pictures mustn't fail a replay."""
    for wait in (1, 5):
        try:
            return _git("show", f"{FRAMES_BRANCH}:{name}")
        except subprocess.SubprocessError:
            time.sleep(wait)
    return _git("show", f"{FRAMES_BRANCH}:{name}")


def frame_names(folder: str) -> list[str]:
    """The pictures in a folder of the claude/live-frames branch, in order
    (empty when that branch isn't here: ``git fetch origin claude/live-frames``)."""
    try:
        names = _git("ls-tree", "--name-only", FRAMES_BRANCH, folder.rstrip("/") + "/")
    except (OSError, subprocess.SubprocessError):
        return []
    return sorted(n for n in names.decode().splitlines() if n.endswith((".jpg", ".png")))


def frame(name: str) -> np.ndarray:
    """One picture from that branch, as the macro sees it (RGB)."""
    raw = np.frombuffer(_show(name), np.uint8)
    return cv2.imdecode(raw, cv2.IMREAD_COLOR)[:, :, ::-1].copy()


def text(name: str) -> str:
    """A log from that branch."""
    return _show(name).decode("utf-8", "replace")


# ------------------------------------------------------------- the tests
class _Replays:
    """Pytest plugin: keeps only the tests of the wanted cases, and notes how
    each one went."""

    def __init__(self, wanted: set[str]) -> None:
        self.wanted = wanted
        self.replays: dict[str, set[str]] = {}      # test -> the cases it replays
        self.went: dict[str, set[str]] = {}         # case -> outcomes

    def pytest_collection_modifyitems(self, items) -> None:
        for item in items:
            ids = {m.args[0] for m in item.iter_markers("live_case")} & self.wanted
            if ids:
                self.replays[item.nodeid] = ids
        items[:] = [i for i in items if i.nodeid in self.replays]

    def pytest_runtest_logreport(self, report) -> None:
        if report.when == "call" or not report.passed:
            went = "failed as expected" if report.skipped and hasattr(report, "wasxfail") \
                else report.outcome
            for case in self.replays.get(report.nodeid, ()):
                self.went.setdefault(case, set()).add(went)


def run_tests(cases: list[Case]) -> dict[str, str]:
    """Run the tests of these cases; what each case still needs ("": nothing)."""
    import pytest

    replays = _Replays({c.id for c in cases})
    pytest.main(["-q", "--no-header", "-p", "no:cacheprovider", str(ROOT / "tests")],
                plugins=[replays])
    return {c.id: _needs(c, replays.went.get(c.id, set())) for c in cases}


def _needs(case: Case, went: set[str]) -> str:
    if not went:
        return "a test that replays it"
    if "skipped" in went:
        return "its pictures: git fetch origin claude/live-frames"
    if case.state == "open":
        return "a fix; its test replays the failure" if went == {"failed as expected"} \
            else "state: fixed in cases.yaml, if that's what its passing test means"
    return "" if went == {"passed"} else "a new fix: its test fails again"


def report(cases: list[Case], needs: dict[str, str]) -> str:
    if not cases:
        return "No live failures on the list for these fields."
    return "\n".join(
        f"{'ok  ' if not needs[c.id] else 'OPEN'} {c.id:32s} {TITLES[c.check]}: {c.cause}"
        + (f"\n{'':37s} needs {needs[c.id]}" if needs[c.id] else "") for c in cases)
