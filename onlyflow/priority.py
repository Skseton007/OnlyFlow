"""Run as an ordinary program, not as a background chore.

The keep-alive task (like any scheduled task) starts OnlyFlow "below normal" with low memory priority: when the laptop
is busy, Windows then gives it little CPU and pushes most of it out of RAM, so the first key press or click after a
pause waited while it was read back from disk. Nothing in Windows is changed; the process only asks for the normal
level for itself (the speech engine it starts inherits it).
"""

import ctypes
import logging
from ctypes import wintypes

log = logging.getLogger(__name__)

NORMAL_PRIORITY_CLASS = 0x20
ABOVE_NORMAL_PRIORITY_CLASS = 0x8000
HIGH_PRIORITY_CLASS = 0x80
THREAD_PRIORITY_HIGHEST = 2
_MEMORY_PRIORITY, _POWER_THROTTLING = 0, 4          # PROCESS_INFORMATION_CLASS values
_MEMORY_NORMAL = 5


class _Throttling(ctypes.Structure):
    _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.GetCurrentThread.restype = wintypes.HANDLE
    k.GetPriorityClass.argtypes = [wintypes.HANDLE]
    k.GetPriorityClass.restype = wintypes.DWORD
    k.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
    k.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    return k


def normal() -> None:
    """Normal CPU and memory priority, and no "efficiency mode" slow-down while the window is hidden."""
    try:
        k = _kernel32()
        me = k.GetCurrentProcess()
        if k.GetPriorityClass(me) not in (ABOVE_NORMAL_PRIORITY_CLASS, HIGH_PRIORITY_CLASS):
            k.SetPriorityClass(me, NORMAL_PRIORITY_CLASS)
        memory = wintypes.ULONG(_MEMORY_NORMAL)
        k.SetProcessInformation(me, _MEMORY_PRIORITY, ctypes.byref(memory), ctypes.sizeof(memory))
        never = _Throttling(1, 0x1, 0x0)             # control "execution speed", and leave it unthrottled
        k.SetProcessInformation(me, _POWER_THROTTLING, ctypes.byref(never), ctypes.sizeof(never))
    except Exception:
        log.warning("Could not set the process priority", exc_info=True)


def urgent_thread() -> None:
    """For the keyboard hook: Windows waits for it on every key press, so it must run ahead of other work."""
    try:
        k = _kernel32()
        k.SetThreadPriority(k.GetCurrentThread(), THREAD_PRIORITY_HIGHEST)
    except Exception:
        log.debug("could not raise the thread priority", exc_info=True)
