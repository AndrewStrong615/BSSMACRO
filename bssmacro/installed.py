"""What only the installed program does (Honeywise Macro.exe, built by ``packaging/``).

Its folder is replaced by every update, so settings, routes and the log live in
``%LOCALAPPDATA%\\Honeywise Macro``. It updates by running the setup of the newest
release on GitHub, which starts the program again when it's done.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from . import __version__
from .config import APP, DATA_DIR, ROOT
from .updater import REPO, UpdateInfo, _get

log = logging.getLogger(__name__)

SETUP = "Honeywise-Macro-Setup.exe"
MUTEX = "HoneywiseMacro.running"          # packaging/setup.iss looks for it too

# What the program was called until version 0.3.0 (Dec 2026).
OLD_DATA_DIR = DATA_DIR.with_name("BSSMacro")

_mutex = None


def bring_settings(old: Path = OLD_DATA_DIR, new: Path = DATA_DIR) -> None:
    """Take over the settings, routes and log from under the old name, once."""
    if new.exists() or not old.is_dir():
        return
    try:
        old.rename(new)
    except OSError:         # something in it is open: leave it, and take a copy
        shutil.copytree(old, new, dirs_exist_ok=True)


def first_files(source: Path = ROOT / "data", target: Path = DATA_DIR) -> None:
    """Put the files the program comes with in the settings folder, unless they're there.
    No settings: having none is how the window knows to ask the first questions."""
    for path in source.rglob("*"):
        to = target / path.relative_to(source)
        if path.is_file() and not to.exists() and path.parent.name != "presets":
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, to)


def first_copy() -> bool:
    """False if Honeywise Macro is open already, which then comes to the front: two would both play."""
    global _mutex
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    _mutex = kernel32.CreateMutexW(None, False, MUTEX)
    if ctypes.get_last_error() != 183:      # ERROR_ALREADY_EXISTS
        return True
    user32 = ctypes.WinDLL("user32")
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    window = user32.FindWindowW(None, "Honeywise Macro")
    # Hidden means it's playing, as its small bar: leave the keyboard with the game.
    if window and user32.IsWindowVisible(window):
        user32.ShowWindow(window, 9)        # SW_RESTORE
        user32.SetForegroundWindow(window)
    return False


@contextmanager
def plain_dlls():
    """Start other programs in here. Windows would have them look for their DLLs in our
    folder first: PyInstaller sets that for us, and programs we start take it over."""
    if not APP:
        yield
        return
    import ctypes

    ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        yield
    finally:
        ctypes.windll.kernel32.SetDllDirectoryW(sys._MEIPASS)


# ------------------------------------------------------------------- updates
def _number(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def check(fetch: Callable[[str], bytes] = _get, current: str = __version__) -> UpdateInfo:
    """Compare this version with the newest release."""
    try:
        release = json.loads(fetch(f"https://api.github.com/repos/{REPO}/releases/latest"))
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        return UpdateInfo(False, current, current)      # nothing is published yet
    latest = release["tag_name"].lstrip("v")
    setup = next((a for a in release["assets"] if a["name"] == SETUP), None)
    if setup is None or _number(latest) <= _number(current):
        return UpdateInfo(False, latest, current)
    return UpdateInfo(True, latest, current, f"Honeywise Macro {latest}",
                      setup["browser_download_url"],
                      (setup.get("digest") or "").removeprefix("sha256:"))


def download(info: UpdateInfo, progress: Callable[[int], None] = lambda pct: None,
             open_url=urllib.request.urlopen) -> Path:
    """Fetch the new version's setup, and make sure it's the file GitHub has."""
    path = Path(tempfile.mkdtemp(prefix="HoneywiseMacro-")) / SETUP
    seen, got, told = hashlib.sha256(), 0, -1
    request = urllib.request.Request(info.setup, headers={"User-Agent": "HoneywiseMacro-updater"})
    with open_url(request, timeout=60) as resp, path.open("wb") as out:
        size = int(resp.headers.get("Content-Length") or 0)
        while block := resp.read(1 << 18):
            out.write(block)
            seen.update(block)
            got += len(block)
            if size and got * 100 // size != told:
                told = got * 100 // size
                progress(told)
    if seen.hexdigest() != info.sha256:
        shutil.rmtree(path.parent, ignore_errors=True)
        raise OSError("The download was damaged. Please try again.")
    return path


def run_setup(path: Path) -> None:
    """Start the setup, which waits for us to close. The caller must exit right after."""
    global _mutex
    if _mutex:
        import ctypes
        from ctypes import wintypes

        ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(_mutex))
        _mutex = None
    # The setup opens the new version, which must not take itself for a part of this one.
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    with plain_dlls():
        subprocess.Popen([str(path), "/SILENT", "/NORESTART", "/relaunch=1"], env=env)
