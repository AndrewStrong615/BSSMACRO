"""The macro's own words, as people read them: in its window and on its web page."""

from __future__ import annotations

import re


def nice(name: str) -> str:
    return " ".join(w if w in ("of", "in") else w[:1].upper() + w[1:]
                    for w in name.split()) if name.islower() else name


def doing(task: str) -> tuple[str, str]:
    """The macro's own words for what it does, as a line and a headline."""
    if m := re.match(r"Gathering in (.+?)(?: \((?:AI|pattern) .*)?$", task):
        return "Gathering in", nice(m[1])
    if m := re.match(r"Travelling: (.+?)(_cannon)?( \(cannon\))?$", task):
        way = "By cannon" if m[2] or m[3] else "On foot"
        name = m[1]
        if name.endswith("_to_hive"):
            return "Now", "Going home"
        name = re.sub(r"^(collect|quest|field|bug|boss)_|^hive_to_|_(planter|route)$", "", name)
        return f"{way} to", nice(name.replace("_", " "))
    return "Now", (task[:1].upper() + task[1:]) or "Starting"


def kind(task: str) -> str:
    """What a task counts as in the hourly report, as in Natro's: "g" gathering,
    "h" making honey, "o" other."""
    if task.startswith("Gathering"):
        return "g"
    return "h" if task.startswith(("Converting honey", "Waiting for balloon")) else "o"
