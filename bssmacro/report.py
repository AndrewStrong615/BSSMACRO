"""A problem report: one zip with what somebody else needs to find out what went wrong, and
nothing that says who you are.

In it: the end of the log, the settings, what this PC is like, and what you write yourself.
Left out: every Discord, server and web page setting, and pictures, which show your name and
the chat. The log is gone over for the rest (``clean``). It's saved on this PC and sent nowhere.
"""

from __future__ import annotations

import logging
import os
import platform
import re
import sys
import time
import zipfile
from pathlib import Path

import yaml

from . import __version__
from .config import DATA_DIR, Config
from .presets import shared_text

log = logging.getLogger(__name__)

LOG_BYTES = 3_000_000                       # of the end of the log: a day or so
LOGS = ("macro.log", "macro.log.1")         # the newest first
CRASHES = "crash.log"
# Settings that presets leave out as this PC's own, but that tell nothing about anybody.
HARMLESS = {"character": None, "hotkeys": None, "capture": None,
            "reconnect": ("enabled", "fallback_public", "hive_slot", "check_seconds",
                          "scheduled_restart_hours"),
            "dashboard": ("enabled", "lan", "remote", "remote_picture")}
GONE = "[removed]"
_PRIVATE = [
    # The name in C:\Users\name, also with its backslashes doubled, and in /home/name.
    (re.compile(r"""((?:[a-z]:)?[\\/]+(?:users|home)[\\/]+)[^\\/"'\n<>|:*?]+""", re.I), rf"\1{GONE}"),
    # Of an address only what kind it is: the rest can hold a key or a server's code.
    (re.compile(r"\b([a-z][a-z0-9+.\-]*):(?://|(?=placeid))[^\s\"'<>]+", re.I), rf"\1://{GONE}"),
    (re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"), GONE),
    (re.compile(r"\b((?:access|link|share)?-?_?(?:code|token|key|secret|password))(\s*[=:]\s*)[^\s,;&]+", re.I),
     rf"\1\2{GONE}"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), GONE),
    (re.compile(r"\b\d{17,20}\b"), GONE),   # a Discord user, channel or server
    (re.compile(r"(trade request to|teleport to)[^\n]*", re.I), rf"\1 {GONE}"),    # other players
    # What your other accounts are called (relay.py, team.py), often their names in Roblox.
    (re.compile(r"((?:INFO|WARNING)\s+)[^\n]+?( is connected\.| isn't connected any more\.| wants us in "
                r"| is on a private server\.)"), rf"\1{GONE}\2"),
    (re.compile(r"(is called “)[^”\n]*(” already)"), rf"\1{GONE}\2"),
    (re.compile(r"(INFO\s+Sending )[^\n]+( to )"), rf"\1{GONE}\2"),
]


def secrets(cfg: Config) -> list[str]:
    """What's typed in the settings that nobody else may see, longest first."""
    d, w, r = cfg.discord, cfg.dashboard, cfg.relay
    found = [cfg.reconnect.private_server_link, d.webhook_url, d.ping_user_id, d.bot_token,
             d.bot_channel_id, d.reports_channel_id, d.problems_channel_id, *d.bot_allowed_users, w.site,
             r.code, r.address, r.site, r.site.partition("://")[2].rstrip("/")]
    return sorted({str(s).strip() for s in found if len(str(s).strip()) >= 4}, key=len, reverse=True)


def clean(text: str, cfg: Config) -> str:
    for secret in secrets(cfg):
        text = text.replace(secret, GONE)
    for pattern, instead in _PRIVATE:
        text = pattern.sub(instead, text)
    return text


def _end_of(path: Path, most: int) -> str:
    with path.open("rb") as file:
        size = file.seek(0, os.SEEK_END)
        file.seek(max(0, size - most))
        data = file.read()
    if size > most:
        data = data.partition(b"\n")[2]     # not from halfway a line
    return data.decode("utf-8", "replace")


def the_log(folder: Path, cfg: Config) -> str:
    """The end of the log, also what's in the file before the newest."""
    parts, left = [], LOG_BYTES
    for name in LOGS:
        if left > 0 and (folder / name).is_file():
            parts.insert(0, _end_of(folder / name, left))
            left -= len(parts[0])
    return clean("".join(parts), cfg)


def settings(cfg: Config) -> str:
    whole = cfg.to_dict()
    own = {part: {k: v for k, v in whole[part].items() if keys is None or k in keys}
           for part, keys in HARMLESS.items()}
    own["gather"] = {k: whole["gather"][k] for k in ("sprinkler", "sprinkler_slot")}
    return shared_text(cfg) + "\n# This PC's own\n" + yaml.safe_dump({"own": own}, sort_keys=False)


def _memory() -> str:
    if sys.platform != "win32":
        return "unknown"
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong),
                    *((name, ctypes.c_ulonglong) for name in "total free page page_free virtual "
                      "virtual_free more".split())]

    status = Status(size=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return f"{status.total / 2 ** 30:.0f} GB, {status.load}% in use"


def this_pc() -> str:
    return "\n".join([
        f"Honeywise Macro {__version__}{'' if getattr(sys, 'frozen', False) else ' (from the source)'}",
        f"Windows: {platform.platform()}",
        f"Processor: {platform.processor() or platform.machine()}, {os.cpu_count()} threads",
        f"Memory: {_memory()}"])


def save(folder: Path, cfg: Config, words: str = "", checks=(), data: Path = DATA_DIR,
         when: float | None = None) -> Path:
    """Make the report in ``folder``, and say where it is. ``checks``: checkup.look_over's."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H.%M.%S", time.localtime(when))
    path = folder / f"Honeywise report {stamp}.zip"
    found = "\n".join(f"{'ok ' if c.ok else 'BAD'}  {c.name}: {c.says}" for c in checks)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("what happened.txt", clean(words.strip(), cfg) or "Nothing was written.")
        out.writestr("this pc.txt", this_pc() + ("\n\n" + found if found else "") + "\n")
        out.writestr("settings.yaml", settings(cfg))
        out.writestr("log.txt", the_log(data, cfg) or "There's no log yet.")
        if (data / CRASHES).is_file() and (data / CRASHES).stat().st_size:
            out.writestr("crash.txt", clean(_end_of(data / CRASHES, 200_000), cfg))
    log.info("Saved a problem report")
    return path
