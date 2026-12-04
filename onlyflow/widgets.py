"""Small building blocks shared by every screen: labels, buttons, cards, the switch, setting rows, pages, tabs and
the editable lists (dictionary, replacements, snippets, custom commands)."""

from contextlib import contextmanager

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, Property, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from . import theme

# Icons of Windows' icon font used across the app (see theme.glyph_icon)
ICONS = {"home": "", "insights": "", "dictionary": "", "snippets": "", "style": "",
         "recordings": "", "settings": "", "help": "", "search": "", "copy": "",
         "original": "", "delete": "", "done": "", "general": "", "commands": "",
         "recorder": "", "keys": "", "system": "", "mcp": "", "open": ""}


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def plain_label(text: str, name: str = "", wrap: bool | None = True) -> QLabel:
    """For the user's own words: never read as HTML, so "<b>" stays "<b>". wrap=None: only long or multi-line text
    wraps (a wrapped label is measured again on every layout, which adds up in a long list)."""
    if wrap is None:
        wrap = len(text) > 60 or "\n" in text
    lbl = label(text, name, wrap)
    lbl.setTextFormat(Qt.PlainText)
    return lbl


def button(text: str, name: str = "ghost", slot=None) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName(name)
    btn.setCursor(Qt.PointingHandCursor)
    if slot:
        btn.clicked.connect(slot)
    return btn


def icon_button(icon: str, tip: str, slot=None) -> QPushButton:
    btn = button("", "iconOnly", slot)
    btn.setIcon(theme.glyph_icon(ICONS[icon], 16))
    btn.setIconSize(QSize(16, 16))
    btn.setToolTip(tip)
    btn.setAccessibleName(tip)
    return btn


def nav_button(text: str, icon: str, slot=None) -> QPushButton:
    btn = button("  " + text, "navButton", slot)
    btn.setCheckable(True)
    btn.setIcon(theme.glyph_icon(ICONS[icon], 17, theme.TEXT_2, theme.TEXT))
    btn.setIconSize(QSize(17, 17))
    return btn


def card(layout=None, name: str = "card") -> QFrame:
    frame = QFrame()
    frame.setObjectName(name)
    if layout is not None:
        frame.setLayout(layout)
    return frame


def divider(inset: int = 18) -> QWidget:
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(inset, 0, inset, 0)
    line = QFrame()
    line.setObjectName("divider")
    line.setFixedHeight(1)
    lay.addWidget(line)
    return box


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()               # gone at once; deleteLater only removes it on the next turn
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())


@contextmanager
def rebuilding(widget: QWidget):
    """Fill `widget` while it is hidden. Adding rows to a list that is on screen lays the whole page out again for
    every row: 88 replacements took 3 seconds that way, and a fraction of that hidden."""
    shown = not widget.isHidden()
    widget.hide()
    try:
        yield
    finally:
        if shown:
            widget.show()


class ClickableLabel(QLabel):
    clicked = Signal()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class Toggle(QAbstractButton):
    """A switch with an eased knob."""

    W, H = 40, 23

    def __init__(self, checked: bool = False) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(self.W, self.H)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob", self, duration=160, easingCurve=QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(0.0 if on else 1.0)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def get_knob(self) -> float:
        return self._pos

    def set_knob(self, v: float) -> None:
        self._pos = v
        self.update()

    knob = Property(float, get_knob, set_knob)

    def sync(self, on: bool) -> None:
        """Show a value that was changed elsewhere, without acting as if it had been clicked."""
        blocked = self.blockSignals(True)
        self._anim.stop()
        self.setChecked(on)
        self.blockSignals(blocked)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.4)
        running = self._anim.state() == QPropertyAnimation.Running
        t = self._pos if running else float(self.isChecked())
        off, on = QColor("#D5D0C4"), QColor(theme.INK)
        track = QColor(int(off.red() + (on.red() - off.red()) * t), int(off.green() + (on.green() - off.green()) * t),
                       int(off.blue() + (on.blue() - off.blue()) * t))
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 0, self.W, self.H), self.H / 2, self.H / 2)
        p.setBrush(QColor("white"))
        knob = self.H - 6
        p.drawEllipse(QRectF(3 + t * (self.W - knob - 6), 3, knob, knob))


def setting_row(title: str, desc: str, control: QWidget) -> QWidget:
    row = QWidget()
    lay = QHBoxLayout(row)
    lay.setContentsMargins(18, 14, 18, 14)
    lay.setSpacing(16)
    text = QVBoxLayout()
    text.setSpacing(3)
    text.addWidget(label(title, "groupTitle", wrap=True))
    if desc:
        text.addWidget(label(desc, "rowMeta", wrap=True))
    lay.addLayout(text, 1)
    lay.addWidget(control, 0, Qt.AlignVCenter)
    return row


def stack_card(rows: list[QWidget], name: str = "card") -> QFrame:
    lay = QVBoxLayout()
    lay.setContentsMargins(0, 2, 0, 2)
    lay.setSpacing(0)
    for i, r in enumerate(rows):
        if i:
            lay.addWidget(divider())
        lay.addWidget(r)
    return card(lay, name)


class Page(QScrollArea):
    """A scrolling page: serif title, subtitle, then whatever is added to .body, in a centred column."""

    def __init__(self, title: str, subtitle: str = "", width: int = 880) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        outer = QHBoxLayout(inner)
        outer.setContentsMargins(36, 30, 36, 34)
        column = QWidget()
        column.setMaximumWidth(width)
        self.body = QVBoxLayout(column)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(14)
        self.title_label = label(title, "pageTitle")
        self.body.addWidget(self.title_label)
        self.subtitle_label = label(subtitle, "pageSubtitle", wrap=True)
        self.subtitle_label.setVisible(bool(subtitle))
        self.body.addWidget(self.subtitle_label)
        self.body.addSpacing(6)
        outer.addStretch(1)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        self.setWidget(inner)

    def finish(self) -> None:
        self.body.addStretch(1)


class Tabs(QWidget):
    """Underlined tabs over a stack. `changed` carries the index."""

    changed = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        head = QVBoxLayout()
        head.setSpacing(0)
        self._bar = QHBoxLayout()
        self._bar.setSpacing(0)
        self._bar.addStretch(1)
        head.addLayout(self._bar)
        line = QFrame()
        line.setObjectName("divider")
        line.setFixedHeight(1)
        head.addWidget(line)
        lay.addLayout(head)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack)
        self.group = QButtonGroup(self)
        self.buttons: list[QPushButton] = []

    def add(self, title: str, page: QWidget) -> None:
        index = len(self.buttons)
        btn = button(title, "tabButton", lambda _=False, i=index: self.select(i))
        btn.setCheckable(True)
        self.group.addButton(btn)
        self.buttons.append(btn)
        self._bar.insertWidget(self._bar.count() - 1, btn)
        self.stack.addWidget(page)
        if index == 0:
            btn.setChecked(True)
        self._fit()

    def select(self, index: int) -> None:
        self.buttons[index].setChecked(True)
        self.stack.setCurrentIndex(index)
        self._fit()
        self.changed.emit(index)

    def _fit(self) -> None:
        """The stack takes the height of the page shown, not of the tallest one."""
        for i in range(self.stack.count()):
            page = self.stack.widget(i)
            policy = page.sizePolicy()
            policy.setVerticalPolicy(policy.Policy.Preferred if i == self.stack.currentIndex() else policy.Policy.Ignored)
            page.setSizePolicy(policy)
        self.stack.adjustSize()


def column(*widgets: QWidget, spacing: int = 12) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for w in widgets:
        lay.addWidget(w)
    lay.addStretch(1)
    return box


def search_box(placeholder: str) -> QLineEdit:
    box = QLineEdit()
    box.setPlaceholderText(placeholder)
    box.setClearButtonEnabled(True)
    box.addAction(theme.glyph_icon(ICONS["search"], 14, theme.TEXT_3), QLineEdit.LeadingPosition)
    return box


class ListEditor(QWidget):
    """An input row on top and removable entries below.

    `get` returns the saved list and `save` stores a new one. Every add or remove starts from the saved list as it is
    now, so something saved meanwhile (a word OnlyFlow just learned) is never overwritten by an older copy.
    """

    changed = Signal()

    def __init__(self, fields: list[tuple[str, str]], render, get, save, multiline_last: bool = False,
                 search: str = "", text_of=None) -> None:
        super().__init__()
        self.render, self._get, self._save = render, get, save
        self._text_of = text_of or (lambda item: item if isinstance(item, str) else " ".join(map(str, item.values())))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.inputs = []
        for i, (_key, placeholder) in enumerate(fields):
            if multiline_last and i == len(fields) - 1:
                edit = QPlainTextEdit()
                edit.setPlaceholderText(placeholder)
                edit.setFixedHeight(74)
                edit.setTabChangesFocus(True)
            else:
                edit = QLineEdit()
                edit.setPlaceholderText(placeholder)
                edit.returnPressed.connect(self._add)
            self.inputs.append(edit)
            row.addWidget(edit, 1)
        self.keys = [k for k, _ in fields]
        self.add_button = button("Add new", "primary", self._add)
        row.addWidget(self.add_button, 0, Qt.AlignTop)
        lay.addLayout(row)
        self.search = None
        if search:
            self.search = search_box(search)
            self.search.textChanged.connect(lambda _t: self.rebuild())
            lay.addWidget(self.search)
        self.list_layout = QVBoxLayout()
        self.list_layout.setContentsMargins(0, 2, 0, 2)
        self.list_layout.setSpacing(0)
        self.list_card = card(self.list_layout, "listCard")
        lay.addWidget(self.list_card)
        self._shown: str | None = None            # what the rows on screen were built from
        self._rows: dict = {}                     # entry -> its row, kept so only changed rows are made again
        self.rebuild()

    @property
    def items(self) -> list:
        return list(self._get())

    def _value(self, edit) -> str:
        return (edit.toPlainText() if isinstance(edit, QPlainTextEdit) else edit.text()).strip()

    def _add(self) -> None:
        values = [self._value(e) for e in self.inputs]
        if not all(values):
            self.inputs[next(i for i, v in enumerate(values) if not v)].setFocus()      # show what is missing
            return
        items = self.items
        items.append(values[0] if len(values) == 1 else dict(zip(self.keys, values)))
        for e in self.inputs:
            e.clear()
        self.inputs[0].setFocus()
        self._store(items)

    def _remove(self, item) -> None:
        items = self.items
        for same in (lambda other: other is item, lambda other: other == item):
            index = next((i for i, other in enumerate(items) if same(other)), None)
            if index is not None:
                del items[index]
                break
        self._store(items)

    def _store(self, items: list) -> None:
        self._save(items)
        self.changed.emit()
        self.rebuild()

    def rebuild(self) -> None:
        """Show the saved list. Nothing is done when the rows on screen are already right, so opening a page or a
        tab costs nothing."""
        items = self.items
        query = self.search.text().strip().lower() if self.search else ""
        if query:
            items = [item for item in items if query in self._text_of(item).lower()]
        # the objects too, not only their text: Remove must act on the entry that is saved now
        state = repr((query, items, [id(item) for item in items]))
        if state == self._shown:
            return
        self._shown = state
        with rebuilding(self.list_card):
            self._fill(items, query)

    def _fill(self, items: list, query: str) -> None:
        old, self._rows = self._rows, {}
        keys = [(id(item), repr(item)) for item in items]
        keep = {id(old[key]) for key in keys if key in old}
        while self.list_layout.count():
            widget = self.list_layout.takeAt(0).widget()
            if widget is not None and id(widget) not in keep:
                widget.hide()
                widget.deleteLater()
        if not items:
            self.list_layout.addWidget(label("No matches." if query else "Nothing here yet.", "empty"))
            return
        for i, (key, item) in enumerate(zip(keys, items)):
            row = old.get(key) if key not in self._rows else None
            if row is None:
                row = self._row(item)
            row.line.setVisible(i > 0)
            self._rows[key] = row
            self.list_layout.addWidget(row)

    def _row(self, item) -> QWidget:
        row = QWidget()
        outer = QVBoxLayout(row)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        row.line = divider()
        outer.addWidget(row.line)
        lay = QHBoxLayout()
        lay.setContentsMargins(18, 9, 10, 9)
        lay.addWidget(self.render(item), 1)
        lay.addWidget(button("Remove", "small", lambda _=False, it=item: self._remove(it)), 0, Qt.AlignVCenter)
        outer.addLayout(lay)
        return row

    def showEvent(self, event) -> None:
        self.rebuild()
        super().showEvent(event)
