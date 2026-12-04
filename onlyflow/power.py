"""Is the laptop plugged in? Many laptops switch the NVIDIA GPU off for compute on battery (balanced /
eco mode), which makes the speech engine fall back to the CPU; when the charger is connected it can use
the GPU again."""

import ctypes
from ctypes import wintypes


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [("ACLineStatus", wintypes.BYTE), ("BatteryFlag", wintypes.BYTE),
                ("BatteryLifePercent", wintypes.BYTE), ("SystemStatusFlag", wintypes.BYTE),
                ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]


def on_ac_power() -> bool | None:
    """True when plugged in, False on battery, None if Windows doesn't say."""
    status = _SystemPowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        return None
    line = status.ACLineStatus & 0xFF
    return {1: True, 0: False}.get(line)


def active_plan_name() -> str:
    """The name of the active Windows power plan, e.g. "Silent", "Performance", "Turbo" (ASUS Armoury Crate sets
    these for its modes), "Balanced". Empty if Windows doesn't say."""
    try:
        powrprof = ctypes.windll.powrprof
        guid_ptr = ctypes.c_void_p()
        if powrprof.PowerGetActiveScheme(None, ctypes.byref(guid_ptr)) != 0:
            return ""
        try:
            size = wintypes.DWORD(0)
            powrprof.PowerReadFriendlyName(None, guid_ptr, None, None, None, ctypes.byref(size))
            buf = ctypes.create_string_buffer(size.value or 2)
            if powrprof.PowerReadFriendlyName(None, guid_ptr, None, None, buf, ctypes.byref(size)) != 0:
                return ""
            return buf.raw.decode("utf-16-le", "ignore").split("\x00")[0]
        finally:
            ctypes.windll.kernel32.LocalFree(guid_ptr)
    except (OSError, AttributeError):
        return ""


def mode_device() -> str | None:
    """"cuda" in the Performance / Turbo modes, "cpu" in Silent mode, None for any other plan."""
    name = active_plan_name().lower()
    if "silent" in name or "quiet" in name or "eco" in name:
        return "cpu"
    if "turbo" in name or "performance" in name:
        return "cuda"
    return None


def power_signature() -> tuple:
    """Charger state plus Windows' power mode (Best power efficiency / Balanced / Best performance).
    Changes when the user plugs in or unplugs, or moves the power-mode slider."""
    mode = None
    try:
        guid = (ctypes.c_byte * 16)()
        if ctypes.windll.powrprof.PowerGetEffectiveOverlayScheme(ctypes.byref(guid)) == 0:
            mode = bytes(guid).hex()
    except (OSError, AttributeError):
        pass
    return on_ac_power(), mode, active_plan_name()


def gpu_available() -> bool:
    """Does the NVIDIA GPU work for compute right now? Asked in a short-lived child process, so this
    process never loads CUDA (which would keep the GPU powered)."""
    import subprocess
    import sys
    from pathlib import Path
    exe = Path(sys.executable).with_name("python.exe")
    code = "import sys; import onlyflow.stt; import ctranslate2; sys.exit(0 if ctranslate2.get_cuda_device_count() else 1)"
    try:
        done = subprocess.run([str(exe if exe.exists() else sys.executable), "-c", code], timeout=60,
                              cwd=str(Path(__file__).resolve().parent.parent), capture_output=True,
                              creationflags=0x08000000)  # CREATE_NO_WINDOW
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
