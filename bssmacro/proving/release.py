"""May the test version become andrew's version?

andrew's copy updates itself from ``main``, so whatever is merged there is on
his PC the next time he opens the macro. Fixes go to ``test`` instead, and
``main`` only takes ``test`` after a clean live round of all 17 fields on that
very code. ``python -m bssmacro release data/rounds/<round>`` checks that and
writes the proof (``proof/``) the pull request to ``main`` must carry;
``release --check`` is what the pull request's own check runs. It scores the
log again rather than trust what the round wrote down.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from ..config import ROOT
from .scoreboard import COUNTED, Scoreboard, score_log

PROOF = ROOT / "proof"
# What decides how the macro plays. Tests, tools and notes may change after
# the round; these may not.
PLAYS = ("bssmacro", "data/presets", "requirements.txt", "start.bat", "start.command")


def score(folder: Path) -> Scoreboard:
    with (folder / "macro.log").open(encoding="utf-8") as lines:
        return score_log(lines)


def changed_since(commit: str, root: Path = ROOT) -> list[str] | None:
    """Files that play a part and differ from ``commit`` (None: can't tell)."""
    try:
        out = subprocess.run(["git", "-C", str(root), "diff", "--name-only", commit, "HEAD", "--",
                              *PLAYS], check=True, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.split("\n")[:-1]


def problems(folder: Path, root: Path = ROOT) -> list[str]:
    """Why the round in ``folder`` doesn't let this code out; empty if it does."""
    info = json.loads((folder / "round.json").read_text(encoding="utf-8"))
    board, why = score(folder), []
    if not board.clean:
        why.append(f"The round wasn't clean. {board.summary()}")
        why += [f"  {p.field}: {p.cause} at {', '.join(p.at)}" for p in board.problems if p.check in COUNTED]
        why += [f"  {f}: {c} wasn't tested" for f, c in board.untested]
    if not info["commit"] or info["changed"]:
        why.append("The round was played on code that was never committed.")
    else:
        changed = changed_since(info["commit"], root)
        if changed is None:
            why.append(f"The commit the round was played on ({info['commit'][:7]}) isn't here.")
        elif changed:
            why.append(f"Changed since the round: {', '.join(changed)}")
    return why


def write_proof(folder: Path, proof: Path = PROOF) -> None:
    """Copy the round for the pull request, without the log's debug lines."""
    proof.mkdir(exist_ok=True)
    with (folder / "macro.log").open(encoding="utf-8") as lines:
        kept = [line for line in lines if " DEBUG " not in line[:16]]
    (proof / "macro.log").write_text("".join(kept), encoding="utf-8")
    (proof / "round.json").write_text((folder / "round.json").read_text(encoding="utf-8"),
                                      encoding="utf-8")
    (proof / "SCOREBOARD.md").write_text(score(proof).markdown() + "\n", encoding="utf-8")
