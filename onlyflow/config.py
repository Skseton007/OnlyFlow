"""Settings stored as JSON in %APPDATA%\\OnlyFlow (no account, no cloud)."""

import copy
import json
import logging
import os
import threading
import time
from pathlib import Path

from . import hinglishfix, vault

log = logging.getLogger(__name__)

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "OnlyFlow"
SETTINGS_PATH = DATA_DIR / "settings.json"

MODELS_DIR = PROJECT_DIR / "models"
CATEGORIES = ("personal", "work", "email", "other")
TONES = ("formal", "casual", "very_casual", "excited")

DEFAULTS = {
    "hold_ms": 300,
    # push_to_talk: hold to dictate. double_tap: double-tap it for hands-free. hands_free: its own toggle.
    "shortcuts": {"push_to_talk": ["tab"], "push_to_talk_more": [], "double_tap": True, "hands_free": [],
                  "copy_last": ["tab", "q"], "open_app": ["tab", "caps lock", "q"], "record_toggle": ["tab", "r"]},
    "settings_version": 4,
    # What the text is written in, whatever language is spoken: "hinglish" (Hindi in Roman letters + English),
    # "en", "bn", "hi", "spoken" (no conversion), ... See textai.OUTPUT_LANGUAGES.
    "output_language": "hinglish",
    # Up to 30 cloud API keys, used in order; see llm.py. Empty = everything runs on the local model.
    "api_keys": [],
    "ai_source": "auto",
    # speech-to-text through a Groq key: "api" (whenever the API | Local switch is on API and online), "cpu" (only on
    # the CPU / Silent mode), "always", "off" (never: the voice stays on this PC)
    "cloud_stt": "api",
    "follow_power_mode": True,  # ASUS Performance / Turbo -> GPU, Silent -> CPU        # text AI: "auto" (API when online, local when offline), "api" or "local"
    # Recording mode (classes, calls, videos): what to capture and how the on-screen indicator looks.
    "recording_sources": ["speaker"],     # "speaker" (the laptop's sound) and/or "mic"
    "recording_indicator": "timer",       # "full" (dot + timer), "timer" (timer only) or "hidden"
    "recording_keep_audio": False,        # also keep the audio as a WAV file next to the notes
    "language": "auto",  # legacy single-language setting, migrated into "languages"
    "languages": [],  # languages the user speaks; empty = let Whisper choose from all of them
    "keep_recordings": True,
    "model_dir": str(MODELS_DIR / "whisper-large-v3-turbo"),
    "cpu_model_dir": str(MODELS_DIR / "whisper-small"),   # used instead on the CPU: ~4x faster
    # Fine-tuned Whisper models used for these languages instead of the general model.
    # Hindi has none on purpose: on real dictations the Hindi model (hi-vaani-large-v3) wrote unrelated words
    # where the general model got the sentence right, and the general model keeps English words in English.
    "specialist_models": {"bn": str(MODELS_DIR / "bn-sayedshaun-medium")},
    "language_id_dir": str(MODELS_DIR / "lid-voxlingua107"),
    # Local LLM for grammar/repetition/self-correction cleanup. The 0.6B model is reliable on
    # Latin-script text (English, Roman Hinglish) and fits on the GPU beside the speech models.
    "ai_model_dir": str(MODELS_DIR / "llm-qwen3-0.6b"),
    "ai_scripts": ["latin"],
    # Which processor the speech models use, by power source: the GPU is fast (~1 s), the CPU is slow
    # (~15 s) but lets the NVIDIA GPU stay off on battery. "cuda" or "cpu".
    "device_ac": "cuda",
    "device_battery": "cpu",
    "microphone": None,  # device name; None = the real default mic (virtual noise-removal mics skipped)
    "capture_on_press": True,  # open the mic as TAB goes down so the first syllable isn't lost
    "mic_standby": True,       # keep one mic stream created (not capturing) so recording starts at once
    "trailing_space": True,
    "show_idle_pill": False,   # nothing on screen unless dictating (the user wants OnlyFlow in the background)
    "launch_at_startup": False,
    # The speech models live in a separate process that is stopped after this many minutes without
    # dictating, which lets the NVIDIA GPU power off (0 = never stop it). The time follows the power source.
    "idle_minutes_ac": 30,
    # 15, not 2: in Local mode a 2-minute timer made most first dictations on battery wait for the model again
    "idle_minutes_battery": 15,
    # Load the models when OnlyFlow starts (and after the laptop wakes up), so the first dictation is as fast as
    # every later one. They are unloaded again after the idle time above.
    "preload_on_start": True,
    # "ai" is the local rewrite model: off by default, because the text must stay exactly what was said (only
    # grammar is fixed, by rules). "hinglish" follows output_language and is set by the controller.
    "cleanup": {"fillers": True, "backtrack": True, "spoken_commands": True, "stutters": True, "ai": False,
                "structure": True, "emphasis": True, "grammar": True, "hinglish": True, "compose": True},
    "styles": {"personal": "casual", "work": "casual", "email": "formal", "other": "formal"},
    "dictionary": [],
    # {"heard", "written"}; the ones OnlyFlow learned from the user's own corrections also have "counts" and "last"
    # (see learn.py): the replacement chosen most often is the one written.
    "replacements": [],
    # Hinglish spellings fixed by rule when the output is Hinglish ({"heard", "written"}; see hinglishfix.py). Starts
    # with the built-in list; editable in Dictionary -> Hinglish spellings. Also hints the voice-to-text model.
    "hinglish_words": hinglishfix.default_words(),
    "learn_corrections": True,     # watch the text box after a dictation and learn the words the user fixes by hand
    # Spoken commands, each with its own switch ("compose" above is the master switch). Off = said as normal speech.
    "commands": {"summary": True, "bullets": True, "prompt": True, "email": True, "cta": True},
    # Commands added by the user: {"phrase": "...", "describe": "...", "kind": "summary|bullets|prompt|email|cta",
    # "enabled": True}. "kind" is worked out from the description in the user's own words (compose.kind_from).
    "custom_commands": [],
    "snippets": [],
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


LOCKED_WAIT = 60.0
LOCKED = "locked"      # _read(): the file exists but could not be opened


class Settings:
    def __init__(self, path: Path = SETTINGS_PATH) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.data = copy.deepcopy(DEFAULTS)
        self.locked = False    # True: the saved settings could not be read; never write the defaults over them
        stored = self._read(path)
        if stored == LOCKED:
            stored = self._read(self.backup_path) if self.backup_path.exists() else None
            if stored in (None, LOCKED):
                self.locked, stored = True, None
                log.error("Settings could not be read; running with defaults WITHOUT saving over your settings")
        if stored is None and not self.locked and self.backup_path.exists():
            # the file is missing or damaged (e.g. the PC lost power while it was being saved): use the copy
            stored = self._read(self.backup_path)
            if stored == LOCKED:
                stored = None
            if stored is not None:
                log.warning("Settings restored from %s", self.backup_path)
        # Factory settings (or nothing readable) while a backup of the user's own settings exists: the user's choices
        # are put back, never replaced by the factory ones.
        self.restored_from = None
        if stored is None or not vault.has_user_data(stored, DEFAULTS):
            kept = vault.best_backup(self.backup_dirs, DEFAULTS)
            if kept is not None:
                stored, self.restored_from = kept[0], kept[1]
                self.locked = False
                log.warning("Settings were empty or unreadable: restored your settings from %s", kept[1])
        if stored is not None:
            self.data = _merge(DEFAULTS, stored)
            if self.restored_from is not None:
                self.save()
        elif path.exists() and not self.locked:
            log.error("Could not read %s or its backup; using defaults", path)
            try:  # keep the unreadable file: the next save would overwrite it
                path.replace(path.with_name(path.name + ".broken"))
            except OSError:
                pass
        # the version of what was actually loaded (reading the file a second time could fail on a locked file and
        # look like version 1, which would undo the user's choices)
        version = int(stored.get("settings_version", 1)) if isinstance(stored, dict) else 99
        if version < 2:
            # Version 2: exact words (no AI rewrite), voice commands on, models preloaded for a fast first use.
            self.data["cleanup"]["ai"] = False
            self.data["cleanup"]["compose"] = True
            self.data["preload_on_start"] = True
            self.data["settings_version"] = 2
        if version < 3:
            self.data["specialist_models"].pop("hi", None)     # version 3: Hindi goes to the general model
            self.data["settings_version"] = 3
        if version < 4:
            # Version 4 (asked for by the user): API mode sends the voice to Groq too, so no model needs the GPU,
            # and on battery the local model stays loaded 15 minutes instead of 2.
            if self.data.get("cloud_stt") == "cpu":
                self.data["cloud_stt"] = "api"
            if self.data.get("idle_minutes_battery") == 2:
                self.data["idle_minutes_battery"] = 15
            self.data["settings_version"] = 4
        if isinstance(self.data["microphone"], int):  # old builds saved a device index, which Windows reshuffles
            self.data["microphone"] = None
        if not self.data["languages"] and self.data["language"] not in ("auto", "", None):
            self.data["languages"] = [self.data["language"]]

    @property
    def backup_dirs(self) -> list[Path]:
        """Where the dated backups go. The copy on the app's own drive is only for the real settings file."""
        if self.path == SETTINGS_PATH:
            return vault.backup_dirs(self.path.parent, PROJECT_DIR)
        return [self.path.parent / "backups"]

    @property
    def backup_path(self) -> Path:
        return self.path.with_name(self.path.stem + ".backup.json")

    @staticmethod
    def _read(path: Path) -> dict | None:
        """The saved settings, or None. Retries: right after Windows starts, antivirus or OneDrive can hold the
        file for a moment, and treating that as "no settings" used to reset everything to the defaults."""
        if not path.exists():
            return None
        # Right after Windows logs in the folder can stay locked for many seconds (it once lasted longer than the
        # old 3 s, and OnlyFlow then started with no API keys and the factory shortcuts). Wait up to a minute.
        deadline = time.monotonic() + LOCKED_WAIT
        while True:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else None
            except ValueError:
                log.exception("%s is damaged", path)
                return None
            except OSError:
                if time.monotonic() > deadline:
                    break
                time.sleep(0.3)
        log.error("%s could not be opened", path)
        return LOCKED

    @staticmethod
    def _stored_version(path: Path) -> int:
        try:
            return int(json.loads(path.read_text(encoding="utf-8")).get("settings_version", 1))
        except (OSError, ValueError, TypeError, AttributeError):
            return 1

    def __getitem__(self, key):
        return self.data[key]

    def get(self, key, default=None):
        return self.data.get(key, default)

    def __setitem__(self, key, value) -> None:
        self.data[key] = value
        self.save()

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self.data)

    def save(self) -> None:
        """Write the settings safely: to a temporary file first (flushed to disk), then swap it in, and keep a
        backup copy. A failure is retried and logged, never silently lost."""
        if self.locked:
            log.warning("Not saving: the settings file could not be read at start, so it is left as it is")
            return
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(self.data, indent=2, ensure_ascii=False)
            if not vault.has_user_data(self.data, DEFAULTS) and vault.best_backup(self.backup_dirs, DEFAULTS):
                log.warning("Not saving: these are factory settings and a backup of your own settings exists")
                return
            for target in (self.path, self.backup_path):
                tmp = target.with_suffix(".tmp")
                for attempt in range(10):
                    try:
                        with open(tmp, "w", encoding="utf-8") as f:
                            f.write(text)
                            f.flush()
                            os.fsync(f.fileno())
                        os.replace(tmp, target)
                        break
                    except OSError:
                        if attempt == 9:
                            log.exception("Could not save %s", target)
                        time.sleep(0.2)
            vault.snapshot(text, self.backup_dirs)

    def heal(self) -> bool:
        """Called every minute while OnlyFlow runs: if settings.json on disk was lost or replaced by factory settings
        while the running settings are the user's, write them back. True when something was repaired."""
        if self.locked or not vault.has_user_data(self.data, DEFAULTS):
            return False
        on_disk = self._read(self.path) if self.path.exists() else None
        if isinstance(on_disk, dict) and vault.has_user_data(on_disk, DEFAULTS):
            return False
        if on_disk == LOCKED:
            return False                       # only locked for now: the next check tries again
        log.warning("settings.json was lost or reset behind OnlyFlow's back: writing your settings back")
        self.save()
        return True
