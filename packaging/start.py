"""Where Honeywise Macro.exe starts."""

import multiprocessing
import sys
from pathlib import Path

from bssmacro import opening

if __name__ == "__main__":
    multiprocessing.freeze_support()
    opening.mark("Python")
    if len(sys.argv) == 1:      # a click on the icon, not a command
        opening.show_picture(Path(opening.__file__).parent / "gui")

    from bssmacro.__main__ import main

    opening.mark("macro")
    sys.exit(main())
