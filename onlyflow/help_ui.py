"""The Help page: how to use OnlyFlow, written with the shortcuts that are set right now."""

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from .hotkey import hands_free_list, label as keys_label
from .widgets import Page, button, card, clear_layout, label


def guide(shortcuts: dict) -> list[tuple[str, list[str]]]:
    """(heading, lines) of the guide. docs/HOW-TO-USE.md says the same with the default shortcuts."""
    holds = [keys_label(shortcuts["push_to_talk"])]
    holds += [keys_label(k) for k in hands_free_list(shortcuts.get("push_to_talk_more"))]
    hold = " or ".join(holds)

    def action(name: str) -> str:
        keys = shortcuts.get(name) or []
        return keys_label(keys) if keys else "not set (set it in Settings → Shortcuts)"

    hands_free = [f"Double-tap {keys_label(shortcuts['push_to_talk'])}."] if shortcuts.get("double_tap") else []
    hands_free += [f"Press {keys_label(k)}." for k in hands_free_list(shortcuts.get("hands_free"))]
    return [
        ("Dictate in three steps", [
            "1. Click in any text box (WhatsApp, Gmail, Word, a browser, a code editor).",
            f"2. Hold {hold} and speak.",
            "3. Release. Your words are typed where the cursor is.",
            "Press Esc while holding to cancel.",
        ]),
        ("Hands-free", (hands_free or ["Turn on double tap, or add a hands-free shortcut, in Settings → Shortcuts."])
         + (["Press again to stop."] if hands_free else [])),
        ("Shortcuts", [
            f"Dictate: hold {hold}",
            f"Paste the last dictation: {action('copy_last')}",
            f"Open OnlyFlow: {action('open_app')}",
            f"Start or stop a recording: {action('record_toggle')}",
        ]),
        ("Say it while you dictate", [
            "“new line” or “new paragraph” breaks the line.",
            "“scratch that” removes the sentence before it.",
            "“forget everything” or “start over” drops everything said before.",
            "“first … second …” or “bullet point …” makes a list.",
            "“summarize this”, “give it with bullet points”, “write a detailed prompt for this”, "
            "“write an email to …” or “call to action: …” gives you that format.",
        ]),
        ("API mode or Local mode", [
            "The Mode switch at the bottom left chooses where the work is done. Every start is on API.",
            "API: your voice and text go to your API provider. Fast, and the GPU stays free. Needs a key and internet.",
            "Local: everything runs on this PC. First turn on AI polish in Style → Auto cleanup.",
            "To add a key: Settings → API keys → Add an API key → choose Groq → paste the key → Test.",
        ]),
        ("Make it yours", [
            "Dictionary: names and words to spell your way, and replacements for words heard wrong.",
            "Snippets: say a short cue, get a long text.",
            "Style: a tone for personal messages, work messages, email and other apps, and the cleanup switches.",
            "Settings: shortcuts, microphone, output language, the languages you speak.",
        ]),
        ("Record a class or a call", [
            "Open Recordings, choose the laptop sound, your microphone or both, and press Start recording.",
            "Press Stop recording. You get a summary, the clean text and the full transcript.",
            "Tell the people in a call that you are recording.",
        ]),
        ("If something doesn't work", [
            "Nothing happens when you hold the key: look at the box at the bottom left. If it says Stopped, press "
            "Restart.",
            "Windows does not let OnlyFlow hear the key in apps that run as Administrator.",
            "Words are wrong or cut off: choose your real microphone in Settings → General (not a noise-removal one).",
            "The window is closed but OnlyFlow still works: it lives in the tray. Quit it from the tray icon's menu.",
            "Home → Original copies what the speech engine heard before cleanup.",
        ]),
    ]


class HelpPage(Page):
    def __init__(self, settings, open_settings) -> None:
        super().__init__("Help", "How to use OnlyFlow.", width=760)
        self.settings = settings
        self.open_button = button("Open settings", "primary", lambda: open_settings())
        row = QHBoxLayout()
        row.addWidget(self.open_button)
        row.addStretch(1)
        self.body.addLayout(row)
        self.sections = QVBoxLayout()
        self.sections.setSpacing(12)
        self.body.addLayout(self.sections)
        self.finish()
        self._shown = None
        self.refresh()

    def refresh(self, shortcuts: dict | None = None) -> None:
        sections = guide(shortcuts or self.settings["shortcuts"])
        if sections == self._shown:
            return
        self._shown = sections
        clear_layout(self.sections)
        for heading, lines in sections:
            lay = QVBoxLayout()
            lay.setContentsMargins(20, 16, 20, 16)
            lay.setSpacing(7)
            lay.addWidget(label(heading, "groupTitle"))
            for line in lines:
                lay.addWidget(label(line, "bodyText", wrap=True))
            self.sections.addWidget(card(lay))

    def showEvent(self, event) -> None:
        self.refresh()
        super().showEvent(event)
