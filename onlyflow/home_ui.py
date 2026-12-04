"""The Home page: greeting, the shortcut banner, dictation history grouped by day with search, and the stats card."""

import datetime as dt

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import paste, theme
from .hotkey import hands_free_list, is_typing_key, label as keys_label
from .widgets import (ICONS, Page, button, card, clear_layout, divider, icon_button, label, plain_label, rebuilding,
                      search_box)

SHOWN = 60            # newest dictations listed without a search
SEARCHED = 5000       # how far back a search looks
FOUND = 100
FIRST, BATCH = 10, 5  # rows made at once (they fill the screen), then per idle moment


def greeting(now: dt.datetime) -> str:
    return "Good morning" if now.hour < 12 else "Good afternoon" if now.hour < 18 else "Good evening"


def day_title(day: dt.date, today: dt.date) -> str:
    if day == today:
        return "TODAY"
    if day == today - dt.timedelta(days=1):
        return "YESTERDAY"
    return day.strftime("%A, %d %B" if day.year == today.year else "%d %B %Y").upper()


class HistoryRow(QWidget):
    """One dictation: time, text, and Copy / Original / Delete that appear while the pointer is over it. The three
    buttons are only made when the pointer first arrives: sixty rows would otherwise make 180 unseen buttons."""

    def __init__(self, r: dict, on_delete) -> None:
        super().__init__()
        self.record, self._on_delete = r, on_delete
        self.copy = self.original = self.delete = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 12, 10, 12)
        lay.setSpacing(14)
        meta = label(dt.datetime.fromisoformat(r["ts"]).strftime("%H:%M"), "rowMeta")
        meta.setFixedWidth(40)
        lay.addWidget(meta, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        text = plain_label(r["text"], "rowText")
        text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        text.setMinimumWidth(80)
        col.addWidget(text)
        col.addWidget(plain_label(f"{r['app']} · {r['words']} words", "rowMeta", wrap=False))
        lay.addLayout(col, 1)

        self.actions = QWidget()
        self.actions.setFixedSize(94, 28)              # the room is kept, so the text doesn't move
        lay.addWidget(self.actions, 0, Qt.AlignTop)

    def _make_buttons(self) -> None:
        r = self.record
        actions = QHBoxLayout(self.actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(2)
        actions.addStretch(1)
        self.copy = icon_button("copy", "Copy")
        self.copy.clicked.connect(lambda: self._copy(self.copy, "copy", r["text"]))
        actions.addWidget(self.copy)
        if r.get("raw") and r["raw"].strip() != r["text"].strip():
            self.original = icon_button("original", "Copy what the speech engine heard, before cleanup:\n" + r["raw"])
            self.original.clicked.connect(lambda: self._copy(self.original, "original", r["raw"]))
            actions.addWidget(self.original)
        self.delete = icon_button("delete", "Delete from history", lambda: self._on_delete(r["id"]))
        actions.addWidget(self.delete)

    def _copy(self, btn, icon: str, text: str) -> None:
        paste.copy_text(text)
        btn.setIcon(theme.glyph_icon(ICONS["done"], 16, theme.LAGOON))      # a tick: it is on the clipboard

        def back() -> None:
            try:
                btn.setIcon(theme.glyph_icon(ICONS[icon], 16))
            except RuntimeError:
                pass                                          # the list was rebuilt meanwhile
        QTimer.singleShot(1200, back)

    def _show_buttons(self, shown: bool) -> None:
        for btn in (self.copy, self.original, self.delete):
            if btn is not None:
                btn.setVisible(shown)

    def enterEvent(self, event) -> None:
        if self.copy is None:
            self._make_buttons()
        self._show_buttons(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._show_buttons(False)
        super().leaveEvent(event)


class HomePage(Page):
    insights_requested = Signal()

    def __init__(self, controller, history) -> None:
        super().__init__("", "", width=940)
        self.controller, self.history = controller, history
        self._day = None

        columns = QHBoxLayout()
        columns.setSpacing(22)
        left = QVBoxLayout()
        left.setSpacing(14)
        columns.addLayout(left, 1)

        banner = card(name="banner")
        text = QVBoxLayout(banner)
        text.setContentsMargins(24, 20, 24, 20)
        text.setSpacing(8)
        self.title_row = QHBoxLayout()
        self.title_row.setSpacing(9)
        text.addLayout(self.title_row)
        self.hero_text = label("", "bannerText", wrap=True)
        text.addWidget(self.hero_text)
        left.addWidget(banner)
        self.show_shortcuts(controller.settings["shortcuts"])

        left.addSpacing(4)
        self.search = search_box("Search your dictations")
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self._search_timer = QTimer(self, interval=200, singleShot=True)
        self._search_timer.timeout.connect(self.refresh)
        left.addWidget(self.search)
        self.list_box = QWidget()
        self.list_layout = QVBoxLayout(self.list_box)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(8)
        left.addWidget(self.list_box)
        self.stale = False                    # a dictation arrived while the page was not on screen
        self._pending: list = []              # rows still to be made
        self._more = QTimer(self, interval=15, singleShot=True)
        self._more.timeout.connect(lambda: self._add_rows())
        left.addStretch(1)

        stats = card()
        stats.setFixedWidth(196)
        stats.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        s = QVBoxLayout(stats)
        s.setContentsMargins(18, 16, 18, 14)
        s.setSpacing(0)
        self.stat_labels = {}
        for i, (key, name) in enumerate((("words", "total words"), ("wpm", "words per minute"),
                                         ("streak", "day streak"))):
            if i:
                s.addWidget(divider(0))
            s.addSpacing(8)
            value = label("0", "statValue")
            self.stat_labels[key] = value
            s.addWidget(value)
            s.addWidget(label(name, "statLabel"))
            s.addSpacing(8)
        s.addWidget(button("View your insights →", "link", self.insights_requested.emit))
        columns.addWidget(stats, 0, Qt.AlignTop)
        self.body.addLayout(columns)
        self.finish()

        self._clock = QTimer(self, interval=60_000)       # the app runs for days: the date must move on
        self._clock.timeout.connect(self.update_header)
        self._clock.start()
        self.refresh()

    def show_shortcuts(self, shortcuts: dict) -> None:
        clear_layout(self.title_row)
        self.title_row.addWidget(label("Hold", "bannerTitle"))
        for part in keys_label(shortcuts["push_to_talk"]).split(" + "):
            self.title_row.addWidget(label(part, "kbd"))
        self.title_row.addWidget(label("and speak", "bannerTitle"))
        self.title_row.addStretch(1)
        extra = []
        if is_typing_key(shortcuts["push_to_talk"]):
            extra.append(f"A quick tap still types a normal {keys_label(shortcuts['push_to_talk'])}.")
        if shortcuts.get("double_tap"):
            extra.append(f"Double-tap {keys_label(shortcuts['push_to_talk'])} for hands-free.")
        for keys in hands_free_list(shortcuts.get("hands_free")):
            extra.append(f"{keys_label(keys)} starts and stops hands-free.")
        self.hero_text.setText(" ".join(["Works in any app you can type in. Release to insert your words.", *extra,
                                         "Esc cancels."]))

    def update_header(self, now: dt.datetime | None = None) -> None:
        now = now or dt.datetime.now()
        if self._day not in (None, dt.date.today()):
            self.refresh()                       # a new day: TODAY / YESTERDAY and the streak change
        self.title_label.setText(greeting(now))
        self.subtitle_label.setText(now.strftime("%A, %d %B"))
        self.subtitle_label.setVisible(True)

    def _update_stats(self) -> None:
        s = self.history.stats()
        self.stat_labels["words"].setText(f"{s['words']:,}")
        self.stat_labels["wpm"].setText(str(s["wpm"]) if s["wpm"] else "–")
        self.stat_labels["streak"].setText(str(s["streak"]))

    def history_changed(self) -> None:
        """After a dictation. Nothing is drawn while the page can't be seen: it is brought up to date when shown."""
        if self.isVisible():
            self.refresh()
        else:
            self.stale = True

    def refresh(self) -> None:
        self.stale = False
        self._day = dt.date.today()
        self.update_header()
        self._update_stats()

        query = self.search.text().strip().lower()
        if query:
            rows = [r for r in self.history.recent(SEARCHED)
                    if query in r["text"].lower() or query in (r["app"] or "").lower()][:FOUND]
        else:
            rows = self.history.recent(SHOWN)
        with rebuilding(self.list_box):
            self._fill(rows, query)

    def _fill(self, rows: list[dict], query: str) -> None:
        """The rows that fill the screen are made at once, the others a few at a time while the app is idle, so a
        click or the dictation key never waits for the whole list."""
        self._more.stop()
        clear_layout(self.list_layout)
        self._pending, self._group_day, self._group = list(rows), None, None
        if not rows:
            self.list_layout.addWidget(label(
                "No dictation matches your search." if query else
                "Nothing yet. Put your cursor in any text box, hold your shortcut, and say something.",
                "empty", wrap=True))
            return
        self._add_rows(FIRST)

    def _add_rows(self, count: int = BATCH) -> None:
        batch, self._pending = self._pending[:count], self._pending[count:]
        for r in batch:
            date = dt.datetime.fromisoformat(r["ts"]).date()
            if date != self._group_day:
                self._group_day = date
                self.list_layout.addSpacing(6)
                self.list_layout.addWidget(label(day_title(date, self._day), "sectionLabel"))
                self._group = QVBoxLayout()
                self._group.setContentsMargins(0, 2, 0, 2)
                self._group.setSpacing(0)
                self.list_layout.addWidget(card(self._group, "listCard"))
            line = divider() if self._group.count() else None
            if line is not None:
                self._group.addWidget(line)
            row = HistoryRow(r, self._delete)
            row.line = line
            self._group.addWidget(row)
        if self._pending:
            self._more.start()

    def _delete(self, row_id: int) -> None:
        """Take out just that row; the list is only made again when its whole day is gone."""
        self.history.delete(row_id)
        row = next((w for w in self.list_box.findChildren(HistoryRow)
                    if w.record["id"] == row_id and not w.isHidden()), None)
        alone = row is None or len([w for w in row.parentWidget().findChildren(HistoryRow) if not w.isHidden()]) < 2
        if alone:
            self.refresh()
            return
        card_layout = row.parentWidget().layout()
        line = row.line
        if line is None:                        # the first of its day: the next row loses its line instead
            following = card_layout.itemAt(card_layout.indexOf(row) + 1)
            line = following.widget() if following is not None else None
            after = card_layout.itemAt(card_layout.indexOf(row) + 2)
            if after is not None and isinstance(after.widget(), HistoryRow):
                after.widget().line = None
        for widget in (row, line):
            if widget is not None:
                card_layout.removeWidget(widget)
                widget.hide()
                widget.deleteLater()
        self._update_stats()

    def showEvent(self, event) -> None:
        if self.stale:
            self.refresh()
        else:
            self.update_header()
        super().showEvent(event)
