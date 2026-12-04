"""Keeps the user's settings safe: every change is backed up, in two places, and a start-up that finds factory
settings (no API keys, factory shortcuts) puts the last good backup back instead of carrying on with them.

Why: after a restart of the laptop OnlyFlow came up with its factory settings (no API keys, Tab as the only shortcut)
while settings.json on disk was still intact. Whatever the cause at start-up, the user's choices must never be lost
or silently replaced, so there are always copies to go back to and a check that notices when the running settings
are not the user's."""

import hashlib
import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

KEEP = 60                    # backups kept per folder (a new one is written only when the settings really changed)
STAMP = "settings-%Y%m%d-%H%M%S-%f"


def backup_dirs(data_dir: Path, project_dir: Path) -> list[Path]:
    """Two folders on different places: next to the settings, and one on the drive of the app (E:), which is not
    touched when Windows or a cleaner resets the profile's AppData."""
    return [data_dir / "backups", project_dir.parent / "OnlyFlow-settings-backup"]


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def has_user_data(data: dict, defaults: dict) -> bool:
    """True when the settings hold something the user chose: a key, another shortcut, words, snippets, languages."""
    if not isinstance(data, dict):
        return False
    if any((e or {}).get("key") for e in data.get("api_keys") or [] if isinstance(e, dict)):
        return True
    if data.get("shortcuts") and data.get("shortcuts") != defaults.get("shortcuts"):
        return True
    for key in ("dictionary", "replacements", "snippets", "languages", "custom_commands"):
        if data.get(key):
            return True
    for key in ("hold_ms", "ai_source", "cloud_stt", "output_language", "microphone", "styles", "cleanup"):
        if key in data and data[key] != defaults.get(key):
            return True
    return False


def _read_json(path: Path) -> dict | None:
    for _ in range(5):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except ValueError:
            return None
        except OSError:
            time.sleep(0.2)
    return None


def snapshot(text: str, dirs: list[Path]) -> None:
    """Write `text` (the settings JSON) as a new dated backup in every folder, unless the newest one is the same."""
    digest = _digest(text)
    name = datetime.now().strftime(STAMP) + ".json"
    for folder in dirs:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            existing = sorted(folder.glob("settings-*.json"))
            if existing:
                try:
                    if _digest(existing[-1].read_text(encoding="utf-8")) == digest:
                        continue
                except OSError:
                    pass
            tmp = folder / (name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, folder / name)
            for old in sorted(folder.glob("settings-*.json"))[:-KEEP]:
                try:
                    old.unlink()
                except OSError:
                    pass
        except OSError:
            log.warning("Could not write a settings backup to %s", folder, exc_info=True)


def best_backup(dirs: list[Path], defaults: dict) -> tuple[dict, Path] | None:
    """The newest backup that holds the user's choices (looked for in every folder)."""
    found: list[tuple[str, Path]] = []
    for folder in dirs:
        try:
            found += [(p.name, p) for p in folder.glob("settings-*.json")]
        except OSError:
            continue
    for _, path in sorted(found, reverse=True):
        data = _read_json(path)
        if data is not None and has_user_data(data, defaults):
            return data, path
    return None
