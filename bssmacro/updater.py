"""Self-updater: download the newest version from GitHub and install it in
place, keeping your settings, your own routes, templates and timers.

It asks GitHub for the latest commit on the ``main`` branch, and if that is
newer than what is installed, downloads that commit's zip and copies it over
the install folder. Files that an earlier update installed but the new
version no longer has are removed. Anything you made yourself is never
touched.

Runs automatically from ``start.bat`` / ``start.command`` and from the
"Check for updates" button. By hand: ``python -m bssmacro update``.

The installed program (Honeywise-Macro-Setup.exe) has no source folder to update: it
gets the newest release instead, see ``installed``.
"""

from __future__ import annotations

import errno
import hashlib
import io
import json
import logging
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable

from .config import DATA_DIR, ROOT

log = logging.getLogger(__name__)

REPO = "AndrewStrong615/HONEYWISE"
# Our own address for the Discord invite (docs/_redirects), so that a new invite also works in old copies.
DISCORD = "https://honeywise.andrew-strong.workers.dev/discord"
BRANCH = "main"
INSTALL_FILE = DATA_DIR / "installed.json"

# Never overwritten or deleted by an update (paths relative to the install).
KEEP_PREFIXES = (
    ".venv/", ".git/", "data/routes/", "data/templates/", "data/state.json",
    "data/state.tmp", "data/macro.log", "data/calibration.png", "data/installed.json",
    "data/requirements.sha256", "data/training/", "data/models/",
    "data/shots/",
)
# Copied only if missing, so your saved settings survive.
KEEP_IF_EXISTS = ("data/presets/",)


@dataclass
class UpdateInfo:
    available: bool
    latest: str
    installed: str | None
    message: str = ""
    setup: str = ""         # the installed program: where its next setup is, and its SHA-256
    sha256: str = ""


def _get(url: str, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "HoneywiseMacro-updater",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def in_words(exc: BaseException) -> str:
    """What went wrong with an update, for somebody who doesn't know what a socket is."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (403, 429):
            return "GitHub is busy. Try again in an hour."
        return f"GitHub gave an error ({exc.code}). Try again later."
    if isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return "It can't reach GitHub. Check your internet, and try again."
    if isinstance(exc, PermissionError):
        return "Windows wouldn't let it write the file. A virus scanner may be holding it back."
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "Your disk is full."
    return str(exc) or type(exc).__name__


def read_install(root: Path = ROOT) -> dict:
    path = root / "data" / "installed.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def check(fetch: Callable[[str], bytes] = _get, root: Path = ROOT) -> UpdateInfo:
    """Compare the installed commit with the latest on GitHub."""
    data = json.loads(fetch(f"https://api.github.com/repos/{REPO}/commits/{BRANCH}"))
    latest = data["sha"]
    message = summary_line(data.get("commit", {}).get("message") or "")
    installed = read_install(root).get("commit")
    return UpdateInfo(latest != installed, latest, installed, message)


def summary_line(message: str) -> str:
    """First line of a commit message; for a merged pull request, its title."""
    lines = [ln.strip() for ln in message.splitlines() if ln.strip()]
    if not lines:
        return ""
    if lines[0].startswith("Merge pull request") and len(lines) > 1:
        return lines[1]
    return lines[0]


def _protected(rel: str) -> bool:
    return any(rel == p.rstrip("/") or rel.startswith(p) for p in KEEP_PREFIXES)


def apply_zip(archive: bytes, commit: str, root: Path = ROOT) -> list[str]:
    """Install a GitHub zipball into ``root``. Returns the files written."""
    root = Path(root).resolve()
    previous = set(read_install(root).get("files", []))
    written: list[str] = []
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        members = [m for m in zf.infolist() if not m.is_dir()]
        for m in members:
            parts = PurePosixPath(m.filename).parts
            if len(parts) < 2:
                continue
            rel_path = PurePosixPath(*parts[1:])        # drop "BSSMACRO-<sha>/"
            rel = rel_path.as_posix()
            if rel_path.is_absolute() or ".." in rel_path.parts:
                raise ValueError(f"Unsafe path in update: {m.filename}")
            if _protected(rel):
                continue
            target = (root / rel).resolve()
            if root not in target.parents:
                raise ValueError(f"Unsafe path in update: {m.filename}")
            if rel.startswith(KEEP_IF_EXISTS) and target.exists():
                written.append(rel)
                continue
            data = zf.read(m)
            # Skip unchanged files, so a running start.bat is never rewritten
            # needlessly.
            if not (target.exists() and target.read_bytes() == data):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            written.append(rel)

    # Remove files an earlier update installed that this version dropped.
    for rel in sorted(previous - set(written)):
        if _protected(rel) or rel.startswith(KEEP_IF_EXISTS):
            continue
        path = root / rel
        if path.is_file():
            path.unlink()
            log.info("Removed %s (no longer part of Honeywise Macro)", rel)

    install = root / "data" / "installed.json"
    install.parent.mkdir(parents=True, exist_ok=True)
    install.write_text(json.dumps({"commit": commit, "files": sorted(written)}, indent=2))
    return written


def update(fetch: Callable[[str], bytes] = _get, root: Path = ROOT,
           force: bool = False) -> UpdateInfo:
    """Check, and install the latest version if it is newer."""
    info = check(fetch, root)
    if not info.available and not force:
        log.info("Honeywise Macro is up to date (%s)", info.latest[:7])
        return info
    log.info("Updating Honeywise Macro to %s: %s", info.latest[:7], info.message)
    archive = fetch(f"https://codeload.github.com/{REPO}/zip/{info.latest}")
    files = apply_zip(archive, info.latest, root)
    log.info("Installed %d files", len(files))
    return info


def _requirements_hash(root: Path) -> str:
    path = Path(root) / "requirements.txt"
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def requirements_changed(root: Path = ROOT) -> bool:
    """True when requirements.txt differs from the last successful install."""
    stamp = Path(root) / "data" / "requirements.sha256"
    try:
        return stamp.read_text().strip() != _requirements_hash(root)
    except OSError:
        return True


def mark_requirements_installed(root: Path = ROOT) -> None:
    stamp = Path(root) / "data" / "requirements.sha256"
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(_requirements_hash(root))
