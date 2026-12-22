"""Score the token finder and the AI's choices on saved screenshots.

Uses screenshots whose tokens have been boxed (``bssmacro label``), so the
right answer is known. It answers two of andrew's four checks on real
pictures: does the finder see every token, and does the AI pick the one it
should. Walking needs a game that reacts; :mod:`.sim` covers that.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from ..core import vision
from ..core.tokens import Token, TokenDetector, pick_target, priorities_for
from ..core.vision import cv2
from . import FRAME_DIR, LABEL_DIR
from . import dataset as ds


@dataclass
class FrameScore:
    frames: int = 0
    tokens: Counter = field(default_factory=Counter)      # boxed by hand, by kind
    found: Counter = field(default_factory=Counter)       # of those, reported at all
    named: Counter = field(default_factory=Counter)       # ...and with the right name
    false: Counter = field(default_factory=Counter)       # reported where there is no token
    choices: int = 0                # frames where some token was worth taking
    right_choice: int = 0           # the AI went for one as valuable as the best
    no_choice: int = 0              # it saw nothing worth taking
    chased_nothing: int = 0         # it went for something that isn't a token
    off_field: int = 0              # frames showing grass or path round the player

    def report(self) -> str:
        n, hit = sum(self.tokens.values()), sum(self.found.values())
        wrong = sum(self.false.values())
        lines = [f"{self.frames} labelled frames, {n} tokens"]
        if not self.frames:
            return lines[0]
        lines.append(f"Sees tokens:   {hit}/{n} ({_pct(hit, n)}), "
                     f"{_pct(sum(self.named.values()), n)} with the right name, "
                     f"{wrong / self.frames:.2f} false ones a frame")
        lines.append(f"Right token:   {self.right_choice}/{self.choices} "
                     f"({_pct(self.right_choice, self.choices)}); saw nothing worth it in "
                     f"{self.no_choice}, went for a false one in {self.chased_nothing}")
        lines.append(f"Off the field: {self.off_field}/{self.frames} frames")
        for kind, count in self.tokens.most_common():
            lines.append(f"  {kind:16s} {count:4d}  seen {_pct(self.found[kind], count):>4s}"
                         f"  named {_pct(self.named[kind], count):>4s}"
                         f"  false {self.false[kind]}")
        extra = {k: c for k, c in self.false.items() if k not in self.tokens}
        if extra:
            lines.append("  false only: " + ", ".join(f"{k} {c}" for k, c in extra.items()))
        return "\n".join(lines)


def _pct(a: float, b: float) -> str:
    return f"{100 * a / b:.0f}%" if b else "-"


def _kind(name: str) -> str:
    return "generic" if name == "other" else name


def match(boxes: list[ds.Box], found: list[Token]) -> dict[int, int]:
    """Pairs (label index -> detection index), nearest first.

    Centres within the token's half-size count as a hit. Box overlap would
    be too strict: a coin seen edge-on is a sliver, and some finders report
    only a radius.
    """
    pairs = []
    for i, b in enumerate(boxes):
        cx, cy = (b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2
        half = max(b.x1 - b.x0, b.y1 - b.y0) / 2
        for j, t in enumerate(found):
            d = math.hypot(t.x - cx, t.y - cy)
            if d <= max(6.0, half):
                pairs.append((d, i, j))
    out: dict[int, int] = {}
    used = set()
    for _d, i, j in sorted(pairs):
        if i not in out and j not in used:
            out[i] = j
            used.add(j)
    return out


def score_frame(frame, boxes: list[ds.Box], found: list[Token], ai, score: FrameScore) -> None:
    h, w = frame.shape[:2]
    pairs = match(boxes, found)
    score.frames += 1
    for i, b in enumerate(boxes):
        kind = _kind(b.name)
        score.tokens[kind] += 1
        if i in pairs:
            score.found[kind] += 1
            score.named[kind] += found[pairs[i]].kind == kind
    real = {j: i for i, j in pairs.items()}
    for j, t in enumerate(found):
        if j not in real:
            score.false[t.kind] += 1
    score.off_field += vision.off_field_score(frame) >= vision.OFF_FIELD_SCORE

    # What it would walk to, against what it would if it saw every token.
    # The frame's own scale: studs_per_pixel is for a full-size window.
    prios = priorities_for(ai)
    kw = dict(frame_size=(w, h), priorities=prios, position=(0.0, 0.0), bounds=(1e9, 1e9),
              studs_per_pixel=ai.studs_per_pixel * 2560 / w, max_studs=ai.hop_reach,
              min_priority=ai.min_priority)
    truth = [Token(int((b.x0 + b.x1) / 2), int((b.y0 + b.y1) / 2), 1, _kind(b.name))
             for b in boxes]
    best = pick_target(truth, **kw)
    got = pick_target(found, **kw)
    if got is not None and found.index(got.token) not in real:
        score.chased_nothing += 1
    if best is None:
        return
    score.choices += 1
    if got is None:
        score.no_choice += 1
    elif found.index(got.token) in real:
        took = truth[real[found.index(got.token)]].kind
        generic = prios.get("generic", 10)
        score.right_choice += prios.get(took, generic) >= prios.get(best.token.kind, generic)


def score_folder(detector: TokenDetector, ai, frame_dir: Path = FRAME_DIR,
                 label_dir: Path = LABEL_DIR, only: set[str] | None = None) -> FrameScore:
    """Score every labelled frame (or just the stems in ``only``)."""
    if cv2 is None:
        raise RuntimeError("OpenCV is needed to read the saved frames")
    out = FrameScore()
    for path in ds.labelled(frame_dir, label_dir):
        if only is not None and path.stem not in only:
            continue
        img = cv2.imread(str(path))
        if img is None:
            continue
        frame = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        h, w = frame.shape[:2]
        score_frame(frame, ds.read_labels(path, (w, h), label_dir) or [],
                    detector.detect(frame), ai, out)
    return out
