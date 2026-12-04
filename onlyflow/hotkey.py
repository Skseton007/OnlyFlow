"""Configurable dictation shortcuts: push-to-talk, and hands-free by double tap or its own shortcut.

Push-to-talk is either
  - a single typing key (Tab, Caps Lock, F8, ...): it is held back while pending, so a quick tap still
    types normally and fast typing after it is replayed in order; or
  - one to three modifiers (Alt, Right Ctrl, Ctrl + Win, ...): never suppressed, so shortcuts like
    Alt+Tab keep working; pressing any other key while pending means "this is a shortcut", not dictation.
Hands-free toggles recording on and off: double-tap the push-to-talk key, and/or a dedicated shortcut.
Esc cancels a recording.
"""

import ctypes
import logging
import queue
import threading
import time
from ctypes import wintypes
from typing import Callable

from . import priority
from . import winapi as w

log = logging.getLogger(__name__)

DOUBLE_TAP_MS = 350
STALE_MS = 1500        # a press after this much quiet starts from a clean state (see ShortcutMachine.fresh_press)
REHOOK_IDLE_S = 30     # the keyboard hook is renewed after this much quiet (Windows can drop it silently)
WM_APP_REHOOK = 0x8000 + 1

# One-shot shortcuts that run an OnlyFlow action instead of dictating. Each is a key combination; with
# Tab as push-to-talk, "Tab + Q" means: hold Tab, press Q. An empty list turns that shortcut off.
ACTION_DEFAULTS = {"copy_last": ["tab", "q"], "open_app": ["tab", "caps lock", "q"], "record_toggle": ["tab", "r"]}
ACTION_TITLES = {"copy_last": "Paste last dictation", "open_app": "Open OnlyFlow",
                 "record_toggle": "Start / stop recording"}

# -- key names --------------------------------------------------------------------------------

KEY_VKS: dict[str, set[int]] = {
    "ctrl": {0x11, 0xA2, 0xA3}, "right ctrl": {0xA3}, "alt": {0x12, 0xA4, 0xA5}, "right alt": {0xA5},
    "shift": {0x10, 0xA0, 0xA1}, "win": {0x5B, 0x5C},
    "tab": {0x09}, "caps lock": {0x14}, "space": {0x20}, "enter": {0x0D}, "backspace": {0x08}, "esc": {0x1B},
    "insert": {0x2D}, "delete": {0x2E}, "home": {0x24}, "end": {0x23}, "page up": {0x21}, "page down": {0x22},
    "pause": {0x13}, "scroll lock": {0x91}, "menu": {0x5D}, "`": {0xC0},
    **{f"f{i}": {0x6F + i} for i in range(1, 25)},
    **{chr(c).lower(): {c} for c in range(0x41, 0x5B)},
    **{chr(c): {c} for c in range(0x30, 0x3A)},
}
MODIFIERS = {"ctrl", "right ctrl", "alt", "right alt", "shift", "win"}
MODIFIER_VKS = {0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}
_VK_NAME = {0xA2: "ctrl", 0xA3: "right ctrl", 0xA4: "alt", 0xA5: "right alt", 0xA0: "shift", 0xA1: "shift",
            0x5B: "win", 0x5C: "win", 0x10: "shift", 0x11: "ctrl", 0x12: "alt"}
_ORDER = ["ctrl", "right ctrl", "alt", "right alt", "shift", "win"]
# Keys that can't be push-to-talk on their own: they're needed for normal typing.
NOT_PTT = {"space", "enter", "backspace", "esc", "delete", *(chr(c) for c in range(0x30, 0x3A)),
           *(chr(c).lower() for c in range(0x41, 0x5B))}
VK_NEUTRAL = 0xE8  # unassigned VK: tapped while Alt/Win is held so releasing them opens no menu


def name_for_vk(vk: int) -> str | None:
    if vk in _VK_NAME:
        return _VK_NAME[vk]
    for name, vks in KEY_VKS.items():
        if vk in vks and name not in MODIFIERS:
            return name
    return None


def sort_keys(names) -> list[str]:
    names = list(dict.fromkeys(names))
    return sorted(names, key=lambda n: (_ORDER.index(n) if n in _ORDER else len(_ORDER), n))


def label(names) -> str:
    pretty = {"ctrl": "Ctrl", "right ctrl": "Right Ctrl", "alt": "Alt", "right alt": "Right Alt", "shift": "Shift",
              "win": "Win", "caps lock": "Caps Lock", "page up": "Page Up", "page down": "Page Down",
              "scroll lock": "Scroll Lock"}
    def one(n: str) -> str:
        if n in pretty:
            return pretty[n]
        return n.upper() if len(n) == 1 or (n[0] == "f" and n[1:].isdigit()) else n.title()
    return " + ".join(one(n) for n in sort_keys(names))


def is_typing_key(names) -> bool:
    """A single non-modifier key (Tab, F8, ...): held back while pending so taps still type."""
    names = sort_keys(names)
    return len(names) == 1 and names[0] not in MODIFIERS


def check_push_to_talk(names) -> str | None:
    """Return a problem description, or None if the keys work as push-to-talk."""
    names = sort_keys(names)
    if not names:
        return "Press a key."
    if len(names) == 1 and names[0] in NOT_PTT:
        return f"{label(names)} is used for typing. Choose a modifier (Alt, Ctrl, Win) or a key like Tab or F8."
    if len(names) > 1 and any(n not in MODIFIERS for n in names):
        return "Combinations can only use Ctrl, Alt, Shift and Win. Or pick a single key like Tab or F8."
    if len(names) > 3:
        return "Use at most three keys."
    return None


def hands_free_list(value) -> list[list[str]]:
    """The hands-free shortcuts as a list of key lists (older settings stored a single flat list)."""
    if not value:
        return []
    return [list(value)] if isinstance(value[0], str) else [list(v) for v in value if v]


def check_hands_free(names, ptt) -> str | None:
    names = sort_keys(names)
    if not names:
        return "Press a key."
    if sort_keys(ptt) == names:
        return "That's already the push-to-talk shortcut. Use double tap instead."
    if len(names) == 1 and names[0] in NOT_PTT | MODIFIERS:
        return "Pick a combination like Ctrl + Win + Space, or a key like F9."
    if sum(n not in MODIFIERS for n in names) > 1:
        return "Use modifiers plus at most one other key."
    return None


def check_action(names, taken: dict[str, list[str]], ptt) -> str | None:
    """Problem with a shortcut that runs an action (`taken`: the other shortcuts by name), or None."""
    names = sort_keys(names)
    if len(names) < 2:
        return "Use at least two keys, for example Tab + Q."
    if len(names) > 4:
        return "Use at most four keys."
    if not (set(names) & MODIFIERS or set(ptt) <= set(names)):
        return "Include the push-to-talk key or a modifier (Ctrl, Alt, Win), or normal typing would trigger it."
    for other, keys in taken.items():
        if keys and sort_keys(keys) == names:
            return f"That's already used for: {other}."
    return None


def _covers(down: set[int], names) -> bool:
    """True when exactly these keys are held: every named key is down and nothing else is."""
    if not names or not down:
        return False
    if not all(down & KEY_VKS[n] for n in names):
        return False
    allowed = set().union(*(KEY_VKS[n] for n in names))
    return down <= allowed


# -- pure state machine -----------------------------------------------------------------------

ARM_HOLD = "arm_hold"         # (ARM_HOLD, token): start the hold timer
ARM_TAP = "arm_tap"           # (ARM_TAP, token): wait to see whether a typing-key tap becomes a double tap
INJECT = "inject"             # (INJECT, vk): type the held-back push-to-talk key
REPLAY_KEY = "replay_key"     # (REPLAY_KEY, vk, scan, extended): replay a key that arrived while pending
NEUTRALIZE = "neutralize"     # tap VK_NEUTRAL so a held Alt/Win doesn't open a menu when released
START = "start"
STOP = "stop"
CANCEL = "cancel"
ACTION = "action"             # (ACTION, name): a one-shot shortcut was pressed
PREPARE = "prepare"           # a press began: start listening early so the first syllable isn't lost
DISCARD = "discard"           # it was only a tap / a shortcut: throw the early audio away


class ShortcutMachine:
    IDLE, PENDING, HOLDING, TAP_WAIT, HANDS_FREE, FLUSHED, PASSTHROUGH, RELEASE = (
        "idle", "pending", "holding", "tap_wait", "hands_free", "flushed", "passthrough", "release")

    def __init__(self, push_to_talk=("tab",), double_tap=False, hands_free=(), actions=None,
                 push_to_talk_more=()) -> None:
        self.state = self.IDLE
        self.token = 0
        self.down: set[int] = set()
        self.last_tap_up = -10_000
        self.last_event = None
        self._after_release = self.IDLE
        self.configure(push_to_talk, double_tap, hands_free, actions, push_to_talk_more)

    def configure(self, push_to_talk, double_tap, hands_free, actions=None, push_to_talk_more=()) -> None:
        self.actions = {name: sort_keys(keys) for name, keys in (actions or {}).items() if keys}
        self._held_back: list[tuple] = []  # keys swallowed while a longer action shortcut might still follow
        # Several push-to-talk shortcuts can do the same job; the one being pressed becomes the active one
        # (only switched while idle, so a press is always handled by the shortcut that started it).
        self.ptts: list[list[str]] = []
        for keys in [push_to_talk or ["tab"], *hands_free_list(push_to_talk_more)]:
            keys = sort_keys(keys)
            if keys and all(n in KEY_VKS for n in keys) and keys not in self.ptts:
                self.ptts.append(keys)
        self.ptts = self.ptts or [["tab"]]
        self.all_ptt_vks = set().union(*(KEY_VKS[n] for keys in self.ptts for n in keys))
        self.double_tap = bool(double_tap)
        self.hands_free = [sort_keys(keys) for keys in hands_free_list(hands_free)]
        self.ptt = None
        self._use(self.ptts[0])
        self.state = self.IDLE
        self._swallow: set[int] = set()

    def _use(self, keys) -> None:
        """Make `keys` the active push-to-talk shortcut."""
        if self.ptt == keys:
            return
        self.ptt = keys
        self.typing_ptt = len(keys) == 1 and keys[0] not in MODIFIERS
        self.ptt_vks = set().union(*(KEY_VKS[n] for n in keys))
        self.ptt_vk = min(KEY_VKS[keys[0]]) if self.typing_ptt else None
        self.neutralize = any(n in ("alt", "right alt", "win") for n in keys)
        self.last_tap_up = -10_000     # a double tap must be two taps of the same shortcut

    def _pick(self, vk: int) -> None:
        """While idle: switch to the push-to-talk shortcut the keys held so far belong to."""
        if len(self.ptts) < 2:
            return
        for keys in self.ptts:        # a typing key (Tab, F8) pressed on its own
            if len(keys) == 1 and keys[0] not in MODIFIERS and vk in KEY_VKS[keys[0]]:
                self._use(keys)
                return
        candidates = [k for k in self.ptts if not (len(k) == 1 and k[0] not in MODIFIERS)
                      and self.down <= set().union(*(KEY_VKS[n] for n in k))]
        exact = [k for k in candidates if _covers(self.down, k)]
        if exact or candidates:
            self._use((exact or candidates)[0])

    def fresh_press(self, vk: int, now: int, held_modifiers=frozenset()) -> bool:
        """Self-healing: a key pressed after a quiet moment starts from a clean state.

        Windows does not always deliver a key-up (focus moves to a secure screen, a paste, the lock screen,
        another hook). A key the machine still thinks is held would block push-to-talk for good, while one-shot
        shortcuts kept working. So when nothing happened for STALE_MS and no dictation is running, the held keys
        are re-read (modifiers from Windows, typing keys are assumed released) and the machine starts over.
        Returns True when it was reset.
        """
        last, self.last_event = self.last_event, now
        if last is None or self.state in (self.HOLDING, self.HANDS_FREE):
            return False
        if (now - last) & 0xFFFFFFFF < STALE_MS:          # the tick counter wraps after 49 days
            return False
        stale = self.down - set(held_modifiers)
        if self.state == self.IDLE and not stale:
            return False
        self.down = set(held_modifiers) - {vk}
        self.state = self.IDLE
        self._swallow = set()
        self._held_back = []
        self.token += 1
        return True

    def released_unseen(self, held_modifiers, now: int):
        """Self-healing while recording: the push-to-talk keys are all modifiers (Alt, Ctrl+Win...) and Windows
        says none of them is held any more, but their key-up never arrived. Stop as if it had."""
        if self.state != self.HOLDING or self.typing_ptt or not self.ptt:
            return []
        if self.ptt_vks & set(held_modifiers):
            return []
        actions = []
        for vk in list(self.down & self.ptt_vks):
            actions += self.key_up(vk, now)[1]
        if self.state == self.HOLDING:          # nothing of it was recorded as down: stop anyway
            self.state = self.IDLE
            actions.append((STOP,))
        self.down -= self.ptt_vks
        return actions

    # Events return (suppress, actions).
    def key_down(self, vk: int, now: int, scan: int = 0, extended: bool = False):
        self.last_event = now
        if vk in self.down:  # auto-repeat
            return ((self.typing_ptt and vk in self.ptt_vks and self.state in
                     (self.PENDING, self.HOLDING, self.FLUSHED, self.RELEASE))
                    or (self.state == self.RELEASE and vk in self._swallow)), []
        self.down.add(vk)
        if self.state == self.IDLE:
            self._pick(vk)

        if vk == 0x1B and self.state in (self.HOLDING, self.HANDS_FREE):
            self.state = self.FLUSHED if self.state == self.HOLDING else self.IDLE
            return True, [(CANCEL,)]

        if any(_covers(self.down, keys) for keys in self.hands_free):
            typing_key = vk not in MODIFIER_VKS
            if self.state == self.HANDS_FREE:
                self._release_then(self.IDLE)
                return typing_key, [(STOP,)]
            if self.state in (self.IDLE, self.PASSTHROUGH):
                self._release_then(self.HANDS_FREE)
                return typing_key, [(PREPARE,), (START,)]

        fired = self._action_down(vk)
        if fired is not None:
            return fired

        if self.state == self.HANDS_FREE:   # any push-to-talk shortcut stops it
            for keys in self.ptts:
                typing = len(keys) == 1 and keys[0] not in MODIFIERS
                if (typing and vk in KEY_VKS[keys[0]] and not self._other_modifiers(vk)) or \
                        (not typing and _covers(self.down, keys)):
                    self._release_then(self.IDLE)
                    return typing, [(STOP,)]
            return False, []

        if self.typing_ptt:
            return self._typing_down(vk, now, scan, extended)
        return self._modifier_down(vk, now)

    def key_up(self, vk: int, now: int):
        self.last_event = now
        self.down.discard(vk)
        if self.state == self.RELEASE:
            suppress = vk in self._swallow
            self._swallow.discard(vk)
            if not (self.down & (self.all_ptt_vks | self._hands_free_vks() | self._action_vks())):
                self.state = self._after_release
            return suppress, []
        if self.typing_ptt:
            if vk not in self.ptt_vks:
                return False, []
            state, self.state = self.state, self.IDLE
            held, self._held_back = self._held_back, []
            if state == self.PENDING:
                if held:  # a longer shortcut was started but not finished: type everything as pressed
                    return True, [(INJECT, vk), *[(REPLAY_KEY, *key) for key in held], (DISCARD,)]
                if self.double_tap:
                    self.state = self.TAP_WAIT
                    self.token += 1
                    return True, [(ARM_TAP, self.token), (DISCARD,)]
                return True, [(INJECT, vk), (DISCARD,)]
            if state == self.HOLDING:
                return True, [(STOP,)]
            if state == self.FLUSHED:
                return True, []
            return False, []
        if vk not in self.ptt_vks:
            if self.state == self.PASSTHROUGH and not self.down:
                self.state = self.IDLE
            return False, []
        if self.state == self.PENDING:
            self.state = self.IDLE
            self.last_tap_up = now
            return False, [(DISCARD,)]
        if self.state == self.HOLDING:
            self.state = self.IDLE if not self.down else self.PASSTHROUGH
            return False, [(STOP,)]
        if self.state == self.FLUSHED:
            self.state = self.IDLE if not self.down else self.PASSTHROUGH
        if self.state == self.PASSTHROUGH and not self.down:
            self.state = self.IDLE
        return False, []

    def timer(self, kind: str, token: int):
        if token != self.token:
            return []
        if kind == ARM_HOLD and self.state == self.PENDING:
            self.state = self.HOLDING
            return [(START,)]
        if kind == ARM_TAP and self.state == self.TAP_WAIT:
            self.state = self.IDLE
            return [(INJECT, self.ptt_vk)]
        return []

    def cancel_recording(self):
        """Pause or settings change while recording."""
        if self.state in (self.HOLDING, self.HANDS_FREE):
            self.state = self.FLUSHED if self.state == self.HOLDING else self.IDLE
            return [(CANCEL,)]
        return []

    # -- helpers ------------------------------------------------------------------------

    def _typing_down(self, vk, now, scan, extended):
        if vk in self.ptt_vks:
            if self.state == self.TAP_WAIT:  # second tap within the window: hands-free
                self.token += 1
                self._release_then(self.HANDS_FREE)
                return True, [(PREPARE,), (START,)]
            if self.state == self.IDLE:
                if self._other_modifiers(vk):
                    self.state = self.PASSTHROUGH
                    return False, []
                self.state = self.PENDING
                self.token += 1
                return True, [(ARM_HOLD, self.token), (PREPARE,)]
            if self.state == self.PASSTHROUGH:
                return False, []
            return True, []
        if self.state in (self.PENDING, self.HOLDING) and self._chord_prefix():
            self._held_back.append((vk, scan, extended))  # maybe the start of Tab + Caps Lock + Q
            return True, []
        if self.state == self.PENDING:  # fast typing: it was a tap; keep the keys in order
            self.state = self.FLUSHED
            return True, [(INJECT, self.ptt_vk), (REPLAY_KEY, vk, scan, extended), (DISCARD,)]
        if self.state == self.TAP_WAIT:
            self.state = self.IDLE
            self.token += 1
            return True, [(INJECT, self.ptt_vk), (REPLAY_KEY, vk, scan, extended)]
        return False, []

    def _modifier_down(self, vk, now):
        if self.state == self.IDLE and _covers(self.down, self.ptt):
            # Alt/Win alone would open the menu bar / Start menu on release; a neutral keystroke
            # while they're held turns the press into a "combination" Windows ignores.
            calm = [(NEUTRALIZE,)] if self.neutralize else []
            if self.double_tap and now - self.last_tap_up <= DOUBLE_TAP_MS:
                self._release_then(self.HANDS_FREE)
                return False, calm + [(PREPARE,), (START,)]
            self.state = self.PENDING
            self.token += 1
            return False, calm + [(ARM_HOLD, self.token), (PREPARE,)]
        if self.state == self.PENDING and not _covers(self.down, self.ptt):
            self.state = self.PASSTHROUGH  # e.g. Alt+Tab: a shortcut, not dictation
            self.token += 1
            return False, [(DISCARD,)]
        if self.state == self.IDLE and self.down - self.ptt_vks:
            self.state = self.PASSTHROUGH
        return False, []

    def _action_vks(self) -> set[int]:
        return set().union(*(KEY_VKS[n] for keys in self.actions.values() for n in keys)) if self.actions else set()

    def _action_down(self, vk):
        """A one-shot shortcut just completed: cancel any dictation it started and run it."""
        for name, keys in self.actions.items():
            if vk in set().union(*(KEY_VKS[n] for n in keys)) and _covers(self.down, keys):
                before = [(CANCEL,)] if self.state in (self.HOLDING, self.HANDS_FREE) else                          [(DISCARD,)] if self.state in (self.PENDING, self.TAP_WAIT) else []
                self._held_back = []
                self._release_then(self.IDLE)
                return vk not in MODIFIER_VKS, before + [(ACTION, name)]
        return None

    def _chord_prefix(self) -> bool:
        """The keys held so far are the beginning of a one-shot shortcut that includes the push-to-talk key."""
        for keys in self.actions.values():
            allowed = set().union(*(KEY_VKS[n] for n in keys))
            if allowed & self.ptt_vks and self.down <= allowed:
                return True
        return False

    def _other_modifiers(self, vk) -> bool:
        return bool((self.down - {vk}) & MODIFIER_VKS)

    def _hands_free_vks(self) -> set[int]:
        return set().union(*(KEY_VKS[n] for keys in self.hands_free for n in keys)) if self.hands_free else set()

    def _release_then(self, state: str) -> None:
        """Ignore the keys of the shortcut just used until they're released, then go to `state`.

        Non-modifier keys of that shortcut were suppressed on the way down, so their key-ups are too.
        """
        self.state = self.RELEASE
        self._after_release = state
        self._swallow = {vk for vk in self.down if vk not in MODIFIER_VKS}


# -- Win32 driver -----------------------------------------------------------------------------

class ShortcutListener:
    """Installs a WH_KEYBOARD_LL hook on its own thread and drives ShortcutMachine."""

    def __init__(self, hold_ms: int, shortcuts: dict, on_start: Callable[[], None], on_stop: Callable[[], None],
                 on_cancel: Callable[[], None], on_prepare: Callable[[], None] = lambda: None,
                 on_discard: Callable[[], None] = lambda: None,
                 on_action: Callable[[str], None] = lambda name: None) -> None:
        self.hold_ms = hold_ms
        self._on_action = on_action
        self.enabled = True
        self._callbacks = {START: on_start, STOP: on_stop, CANCEL: on_cancel,
                           PREPARE: on_prepare, DISCARD: on_discard}
        self._machine = ShortcutMachine(**_machine_args(shortcuts))
        self._lock = threading.Lock()
        self._capture: Callable[[list[str] | None], None] | None = None
        self._captured: set[int] = set()
        self._capture_down: set[int] = set()
        self._inject_q: queue.Queue = queue.Queue()
        self._callback_q: queue.Queue = queue.Queue()   # START/STOP... run here, never inside the hook
        self._last_hook_event = time.monotonic()
        self._last_rehook = time.monotonic()
        self._hook = None
        self._thread_id = None
        self._proc = w.HOOKPROC(self._hook_proc)  # keep a reference so it is not collected
        self._thread = threading.Thread(target=self._run, name="onlyflow-hook", daemon=True)
        self._injector = threading.Thread(target=self._inject_loop, name="onlyflow-inject", daemon=True)
        self._caller = threading.Thread(target=self._callback_loop, name="onlyflow-shortcut-actions", daemon=True)
        self._watchdog = threading.Thread(target=self._watch_loop, name="onlyflow-hook-watchdog", daemon=True)

    def start(self) -> None:
        self._injector.start()
        self._caller.start()
        self._thread.start()
        self._watchdog.start()

    def stop(self) -> None:
        if self._thread_id:
            w.user32.PostThreadMessageW(self._thread_id, w.WM_QUIT, 0, 0)
        self._inject_q.put(None)
        self._callback_q.put(None)

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self.enabled = enabled
            if not enabled:
                self._dispatch(self._machine.cancel_recording())

    def configure(self, shortcuts: dict) -> None:
        with self._lock:
            self._dispatch(self._machine.cancel_recording())
            self._machine.configure(**_machine_args(shortcuts))

    def capture(self, callback: Callable[[list[str] | None], None]) -> None:
        """Swallow the next key combination and report its names (None if Esc was pressed alone)."""
        with self._lock:
            self._capture, self._captured, self._capture_down = callback, set(), set()

    def cancel_capture(self) -> None:
        with self._lock:
            self._capture = None

    # -- hook thread ------------------------------------------------------------------

    def _run(self) -> None:
        self._thread_id = w.kernel32.GetCurrentThreadId()
        priority.urgent_thread()
        tries = 0
        while True:   # right after Windows logs in the hook can fail for a moment: keep trying, never give up
            self._hook = w.user32.SetWindowsHookExW(w.WH_KEYBOARD_LL, self._proc, w.kernel32.GetModuleHandleW(None), 0)
            if self._hook:
                break
            tries += 1
            if tries in (1, 10) or tries % 60 == 0:
                log.error("SetWindowsHookExW failed (try %d): %s; trying again", tries, ctypes.get_last_error())
            time.sleep(2)
        log.info("Keyboard hook installed")
        msg = wintypes.MSG()
        while w.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_APP_REHOOK:
                self._rehook()
        w.user32.UnhookWindowsHookEx(self._hook)

    def _rehook(self) -> None:
        """Windows silently removes a low-level hook that once answered too slowly (or after sleep / lock
        screen on some PCs) and never says so. Renewing it while the keyboard is quiet costs nothing and
        brings a dropped shortcut back within a minute, without a restart."""
        new = w.user32.SetWindowsHookExW(w.WH_KEYBOARD_LL, self._proc, w.kernel32.GetModuleHandleW(None), 0)
        if not new:
            log.warning("Renewing the keyboard hook failed: %s", ctypes.get_last_error())
            return
        old, self._hook = self._hook, new
        w.user32.UnhookWindowsHookEx(old)
        self._last_rehook = time.monotonic()

    def _watch_loop(self) -> None:
        """Keeps the shortcuts alive: renews the hook when quiet, revives the hook thread if it ever ended,
        and stops a recording whose Alt/Ctrl/Win release Windows never delivered."""
        lost = 0
        while True:
            time.sleep(2)
            try:
                if not self._thread.is_alive():
                    log.error("The keyboard hook thread ended; starting it again")
                    self._thread = threading.Thread(target=self._run, name="onlyflow-hook", daemon=True)
                    self._thread.start()
                    continue
                m = self._machine
                if m.state == ShortcutMachine.HOLDING and not m.typing_ptt:
                    held = {k for k in MODIFIER_VKS if w.user32.GetAsyncKeyState(k) & 0x8000}
                    lost = lost + 1 if not (m.ptt_vks & held) else 0
                    if lost >= 2:                       # 2 checks in a row (about 4 s): really released
                        lost = 0
                        with self._lock:
                            actions = m.released_unseen(held, w.kernel32.GetTickCount())
                            self._dispatch(actions)
                        if actions:
                            log.info("The shortcut was released but Windows never said so; stopped the recording")
                else:
                    lost = 0
                quiet = time.monotonic() - max(self._last_hook_event, self._last_rehook)
                if self._thread_id and quiet >= REHOOK_IDLE_S and m.state == ShortcutMachine.IDLE:
                    self._last_rehook = time.monotonic()
                    w.user32.PostThreadMessageW(self._thread_id, WM_APP_REHOOK, 0, 0)
            except Exception:
                log.exception("shortcut watchdog error")

    def _hook_proc(self, n_code, w_param, l_param):
        self._last_hook_event = time.monotonic()
        try:
            if n_code == 0 and self._handle(w_param, l_param):
                return 1
        except Exception:  # never let an exception escape into the hook chain
            log.exception("keyboard hook error")
        return w.user32.CallNextHookEx(self._hook, n_code, w_param, l_param)

    def _handle(self, w_param, l_param) -> bool:
        kb = ctypes.cast(l_param, ctypes.POINTER(w.KBDLLHOOKSTRUCT)).contents
        if kb.flags & w.LLKHF_INJECTED:
            return False
        vk, now = kb.vkCode, kb.time
        down = w_param in (w.WM_KEYDOWN, w.WM_SYSKEYDOWN)
        with self._lock:
            m = self._machine
            if down:  # drop modifiers whose key-up we never saw (e.g. released during a UAC prompt);
                # suppressed keys are invisible to GetAsyncKeyState, so only modifiers are checked
                held = {k for k in MODIFIER_VKS if w.user32.GetAsyncKeyState(k) & 0x8000}
                m.down = {k for k in m.down if k not in MODIFIER_VKS or k in held}
                if m.fresh_press(vk, now, held):
                    log.info("Shortcut keys were stuck (a key release was lost); started fresh")
            if self._capture is not None or not self.enabled:
                (m.down.add if down else m.down.discard)(vk)
                return self._capture_key(vk, down) if self._capture is not None else False
            if down:
                suppress, actions = m.key_down(vk, now, kb.scanCode, bool(kb.flags & w.LLKHF_EXTENDED))
            else:
                suppress, actions = m.key_up(vk, now)
            self._dispatch(actions)
            return suppress

    def _capture_key(self, vk: int, down: bool) -> bool:
        if down:
            self._capture_down.add(vk)
            self._captured.add(vk)
        else:
            self._capture_down.discard(vk)
            if not self._capture_down:
                names = sort_keys(n for n in (name_for_vk(v) for v in self._captured) if n)
                callback, self._capture = self._capture, None
                threading.Thread(target=callback, args=(None if names == ["esc"] else names,), daemon=True).start()
        return True  # swallow everything while capturing, including Win (no Start menu)

    def _dispatch(self, actions) -> None:
        for action in actions:
            kind = action[0]
            if kind in (ARM_HOLD, ARM_TAP):
                delay = self.hold_ms if kind == ARM_HOLD else DOUBLE_TAP_MS
                t = threading.Timer(delay / 1000.0, self._on_timer, args=(kind, action[1]))
                t.daemon = True
                t.start()
            elif kind in (INJECT, REPLAY_KEY, NEUTRALIZE):
                self._inject_q.put(action)  # SendInput must not run inside the hook callback
            elif kind == ACTION:
                threading.Thread(target=self._on_action, args=(action[1],), daemon=True).start()
            else:
                self._fire(kind)

    def _on_timer(self, kind: str, token: int) -> None:
        with self._lock:
            actions = self._machine.timer(kind, token) if self.enabled else []
            self._dispatch(actions)

    def _fire(self, kind: str) -> None:
        # opening the microphone or pasting can take longer than Windows allows a hook to answer: run it
        # on its own thread (in order), so the hook always answers at once and is never dropped
        self._callback_q.put(kind)

    def _callback_loop(self) -> None:
        while (kind := self._callback_q.get()) is not None:
            try:
                self._callbacks[kind]()
            except Exception:
                log.exception("hotkey callback %s failed", kind)

    def _inject_loop(self) -> None:
        while (action := self._inject_q.get()) is not None:
            if action[0] == INJECT:
                w.tap_key(action[1])
            elif action[0] == NEUTRALIZE:
                w.tap_key(VK_NEUTRAL)
            else:
                _, vk, scan, extended = action
                w.send_inputs([w.key_event(vk, scan=scan, extended=extended)])


def _machine_args(shortcuts: dict) -> dict:
    return {"push_to_talk": shortcuts.get("push_to_talk") or ["tab"],
            "double_tap": shortcuts.get("double_tap", False),
            "hands_free": hands_free_list(shortcuts.get("hands_free")),
            "push_to_talk_more": hands_free_list(shortcuts.get("push_to_talk_more")),
            "actions": {name: shortcuts.get(name, default) for name, default in ACTION_DEFAULTS.items()}}
