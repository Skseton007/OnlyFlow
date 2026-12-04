"""The Shortcuts dialog: change push-to-talk and hands-free keys at any time."""

import copy

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from . import theme
from .config import DEFAULTS
from .hotkey import (ACTION_DEFAULTS, ACTION_TITLES, check_action, check_hands_free, check_push_to_talk,
                     hands_free_list, is_typing_key, label as keys_label, sort_keys)
from .widgets import Toggle

DIALOG_STYLE = f"""
#shortcutCard {{ background: {theme.CARD}; border-radius: 14px; }}
#keyBox {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER}; border-radius: 10px; }}
#keyBox[capturing="true"] {{ border: 2px solid {theme.ACCENT}; background: {theme.ACCENT_SOFT}; }}
#keyChip {{ background: {theme.PAPER}; border: 1px solid {theme.BORDER}; border-bottom: 2px solid #D5D0C4;
            border-radius: 6px; padding: 3px 9px; font-size: 13px; font-weight: 600; }}
#iconButton {{ background: transparent; border: none; border-radius: 6px; padding: 4px 6px; font-size: 14px;
               color: {theme.TEXT_2}; }}
#iconButton:hover {{ background: {theme.CARD}; color: {theme.TEXT}; }}
#addButton {{ background: {theme.SURFACE}; border: 1px dashed {theme.TEXT_3}; border-radius: 10px;
              padding: 9px 12px; color: {theme.TEXT_2}; font-size: 13px; text-align: left; }}
#addButton:hover {{ border-color: {theme.ACCENT}; color: {theme.ACCENT}; }}
#hint {{ color: {theme.TEXT_3}; font-size: 12px; }}
#error {{ color: {theme.DANGER}; font-size: 12px; }}
#dialogTitle {{ font-family: "{theme.FONT_SERIF}", "Georgia"; font-size: 25px; }}
"""


def _clear(layout) -> None:
    """Remove widgets right away (hidden first, so they don't linger on screen until deleted)."""
    while layout.count():
        widget = layout.takeAt(0).widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()


def chips(names: list[str], prefix: str = "") -> QWidget:
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(6)
    if prefix:
        p = QLabel(prefix)
        p.setObjectName("hint")
        lay.addWidget(p)
    for part in keys_label(names).split(" + "):
        c = QLabel(part)
        c.setObjectName("keyChip")
        lay.addWidget(c)
    lay.addStretch(1)
    return box


class KeyBox(QFrame):
    """Shows a shortcut's keys with edit (and optional delete) buttons; captures new keys on edit."""

    edit_requested = Signal()
    delete_requested = Signal()

    def __init__(self, deletable: bool = False) -> None:
        super().__init__()
        self.setObjectName("keyBox")
        self.setMinimumWidth(250)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 6, 7)
        self.content = QHBoxLayout()
        lay.addLayout(self.content, 1)
        edit = QPushButton("✎")
        edit.setObjectName("iconButton")
        edit.setToolTip("Change")
        edit.setCursor(Qt.PointingHandCursor)
        edit.clicked.connect(self.edit_requested)
        lay.addWidget(edit)
        if deletable:
            trash = QPushButton("🗑")
            trash.setObjectName("iconButton")
            trash.setToolTip("Remove")
            trash.setCursor(Qt.PointingHandCursor)
            trash.clicked.connect(self.delete_requested)
            lay.addWidget(trash)

    def _replace(self, widget: QWidget) -> None:
        _clear(self.content)
        self.content.addWidget(widget)

    def show_keys(self, names: list[str]) -> None:
        self.setProperty("capturing", False)
        self._repolish()
        self._replace(chips(names))

    def show_capturing(self) -> None:
        self.setProperty("capturing", True)
        self._repolish()
        hint = QLabel("Press the keys now…  (Esc to cancel)")
        hint.setStyleSheet(f"color: {theme.ACCENT}; font-weight: 600; background: transparent;")
        self._replace(hint)

    def _repolish(self) -> None:
        self.style().unpolish(self)
        self.style().polish(self)


class ShortcutCard(QFrame):
    def __init__(self, title: str, description: str) -> None:
        super().__init__()
        self.setObjectName("shortcutCard")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 18, 18, 18)
        lay.setSpacing(18)
        text = QVBoxLayout()
        text.setSpacing(4)
        t = QLabel(title)
        t.setStyleSheet("font-size: 14.5px; font-weight: 600; background: transparent;")
        d = QLabel(description)
        d.setObjectName("hint")
        d.setWordWrap(True)
        text.addWidget(t)
        text.addWidget(d)
        text.addStretch(1)
        lay.addLayout(text, 1)
        self.right = QVBoxLayout()
        self.right.setSpacing(8)
        lay.addLayout(self.right)
        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        self.error.hide()


class ShortcutsDialog(QDialog):
    _captured = Signal(object)

    def __init__(self, settings, listener, parent=None) -> None:
        super().__init__(parent)
        self.settings, self.listener = settings, listener
        self.value = {**ACTION_DEFAULTS, **copy.deepcopy(settings["shortcuts"])}
        self.value["hands_free"] = hands_free_list(self.value.get("hands_free"))
        self.value["push_to_talk_more"] = hands_free_list(self.value.get("push_to_talk_more"))
        self._target = None
        self.setWindowTitle("Shortcuts")
        self.setModal(True)
        self.setMinimumWidth(780)
        self.setStyleSheet(DIALOG_STYLE)
        self._captured.connect(self._on_captured)

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(14)
        title = QLabel("Shortcuts")
        title.setObjectName("dialogTitle")
        root.addWidget(title)
        sub = QLabel("Choose your preferred shortcuts for using OnlyFlow. Changes apply as soon as you press Done.")
        sub.setObjectName("pageSubtitle")
        sub.setWordWrap(True)
        root.addWidget(sub)
        root.addSpacing(4)

        # The cards scroll, so the dialog also fits a small screen
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; } QScrollArea > QWidget > QWidget "
                             "{ background: transparent; }")
        inner = QWidget()
        cards = QVBoxLayout(inner)
        cards.setContentsMargins(0, 0, 8, 0)
        cards.setSpacing(14)
        scroll.setWidget(inner)
        root.addWidget(scroll, 1)
        self.setMinimumHeight(560)

        # Push to talk
        self.ptt_card = ShortcutCard("Push to talk", "Hold to say something short. Release to insert the text.")
        self.ptt_box = KeyBox()
        self.ptt_box.edit_requested.connect(lambda: self._start_capture("ptt"))
        self.ptt_card.right.addWidget(self.ptt_box)
        self.ptt_list = QVBoxLayout()   # more push-to-talk shortcuts that do the same thing
        self.ptt_list.setSpacing(8)
        self.ptt_card.right.addLayout(self.ptt_list)
        self.ptt_add = QPushButton("+  Add a push-to-talk shortcut")
        self.ptt_add.setObjectName("addButton")
        self.ptt_add.setCursor(Qt.PointingHandCursor)
        self.ptt_add.clicked.connect(lambda: self._start_capture("ptt+"))
        self.ptt_card.right.addWidget(self.ptt_add)
        self.ptt_card.right.addWidget(self.ptt_card.error)
        cards.addWidget(self.ptt_card)

        # Hands-free
        self.hf_card = ShortcutCard("Hands-free mode", "Dictate without holding a key: press to start, press "
                                    "again to stop. Esc cancels.")
        double_row = QFrame()
        double_row.setObjectName("keyBox")
        dl = QHBoxLayout(double_row)
        dl.setContentsMargins(10, 7, 10, 7)
        self.double_label = QHBoxLayout()
        dl.addLayout(self.double_label, 1)
        self.double_state = QLabel("")
        self.double_state.setObjectName("hint")
        dl.addWidget(self.double_state)
        self.double_toggle = Toggle(bool(self.value.get("double_tap")))
        self.double_toggle.toggled.connect(self._set_double_tap)
        dl.addWidget(self.double_toggle)
        self.hf_card.right.addWidget(double_row)
        self.hf_list = QVBoxLayout()   # one box per hands-free shortcut: add as many as you like
        self.hf_list.setSpacing(8)
        self.hf_card.right.addLayout(self.hf_list)
        self.hf_add = QPushButton("+  Add a hands-free shortcut")
        self.hf_add.setObjectName("addButton")
        self.hf_add.setCursor(Qt.PointingHandCursor)
        self.hf_add.clicked.connect(lambda: self._start_capture("hf"))
        self.hf_card.right.addWidget(self.hf_add)
        self.hf_card.right.addWidget(self.hf_card.error)
        self.typing_hint = QLabel("")
        self.typing_hint.setObjectName("hint")
        self.typing_hint.setWordWrap(True)
        self.hf_card.right.addWidget(self.typing_hint)
        cards.addWidget(self.hf_card)

        # One-shot shortcuts: copy the last dictation, open the app
        self.action_cards: dict[str, tuple] = {}
        for name, description in (("copy_last", "Pastes your last dictation where the cursor is (replacing any "
                                                "selected text) and keeps it on the clipboard."),
                                  ("open_app", "Brings the OnlyFlow window to the front, from any app."),
                                  ("record_toggle", "Starts recording a class, call or video (the laptop's sound "
                                                    "and/or your microphone). Press again to stop and get the "
                                                    "summary.")):
            card = ShortcutCard(ACTION_TITLES[name], description)
            box = KeyBox(deletable=True)
            box.edit_requested.connect(lambda n=name: self._start_capture(n))
            box.delete_requested.connect(lambda n=name: self._clear_action(n))
            add = QPushButton("+  Set a shortcut")
            add.setObjectName("addButton")
            add.setCursor(Qt.PointingHandCursor)
            add.clicked.connect(lambda _=False, n=name: self._start_capture(n))
            card.right.addWidget(box)
            card.right.addWidget(add)
            card.right.addWidget(card.error)
            cards.addWidget(card)
            self.action_cards[name] = (card, box, add)
        cards.addStretch(1)

        tip = QLabel("Tips: a modifier like Alt or Right Ctrl is the most comfortable push-to-talk key. "
                     "With Tab, a quick tap still types a Tab. Alt or Win on its own won't open the menu "
                     "bar or Start menu while it's your shortcut.")
        tip.setObjectName("hint")
        tip.setWordWrap(True)
        root.addWidget(tip)

        footer = QHBoxLayout()
        reset = QPushButton("Reset to default")
        reset.setObjectName("ghost")
        reset.setCursor(Qt.PointingHandCursor)
        reset.clicked.connect(self._reset)
        footer.addWidget(reset)
        footer.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("ghost")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(self._cancel)
        footer.addWidget(cancel)
        done = QPushButton("Done")
        done.setObjectName("primary")
        done.setCursor(Qt.PointingHandCursor)
        done.clicked.connect(self.accept)
        footer.addWidget(done)
        root.addLayout(footer)
        self._render()

    # -- state -> widgets -----------------------------------------------------------------

    def _render(self) -> None:
        ptt = self.value["push_to_talk"]
        self.ptt_box.show_keys(ptt)
        _clear(self.double_label)
        self.double_label.addWidget(chips(ptt, prefix="Double tap"))
        on = bool(self.value.get("double_tap"))
        self.double_state.setText("On" if on else "Off")
        _clear(self.ptt_list)
        for i, keys in enumerate(self.value["push_to_talk_more"]):
            box = KeyBox(deletable=True)
            box.edit_requested.connect(lambda i=i: self._start_capture(f"ptt+:{i}"))
            box.delete_requested.connect(lambda i=i: self._delete_more_ptt(i))
            box.show_keys(keys)
            self.ptt_list.addWidget(box)
        self.ptt_add.show()
        _clear(self.hf_list)
        for i, keys in enumerate(self.value["hands_free"]):
            box = KeyBox(deletable=True)
            box.edit_requested.connect(lambda i=i: self._start_capture(f"hf:{i}"))
            box.delete_requested.connect(lambda i=i: self._delete_hands_free(i))
            box.show_keys(keys)
            self.hf_list.addWidget(box)
        self.hf_add.show()
        for name, (card, box, add) in self.action_cards.items():
            keys = self.value.get(name) or []
            box.setVisible(bool(keys))
            add.setVisible(not keys)
            if keys:
                box.show_keys(keys)
        single_typing_key = is_typing_key(ptt)
        self.typing_hint.setText(
            f"With double tap on, a single {keys_label(ptt)} press types a moment later, while OnlyFlow waits "
            "to see if a second tap follows." if self.value.get("double_tap") and single_typing_key else "")
        self.typing_hint.setVisible(bool(self.typing_hint.text()))

    # -- capture ----------------------------------------------------------------------------

    def _start_capture(self, target: str) -> None:
        self._target = target
        if target in self.action_cards:
            _card, box, add = self.action_cards[target]
            box.show()
            add.hide()
            box.show_capturing()
        elif target == "ptt":
            self.ptt_box.show_capturing()
        elif target == "ptt+":
            box = KeyBox(deletable=True)
            box.show_capturing()
            self.ptt_list.addWidget(box)
            self.ptt_add.hide()
        elif target.startswith("ptt+:"):
            self.ptt_list.itemAt(int(target.split(":")[1])).widget().show_capturing()
        elif target == "hf":   # a new hands-free shortcut: its box appears while the keys are pressed
            box = KeyBox(deletable=True)
            box.show_capturing()
            self.hf_list.addWidget(box)
            self.hf_add.hide()
        else:                  # "hf:<index>": change an existing one
            self.hf_list.itemAt(int(target.split(":")[1])).widget().show_capturing()
        for card in (self.ptt_card, self.hf_card, *(c for c, _b, _a in self.action_cards.values())):
            card.error.hide()
        self.listener.capture(self._captured.emit)

    def _on_captured(self, names) -> None:
        target, self._target = self._target, None
        if names:
            names = sort_keys(names)
            if target in self.action_cards:
                taken = {ACTION_TITLES[n]: self.value.get(n) or [] for n in self.action_cards if n != target}
                for n, keys in enumerate(self.value["hands_free"], 1):
                    taken[f"hands-free {n}"] = keys
                taken["push to talk"] = self.value["push_to_talk"]
                for n, keys in enumerate(self.value["push_to_talk_more"], 2):
                    taken[f"push to talk {n}"] = keys
                problem = check_action(names, taken, self.value["push_to_talk"])
                card, key = self.action_cards[target][0], target
            elif target.startswith("ptt"):
                index = int(target.split(":")[1]) if ":" in target else None
                problem = check_push_to_talk(names)
                all_ptt = [sort_keys(self.value["push_to_talk"])]
                all_ptt += [sort_keys(k) for k in self.value["push_to_talk_more"]]
                mine = all_ptt[0] if target == "ptt" else all_ptt[index + 1] if index is not None else None
                if problem is None and names in [sort_keys(k) for k in self.value["hands_free"]]:
                    problem = "That's one of your hands-free shortcuts."
                if problem is None and names != mine and names in all_ptt:
                    problem = "That's already a push-to-talk shortcut."
                if problem is None and any(sort_keys(self.value.get(n) or []) == names for n in self.action_cards):
                    problem = "That's already used by another shortcut."
                card, key = self.ptt_card, "push_to_talk"
                if target != "ptt" and not problem:
                    if index is None:
                        self.value["push_to_talk_more"].append(names)
                    else:
                        self.value["push_to_talk_more"][index] = names
                    self._render()
                    return
            else:
                index = int(target.split(":")[1]) if ":" in target else None
                others = [sort_keys(k) for i, k in enumerate(self.value["hands_free"]) if i != index]
                problem = check_hands_free(names, self.value["push_to_talk"])
                if problem is None and names in [sort_keys(k) for k in self.value["push_to_talk_more"]]:
                    problem = "That's already a push-to-talk shortcut."
                if problem is None and names in others:
                    problem = "That's already one of your hands-free shortcuts."
                if problem is None and any(sort_keys(self.value.get(n) or []) == names for n in self.action_cards):
                    problem = "That's already used by another shortcut."
                card, key = self.hf_card, None
            if problem:
                card.error.setText(f"{keys_label(names)}: {problem}")
                card.error.show()
            elif key is not None:
                self.value[key] = names
            elif index is None:
                self.value["hands_free"].append(names)
            else:
                self.value["hands_free"][index] = names
        self._render()

    def _set_double_tap(self, on: bool) -> None:
        self.value["double_tap"] = on
        self._render()

    def _clear_action(self, name: str) -> None:
        self.value[name] = []
        self._render()

    def _delete_more_ptt(self, index: int) -> None:
        del self.value["push_to_talk_more"][index]
        self._render()

    def _delete_hands_free(self, index: int) -> None:
        del self.value["hands_free"][index]
        self._render()

    def _reset(self) -> None:
        self.value = {**ACTION_DEFAULTS, **copy.deepcopy(DEFAULTS["shortcuts"])}
        self.double_toggle.setChecked(self.value["double_tap"])
        self._render()

    # -- close ------------------------------------------------------------------------------

    def _cancel(self) -> None:
        self._cancelled = True
        self.reject()

    def done(self, result: int) -> None:  # called by accept() and reject()
        if result != QDialog.Accepted and not getattr(self, "_cancelled", False):
            result = QDialog.Accepted        # closed with X or Esc: keep what was changed
        self.listener.cancel_capture()
        if result == QDialog.Accepted:
            self.settings["shortcuts"] = self.value
        super().done(result)


def describe(shortcuts: dict) -> str:
    """One-line summary for the Settings row, e.g. "Hold Alt and speak · double-tap for hands-free"."""
    holds = [keys_label(shortcuts["push_to_talk"])]
    holds += [keys_label(k) for k in hands_free_list(shortcuts.get("push_to_talk_more"))]
    parts = ["Hold " + " or ".join(holds) + " and speak"]
    if shortcuts.get("double_tap"):
        parts.append("double-tap for hands-free")
    for keys in hands_free_list(shortcuts.get("hands_free")):
        parts.append(f"{keys_label(keys)} for hands-free")
    return " · ".join(parts)
