"""The Dictionary, Snippets and Style pages."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QPushButton, QSizePolicy, QVBoxLayout

from . import theme
from .cleanup import apply_tone
from .config import CATEGORIES
from .widgets import (ListEditor, Page, Tabs, Toggle, button, column, label, plain_label, setting_row, stack_card)

CATEGORY_LABELS = {"personal": "Personal messages", "work": "Work messages", "email": "Email", "other": "Other apps"}
CATEGORY_HINTS = {
    "personal": "WhatsApp, Telegram, Discord, Signal, Messenger…",
    "work": "Slack, Microsoft Teams, Google Chat, Zoom…",
    "email": "Outlook, Gmail, Thunderbird, Proton Mail…",
    "other": "Everything else: docs, browsers, code editors, notes…",
}
TONE_CARDS = [
    ("formal", "Formal.", "Capitals and full punctuation"),
    ("casual", "Casual", "Capitals, lighter punctuation"),
    ("very_casual", "very casual", "No capitals, lighter punctuation"),
    ("excited", "Excited!", "Ends with energy"),
]
TONE_SAMPLE = "hey, are you around later. i'd love to go over the launch plan."


class DictionaryPage(Page):
    def __init__(self, settings) -> None:
        super().__init__("Dictionary", "Names, brands and jargon OnlyFlow should always spell your way. "
                                       "They also help the speech model hear them correctly.")
        self.settings = settings
        self.tabs = Tabs()

        def setter(key):
            return lambda items: settings.__setitem__(key, items)

        self.words = ListEditor([("word", "Add a word or name, e.g. Ibrahim")],
                                lambda w: plain_label(w, "rowText", wrap=None),
                                lambda: settings["dictionary"], setter("dictionary"), search="Search words")
        self.tabs.add("Words", column(self.words))

        self.reps = ListEditor(
            [("heard", "When I say…"), ("written", "Write…")],
            lambda r: plain_label(f"{r['heard']}  →  {r['written']}"
                                  + (f"   (learned · chosen {r['counts'].get(r['written'], 1)}×)"
                                     if r.get("counts") else ""), "rowText", wrap=None),
            lambda: settings["replacements"], setter("replacements"), search="Search replacements")
        self.learn = Toggle(bool(settings.get("learn_corrections", True)))
        self.learn.toggled.connect(lambda on: settings.__setitem__("learn_corrections", on))
        self.tabs.add("Replacements", column(
            label("When the model keeps hearing something wrong, fix it here. OnlyFlow also learns by itself: when "
                  "you correct a word in the text it just typed, the correction is saved here, and the replacement "
                  "you chose most often is the one used.", "pageSubtitle", wrap=True),
            stack_card([setting_row("Learn from my corrections", "Watches the text box after a dictation (read-only, "
                                    "nothing leaves this PC; password boxes are never read).", self.learn)]),
            self.reps))

        self.hinglish = ListEditor(
            [("heard", "Written as… e.g. nahin"), ("written", "Always write… e.g. nahi")],
            lambda r: plain_label(f"{r['heard']}  →  {r['written']}", "rowText", wrap=None),
            lambda: settings["hinglish_words"], setter("hinglish_words"), search="Search spellings")
        self.restore = button("Restore the built-in list", "ghost", self._restore_hinglish)
        self.tabs.add("Hinglish spellings", column(
            label("Used when the output is Hinglish: one spelling for every word (nahin / nhi → nahi) and names "
                  "written right (cloud code → Claude Code). The names are also given to the voice-to-text model as "
                  "a hint. Add your own words, or remove any you don't want.", "pageSubtitle", wrap=True),
            self.hinglish, self.restore))
        self.body.addWidget(self.tabs)
        self.finish()

    def _restore_hinglish(self) -> None:
        from .hinglishfix import default_words
        mine = [w for w in self.settings["hinglish_words"]
                if w.get("heard", "").lower() not in {d["heard"] for d in default_words()}]
        self.settings["hinglish_words"] = default_words() + mine        # your own words are kept
        self.hinglish.rebuild()

    def showEvent(self, event) -> None:       # corrections are learned in the background: show the latest list
        self.reps.rebuild()
        self.words.rebuild()
        self.learn.sync(bool(self.settings.get("learn_corrections", True)))
        super().showEvent(event)


class SnippetsPage(Page):
    def __init__(self, settings) -> None:
        super().__init__("Snippets", "Say a short cue and OnlyFlow types the full text: your email, an address, "
                                     "a sign-off, a link you share all the time.")

        def render(s):
            lay = column(plain_label(f"“{s['trigger']}”", "groupTitle"), plain_label(s["text"], "rowMeta"),
                         spacing=2)
            return lay

        self.editor = ListEditor([("trigger", "Cue, e.g. my email"), ("text", "Expands to…")], render,
                                 lambda: settings["snippets"], lambda items: settings.__setitem__("snippets", items),
                                 multiline_last=True, search="Search snippets")
        self.body.addWidget(self.editor)
        self.finish()


class StylePage(Page):
    def __init__(self, settings) -> None:
        super().__init__("Style", "OnlyFlow notices which app you're dictating into and formats your words to fit.")
        self.settings = settings
        self.category = "personal"
        self.tabs = Tabs()

        # one set of tone cards, shared by the four app tabs
        self.tone_group = QButtonGroup(self)
        self.tone_buttons = {}
        self.hints = {}
        self.grids = {}
        for cat in CATEGORIES:
            hint = label(CATEGORY_HINTS[cat], "pageSubtitle", wrap=True)
            grid = QGridLayout()
            grid.setSpacing(12)
            page = column(hint, spacing=12)
            page.layout().insertLayout(1, grid)
            self.grids[cat] = grid
            self.tabs.add(CATEGORY_LABELS[cat], page)
        for i, (tone, title, sub) in enumerate(TONE_CARDS):
            b = QPushButton()
            b.setObjectName("toneCard")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(190)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            inner = QVBoxLayout(b)
            inner.setContentsMargins(14, 14, 14, 14)
            inner.setSpacing(6)
            t = label(title, "rowText")
            t.setStyleSheet(f'font-family: "{theme.FONT_SERIF}", "Georgia"; font-size: 23px; background: transparent;')
            s = label(sub, "rowMeta", wrap=True)
            s.setStyleSheet("background: transparent;")
            ex = label(apply_tone(TONE_SAMPLE, tone), "rowText", wrap=True)
            ex.setStyleSheet(f"background: {theme.CARD}; color: {theme.TEXT_2}; font-size: 12px; "
                             "border-radius: 9px; padding: 8px;")
            for child in (t, s):
                inner.addWidget(child)
            inner.addStretch(1)
            inner.addWidget(ex)
            for child in (t, s, ex):
                child.setAttribute(Qt.WA_TransparentForMouseEvents)
            b.setAccessibleName(title)
            b.clicked.connect(lambda _=False, tn=tone: self._select_tone(tn))
            self.tone_group.addButton(b)
            self.tone_buttons[tone] = b

        cleanup = settings["cleanup"]
        rows, self.toggles = [], {}
        for key, title, desc in (
            ("fillers", "Remove filler words", "Drops um, uh, hmm and similar sounds."),
            ("backtrack", "Understand “scratch that”", "Saying scratch that removes the sentence before it."),
            ("spoken_commands", "Spoken line breaks", "Say “new line” or “new paragraph”."),
            ("stutters", "Smooth out repeats", "“I I think” becomes “I think”; “very very” stays."),
            ("structure", "Lists, headings and paragraphs", "Repeat an opener (“I need voice access, I need "
                          "message access…”) or say “first … second …” / “bullet point …” and OnlyFlow builds a "
                          "list under a bold heading. Long dictations are split into paragraphs. Rich-text apps "
                          "(Word, Docs, Gmail, Notion, Slack) get real bold and bullets; plain boxes get clean "
                          "text. Your words are never changed."),
            ("emphasis", "Bold the important parts", "Makes “very important”, “don't forget”, and labels like "
                         "“Important,” / “Warning:” bold in rich-text apps. You can also say “start bold … "
                         "stop bold” around anything you want bold."),
            ("grammar", "Fix common grammar mistakes", "“she don't” → “she doesn't”, “so many time” → “so many "
                        "times”, “more better” → “better”, “I want create” → “I want to create”, question marks, and "
                        "other slips of spoken English. Fixed rules only: it never rewrites your sentences."),
            ("compose", "Voice commands choose the format", "Say “summarize this”, “give it with bullet points” or "
                        "“write a full detailed prompt for this” after (or before) what you want, and you get that "
                        "format, built only from what you said. Also “write an email to …” and “call to action: …”. "
                        "A command must be said as an instruction; ordinary sentences are typed as they are."),
            ("ai", "AI polish (local)", "Wispr-style rewrite: drops fillers (yeah, like, you know, basically), "
                   "repeats and the wrong half of self-corrections (“five no no six” → “six”), fixes grammar. "
                   "Runs on this PC and never translates. English and Roman Hinglish. Also needed for Local mode. "
                   "Edit its instructions in docs/cleanup-prompt.md."),
        ):
            tog = Toggle(cleanup.get(key, True))
            tog.toggled.connect(lambda on, k=key: self._set_cleanup(k, on))
            self.toggles[key] = tog
            rows.append(setting_row(title, desc, tog))
        self.tabs.add("Auto cleanup", column(
            label("These apply to every dictation, whichever app you're in.", "pageSubtitle", wrap=True),
            stack_card(rows)))
        self.tabs.changed.connect(self._tab_changed)
        self.body.addWidget(self.tabs)
        self.finish()
        self._select_category(self.category)

    def _tab_changed(self, index: int) -> None:
        if index < len(CATEGORIES):
            self._select_category(CATEGORIES[index])

    def _select_category(self, cat: str) -> None:
        self.category = cat
        grid = self.grids[cat]
        for i, (tone, _title, _sub) in enumerate(TONE_CARDS):
            grid.addWidget(self.tone_buttons[tone], 0, i)            # moves the shared cards to this tab
            self.tone_buttons[tone].show()
        self.tone_buttons[self.settings["styles"].get(cat, "formal")].setChecked(True)

    def _select_tone(self, tone: str) -> None:
        styles = dict(self.settings["styles"])
        styles[self.category] = tone
        self.settings["styles"] = styles

    def _set_cleanup(self, key: str, on: bool) -> None:
        c = dict(self.settings["cleanup"])
        c[key] = on
        self.settings["cleanup"] = c

    def sync(self) -> None:
        """The same switches can be changed in Settings (voice commands): show what is saved now."""
        for key, toggle in self.toggles.items():
            toggle.sync(bool(self.settings["cleanup"].get(key, True)))

    def showEvent(self, event) -> None:
        self.sync()
        super().showEvent(event)
