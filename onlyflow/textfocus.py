"""Is the keyboard focus in a place where text can be typed? Used by "copy last dictation": it also pastes
when a text box is active, and only copies otherwise.

Asked through Windows UI Automation (works in browsers, Electron apps and most native controls); the old
Win32 text caret is the fallback for apps that don't answer.
"""

import ctypes
import logging
from ctypes import wintypes

log = logging.getLogger(__name__)

EDIT, DOCUMENT, COMBOBOX = 50004, 50030, 50003
VALUE_IS_READ_ONLY = 30046
_uia = None


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT)]


def _caret_present() -> bool:
    info = _GuiThreadInfo()
    info.cbSize = ctypes.sizeof(info)
    return bool(ctypes.windll.user32.GetGUIThreadInfo(0, ctypes.byref(info)) and info.hwndCaret)


def _automation():
    global _uia
    if _uia is None:
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as client
        _uia = comtypes.client.CreateObject(client.CUIAutomation, interface=client.IUIAutomation)
    return _uia


def text_field_focused() -> bool:
    """True when the focused control accepts typing. Call from a worker thread (COM is initialised here)."""
    try:
        import comtypes
        comtypes.CoInitialize()
        element = _automation().GetFocusedElement()
        kind = element.CurrentControlType
        if kind not in (EDIT, DOCUMENT, COMBOBOX):
            return _caret_present()
        read_only = element.GetCurrentPropertyValue(VALUE_IS_READ_ONLY)
        return read_only is not True
    except Exception:
        log.debug("UI Automation could not tell; using the text caret", exc_info=True)
        return _caret_present()
