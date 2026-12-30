"""Prints the release notes of a version: its part of CHANGES.md, and how to install it.

    python packaging/notes.py 0.5.3
"""

import re
import sys
from pathlib import Path

INSTALL = """\
**To install:** download `Honeywise-Macro-Setup.exe` below and open it. Windows 10 or 11, 64-bit. \
Windows may say it "protected your PC", because the app is new and not signed: choose **More info**, \
then **Run anyway**. If you have Honeywise Macro already, it offers this update when it opens.

Something wrong? Settings > Report a problem saves a file you can add to \
[an issue](https://github.com/AndrewStrong615/HONEYWISE/issues/new/choose)."""


def notes(version: str, changes: str) -> str:
    part = re.search(rf"^## {re.escape(version)}\n(.*?)(?=^## |\Z)", changes, re.M | re.S)
    if not part or not part[1].strip():
        raise SystemExit(f"CHANGES.md says nothing about {version}. Write what's new for players.")
    return f"{part[1].strip()}\n\n{INSTALL}\n"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(notes(sys.argv[1], (Path(__file__).parents[1] / "CHANGES.md").read_text(encoding="utf-8")))
