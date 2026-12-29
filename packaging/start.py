"""Where Honeywise Macro.exe starts."""

import multiprocessing
import sys

from bssmacro import opening

opening.mark("Python")

from bssmacro.__main__ import main  # noqa: E402

opening.mark("macro")

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
