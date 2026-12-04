"""Start OnlyFlow with Windows, silently.

A shortcut named "OnlyFlow" in the user's Startup folder launches `pythonw run.pyw --background`:
the tray icon, keyboard hook and pill start; no window opens. Task Manager -> Startup apps lists it as
"OnlyFlow", so it can also be switched off there.
"""

import os
import subprocess
import sys
import winreg
from pathlib import Path

from .config import PROJECT_DIR

STARTUP_DIR = Path(os.environ.get("APPDATA", Path.home())) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
SHORTCUT = STARTUP_DIR / "OnlyFlow.lnk"
OLD_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"   # earlier builds used a registry entry
CREATE_NO_WINDOW = 0x08000000


def _pythonw() -> Path:
    return Path(sys.executable).with_name("pythonw.exe")


def is_enabled() -> bool:
    return SHORTCUT.exists()


def enable() -> None:
    """Create (or refresh) the Startup shortcut."""
    STARTUP_DIR.mkdir(parents=True, exist_ok=True)
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:OF_LNK);"
        "$s.TargetPath = $env:OF_TARGET; $s.Arguments = $env:OF_ARGS; $s.WorkingDirectory = $env:OF_DIR;"
        "$s.IconLocation = $env:OF_ICON; $s.Description = 'OnlyFlow - voice to text, runs in the background';"
        "$s.WindowStyle = 7; $s.Save()")   # 7 = minimized: no window flashes even briefly
    env = {**os.environ, "OF_LNK": str(SHORTCUT), "OF_TARGET": str(_pythonw()),
           "OF_ARGS": f'"{PROJECT_DIR / "run.pyw"}" --background', "OF_DIR": str(PROJECT_DIR),
           "OF_ICON": f"{PROJECT_DIR / 'assets' / 'onlyflow.ico'},0"}
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env,
                            creationflags=CREATE_NO_WINDOW, capture_output=True, text=True, timeout=30)
    if result.returncode != 0 or not SHORTCUT.exists():
        raise OSError(result.stderr.strip() or "PowerShell could not create the shortcut")
    _remove_old_registry_entry()


def disable() -> None:
    SHORTCUT.unlink(missing_ok=True)
    _remove_old_registry_entry()


def _remove_old_registry_entry() -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, OLD_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, "OnlyFlow")
    except OSError:
        pass
