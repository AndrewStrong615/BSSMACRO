"""Where Honeywise Macro.exe starts."""

import multiprocessing
import sys

from bssmacro.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
