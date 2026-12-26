"""Fail if a packed file needs a Visual C++ library that isn't packed too: this machine has
them all, but a new PC may not. ``python packaging/check_dlls.py "dist/Honeywise Macro"``"""

import re
import sys
from pathlib import Path

import pefile

files = [p for p in Path(sys.argv[1]).rglob("*") if p.suffix.lower() in (".dll", ".pyd", ".exe")]
have = {p.name.lower() for p in files}
missing = set()
for path in files:
    with pefile.PE(str(path), fast_load=True) as pe:
        pe.parse_data_directories([pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
        for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
            name = entry.dll.decode().lower()
            if re.match(r"(msvcp|vcruntime|concrt|vcomp|mfc)\d", name) and name not in have:
                missing.add(f"{path.name} needs {name}")
print(f"{len(files)} programs and libraries, {len(missing)} with something missing")
print("\n".join(sorted(missing)))
sys.exit(bool(missing))
