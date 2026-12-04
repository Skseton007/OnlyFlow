"""Insert text into whatever app has focus: clipboard + Ctrl+V, then put the user's clipboard back."""

import ctypes
import logging
import time

from . import richtext, winapi as w

log = logging.getLogger(__name__)

# Handle-based (GDI/owner) formats can't be copied byte-for-byte; Windows re-synthesizes most of them.
_SKIP_FORMATS = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}


class _Clipboard:
    def __enter__(self):
        for _ in range(20):
            if w.user32.OpenClipboard(None):
                return self
            time.sleep(0.02)
        raise OSError("Clipboard is busy")

    def __exit__(self, *exc):
        w.user32.CloseClipboard()


def _global_from_bytes(data: bytes):
    handle = w.kernel32.GlobalAlloc(w.GMEM_MOVEABLE, max(1, len(data)))
    ptr = w.kernel32.GlobalLock(handle)
    ctypes.memmove(ptr, data, len(data))
    w.kernel32.GlobalUnlock(handle)
    return handle


def snapshot() -> list[tuple[int, bytes]]:
    saved = []
    with _Clipboard():
        fmt = w.user32.EnumClipboardFormats(0)
        while fmt:
            if fmt not in _SKIP_FORMATS and not (0x200 <= fmt <= 0x3FF):
                handle = w.user32.GetClipboardData(fmt)
                size = w.kernel32.GlobalSize(handle) if handle else 0
                if size:
                    ptr = w.kernel32.GlobalLock(handle)
                    if ptr:
                        saved.append((fmt, ctypes.string_at(ptr, size)))
                        w.kernel32.GlobalUnlock(handle)
            fmt = w.user32.EnumClipboardFormats(fmt)
    return saved


def restore(saved: list[tuple[int, bytes]]) -> None:
    with _Clipboard():
        w.user32.EmptyClipboard()
        for fmt, data in saved:
            w.user32.SetClipboardData(fmt, _global_from_bytes(data))


def set_text(text: str, private: bool = True) -> None:
    """Put `text` on the clipboard: plain text always, plus "HTML Format" when it has bold or lists.

    Apps that understand rich text (Word, Docs, Gmail, Notion, Slack...) paste the formatted version;
    plain-text boxes paste the plain one, which never contains the ** markers.
    """
    plain = richtext.to_plain(text)
    rich = richtext.cf_html(richtext.to_html(text)) if richtext.has_markup(text) else None
    with _Clipboard():
        w.user32.EmptyClipboard()
        w.user32.SetClipboardData(w.CF_UNICODETEXT, _global_from_bytes((plain + "\0").encode("utf-16-le")))
        if rich is not None:
            w.user32.SetClipboardData(w.user32.RegisterClipboardFormatW("HTML Format"), _global_from_bytes(rich + b"\0"))
        if private:  # keep dictations out of Win+V history and cloud clipboard
            zero = (0).to_bytes(4, "little")
            for name in ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard"):
                w.user32.SetClipboardData(w.user32.RegisterClipboardFormatW(name), _global_from_bytes(zero))
            w.user32.SetClipboardData(
                w.user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing"),
                _global_from_bytes(b"\0"))


_MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)    # Shift, Ctrl, Alt, left/right Win


def wait_for_modifiers(timeout: float = 1.5) -> bool:
    """Wait until no Shift/Ctrl/Alt/Win key is held. Ctrl+V sent while Alt (the push-to-talk key) or another
    modifier is still down becomes Ctrl+Alt+V, which pastes nothing. True when the keys are free."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not any(w.user32.GetAsyncKeyState(vk) & 0x8000 for vk in _MODIFIERS):
            return True
        time.sleep(0.02)
    return False


def paste_text(text: str, restore_delay: float = 1.0, on_pasted=None, keep: bool = False, hwnd: int = 0) -> None:
    """Paste `text` where the cursor is. With keep=True the text stays on the clipboard afterwards (used when
    it is not certain the paste landed, so Ctrl+V still works); otherwise the user's clipboard is put back.
    hwnd: the window the user was typing in; if another window came in front meanwhile, it is brought back first."""
    try:
        saved = None if keep else snapshot()
    except OSError:
        saved = None
        log.warning("Could not save clipboard before paste")
    if not wait_for_modifiers():
        log.warning("A modifier key is still held; pasting anyway")
    if hwnd and w.user32.GetForegroundWindow() != hwnd:
        log.info("Another window came to the front while transcribing; giving the focus back")
        if not w.focus_window(hwnd):
            log.warning("Could not bring the window back to the front")
        time.sleep(0.05)
    set_text(text, private=not keep)
    ours = w.user32.GetClipboardSequenceNumber()
    time.sleep(0.05)
    w.send_ctrl_v()
    if on_pasted:
        on_pasted()
    # The target app reads the clipboard after it handles Ctrl+V; browsers and Electron apps (Chrome, Claude,
    # WhatsApp) can take well over 0.3 s when busy, and restoring sooner made them paste the old clipboard.
    time.sleep(restore_delay)
    if saved is not None and w.user32.GetClipboardSequenceNumber() == ours:
        try:
            restore(saved)
        except OSError:
            log.warning("Could not restore clipboard")


def copy_text(text: str) -> None:
    set_text(text, private=False)
