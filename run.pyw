"""Double-click launcher (runs without a console window)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    # Guarded: the speech engine is started with multiprocessing "spawn", which imports this file again
    # in the child process; without the guard that child would start a second OnlyFlow.
    from onlyflow.__main__ import main

    sys.exit(main())
