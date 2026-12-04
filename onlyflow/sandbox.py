"""OnlyFlow must always run as a normal Windows program, never inside another app's sandbox.

Packaged Windows apps (MSIX, for example the Claude desktop app) run every program they start in their own container.
Windows then silently redirects that program's AppData writes to
%LOCALAPPDATA%\\Packages\\<app>\\LocalCache\\Roaming. An OnlyFlow started from such an app saved its settings and history
there, while the OnlyFlow Windows starts at login read the real %APPDATA%\\OnlyFlow: two different settings files, and
after every restart the keys and shortcuts looked "reset". This module:

  * detects that OnlyFlow was started inside a package container and hands the start over to Windows (the
    "OnlyFlow keep-alive" scheduled task runs outside any container), and
  * on a normal start, takes over newer settings and history that an earlier contained copy left behind.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import time
from pathlib import Path

APPMODEL_ERROR_NO_PACKAGE = 15700
KEEPALIVE_TASK = "OnlyFlow keep-alive"


_contained: bool | None = None


def in_package() -> bool:
    """True when this process's AppData writes are redirected into a packaged app's container.

    Checked for real: Windows may redirect a program started by a packaged app even when that program has no
    package identity of its own (GetCurrentPackageFullName then says "no package"), so a probe file is written to
    %APPDATA% and looked for in the containers' LocalCache folders.
    """
    global _contained
    if _contained is not None:
        return _contained
    _contained = False
    try:
        length = ctypes.c_uint32(0)
        if ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(length), None) != APPMODEL_ERROR_NO_PACKAGE:
            _contained = True
            return True
    except (AttributeError, OSError):
        pass
    appdata = os.environ.get("APPDATA")
    local = os.environ.get("LOCALAPPDATA")
    if not appdata or not local:
        return False
    name = f".onlyflow-probe-{os.getpid()}"
    probe = Path(appdata) / name
    try:
        probe.write_text("probe", encoding="utf-8")
        try:
            _contained = any((pkg / "LocalCache" / "Roaming" / name).exists()
                             for pkg in (Path(local) / "Packages").iterdir())
        finally:
            probe.unlink(missing_ok=True)
    except OSError:
        pass
    return _contained


def hand_off() -> bool:
    """Ask Windows to start OnlyFlow outside the container (through the keep-alive task). True if it was asked."""
    try:
        r = subprocess.run(["schtasks", "/run", "/tn", KEEPALIVE_TASK], capture_output=True, timeout=15,
                           creationflags=0x08000000)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def container_copies() -> list[Path]:
    """OnlyFlow data folders that package containers created (newest settings first)."""
    root = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Packages"
    found = []
    try:
        for pkg in root.iterdir():
            folder = pkg / "LocalCache" / "Roaming" / "OnlyFlow"
            if (folder / "settings.json").is_file():
                found.append(folder)
    except OSError:
        return []
    return sorted(found, key=lambda f: (f / "settings.json").stat().st_mtime, reverse=True)


def import_newer(data_dir: Path) -> str | None:
    """Normal (not contained) start: if a container holds newer OnlyFlow data, move it here.

    The current folder is kept first as OnlyFlow.before-import-<time>; the container folder is renamed afterwards
    so it can never be read again. Returns a line for the start-up diary, or None when there was nothing to do.
    """
    if in_package():
        return None
    copies = container_copies()
    if not copies:
        return None
    src = copies[0]
    ours = data_dir / "settings.json"
    # the container copy wins when it is newer, or when it holds more saved API keys (ours may have been touched
    # just now by a start that loaded old settings; losing keys is the worst mistake)
    keep_ours = ours.is_file() and ours.stat().st_mtime >= (src / "settings.json").stat().st_mtime \
        and _key_count(ours) >= _key_count(src / "settings.json")
    if keep_ours:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for folder in copies:   # older than ours: set aside so it is never mixed in later
            _rename(folder, folder.with_name(f"OnlyFlow.old-{stamp}"))
        return f"set aside older OnlyFlow data from app containers: {', '.join(str(c) for c in copies)}"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if data_dir.exists():
        shutil.copytree(data_dir, data_dir.with_name(f"OnlyFlow.before-import-{stamp}"), dirs_exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = data_dir / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)
    for folder in copies:
        _rename(folder, folder.with_name(f"OnlyFlow.imported-{stamp}"))
    return f"imported newer settings and history from {src} (previous data kept as OnlyFlow.before-import-{stamp})"


def _key_count(settings_file: Path) -> int:
    try:
        import json
        data = json.loads(settings_file.read_text(encoding="utf-8"))
        return sum(1 for e in data.get("api_keys") or [] if isinstance(e, dict) and e.get("key"))
    except (OSError, ValueError, AttributeError):
        return 0


def _rename(src: Path, dst: Path) -> None:
    try:
        src.rename(dst)
    except OSError:
        pass
