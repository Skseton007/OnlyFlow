"""Learn from the words the user fixes by hand after a dictation (Wispr Flow style).

After OnlyFlow pastes text, this watches the text box that received it (Windows UI Automation, read-only) for up to
two minutes. When the user has edited the pasted words and then stops typing for a few seconds, the difference is
handed to learn.learn(): a corrected word or phrase becomes a Dictionary replacement, counted every time it is chosen.
Password boxes are never read. Nothing leaves the PC; only the small corrections are kept, never the surrounding text.
"""

import logging
import threading
import time

from . import learn

log = logging.getLogger(__name__)

WATCH_SECONDS = 120.0
SETTLE_SECONDS = 3.0         # the text must stay unchanged this long before it is read as "finished editing"
POLL = 0.6

_uia = None


def _automation():
    global _uia
    if _uia is None:
        import comtypes.client
        mod = comtypes.client.GetModule("UIAutomationCore.dll")
        _uia = (comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=mod.IUIAutomation), mod)
    return _uia


def read_focused_text() -> str | None:
    """The text of the focused edit control, or None (no text box, a password box, or it cannot be read)."""
    try:
        auto, mod = _automation()
        el = auto.GetFocusedElement()
        if el is None or el.CurrentIsPassword:
            return None
        try:                                                        # a document / rich edit: the whole text
            pattern = el.GetCurrentPattern(10014).QueryInterface(mod.IUIAutomationTextPattern)
            return pattern.DocumentRange.GetText(-1)
        except Exception:
            pattern = el.GetCurrentPattern(10002).QueryInterface(mod.IUIAutomationValuePattern)
            return pattern.CurrentValue
    except Exception:
        return None


def _region(pasted: str, field: str) -> str | None:
    """The words of the field that correspond to the pasted words, even after the user edited inside them."""
    from difflib import SequenceMatcher
    pw, fw = pasted.split(), field.split()
    kp, kf = [learn.key_of(w) for w in pw], [learn.key_of(w) for w in fw]
    blocks = [m for m in SequenceMatcher(None, kf, kp, autojunk=False).get_matching_blocks() if m.size]
    if not blocks or sum(m.size for m in blocks) < max(2, len(pw) // 2):
        return None                                                 # the pasted words are gone: not an edit
    first, last = blocks[0], blocks[-1]
    start = max(0, first.a - first.b)
    # up to the last matching word, plus the pasted words after it (those are the ones the user changed)
    end = min(len(fw), last.a + last.size + (len(pw) - (last.b + last.size)))
    return " ".join(fw[start:max(end, start + 1)])


class Watcher(threading.Thread):
    def __init__(self, pasted: str, settings, reader=read_focused_text, poll: float = POLL,
                 settle: float = SETTLE_SECONDS, seconds: float = WATCH_SECONDS) -> None:
        super().__init__(name="onlyflow-learn", daemon=True)
        self.pasted, self.settings, self.reader = pasted.strip(), settings, reader
        self.poll, self.settle, self.seconds = poll, settle, seconds
        self.stop = threading.Event()
        self.learned: list[tuple[str, str]] = []

    def run(self) -> None:
        if len(self.pasted.split()) < 2:
            return
        end = time.monotonic() + self.seconds
        before = None
        changed_at = None
        base = None
        last_seen = None
        while time.monotonic() < end and not self.stop.is_set():
            time.sleep(self.poll)
            field = self.reader()
            if field is None:
                continue
            if base is None:                    # the first reading: the pasted words must be in it
                if self.pasted in field:
                    base = field
                    last_seen = field
                continue
            if field != last_seen:
                last_seen, changed_at = field, time.monotonic()
                continue
            if changed_at is not None and time.monotonic() - changed_at >= self.settle and field != base:
                self._learn(field)
                base, changed_at = field, None
                if self.pasted not in field:
                    pass                          # the text moved on; learn from the region next time only

    def _learn(self, field: str) -> None:
        region = _region(self.pasted, field)
        if not region:
            return
        pairs = learn.learn(self.settings["replacements"], self.pasted, region)
        if pairs:
            self.learned += pairs
            self.settings.save()
            log.info("Learned %d correction(s) from your edit", len(pairs))
            self.pasted = region


_current: Watcher | None = None


def start(pasted: str, settings) -> None:
    """Watch the text box that just received `pasted` (replaces a watcher from the previous dictation)."""
    global _current
    try:
        if settings is None or not settings.get("learn_corrections", True):
            return
        if _current is not None:
            _current.stop.set()
        _current = Watcher(pasted, settings)
        _current.start()
    except Exception:                       # learning is a bonus: it must never get in the way of a dictation
        log.exception("Could not start learning from corrections")
