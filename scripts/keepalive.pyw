"""OnlyFlow keep-alive: started by Windows every few minutes (scheduled task "OnlyFlow keep-alive").

If OnlyFlow is running it does nothing and exits at once (no Qt, no models: a fraction of a second, almost no
battery). If OnlyFlow is not running (it closed, crashed or Windows ended it), it starts it again in the background,
so the shortcuts can never stay gone. A copy the user quit on purpose from the tray stays quit until the next
Windows login (the tray "Quit" leaves a marker file that this script respects).
"""

import os
import subprocess
import sys
from pathlib import Path

PIPE = r"\\.\pipe\OnlyFlow-single-instance"
APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "OnlyFlow"
QUIT_MARKER = DATA_DIR / "quit-by-user"


def running() -> bool:
    # list the pipes instead of opening ours: opening it is a connection, and OnlyFlow must not even notice
    try:
        return "OnlyFlow-single-instance" in os.listdir("\\\\.\\pipe\\")
    except OSError:
        return os.path.exists(PIPE)


def main() -> int:
    if running():
        return 0
    if QUIT_MARKER.exists():
        return 0
    pythonw = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        pythonw = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(pythonw), str(APP_DIR / "run.pyw"), "--background"], cwd=str(APP_DIR),
                     creationflags=0x08000000 | 0x00000008)   # no window, detached
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(DATA_DIR / "startup.log", "a", encoding="utf-8") as f:
            import time
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} keep-alive: OnlyFlow was not running; started it\n")
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
