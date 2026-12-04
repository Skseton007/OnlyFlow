"""Which app is the user dictating into, and which style category does it belong to?"""

import ctypes
from ctypes import wintypes
from dataclasses import dataclass

from . import winapi as w

EMAIL_EXES = {"outlook.exe", "olk.exe", "thunderbird.exe", "hxoutlook.exe", "mailspring.exe", "em client.exe"}
WORK_EXES = {"slack.exe", "ms-teams.exe", "teams.exe", "zoom.exe", "mattermost.exe", "webex.exe"}
PERSONAL_EXES = {"whatsapp.exe", "whatsapp.root.exe", "telegram.exe", "discord.exe", "signal.exe",
                 "messenger.exe", "viber.exe", "skype.exe"}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe"}
EMAIL_TITLES = ("gmail", "outlook", "proton mail", "yahoo mail", "fastmail", "zoho mail")
WORK_TITLES = ("slack", "microsoft teams", "google chat", "linear", "jira", "notion")
PERSONAL_TITLES = ("whatsapp", "messenger", "telegram", "discord", "instagram", "signal")


@dataclass
class AppContext:
    hwnd: int
    exe: str
    title: str
    category: str

    @property
    def display_name(self) -> str:
        return self.exe.rsplit(".", 1)[0].replace("-", " ").title() if self.exe else "Unknown app"


def _exe_for(hwnd) -> str:
    pid = wintypes.DWORD()
    w.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = w.kernel32.OpenProcess(w.PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if w.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        w.kernel32.CloseHandle(handle)


def _title_for(hwnd) -> str:
    n = w.user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    w.user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def categorize(exe: str, title: str) -> str:
    t = title.lower()
    if exe in EMAIL_EXES:
        return "email"
    if exe in WORK_EXES:
        return "work"
    if exe in PERSONAL_EXES:
        return "personal"
    if exe in BROWSERS:
        for cat, keys in (("email", EMAIL_TITLES), ("work", WORK_TITLES), ("personal", PERSONAL_TITLES)):
            if any(k in t for k in keys):
                return cat
    return "other"


def foreground() -> AppContext:
    hwnd = w.user32.GetForegroundWindow()
    exe, title = (_exe_for(hwnd), _title_for(hwnd)) if hwnd else ("", "")
    return AppContext(int(hwnd or 0), exe, title, categorize(exe, title))
