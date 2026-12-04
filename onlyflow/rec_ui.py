"""Screens for recording mode and API keys: the Recordings page, one recording's window, the on-screen
recording indicator, and the API-key list shown in Settings."""

import ctypes
import threading
import time
from ctypes import wintypes

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from . import cloudstt, llm, paste, recsession, theme
from .hotkey import label as keys_label
from .widgets import Toggle, divider


def _button(text: str, name: str = "ghost", slot=None) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName(name)
    btn.setCursor(Qt.PointingHandCursor)
    if slot:
        btn.clicked.connect(slot)
    return btn


def _label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def _live(controller) -> bool:
    """Is a recording running right now? (State signals also arrive for other, older recordings: renamed, deleted,
    summarized again. Those must not change the buttons or the indicator of the running one.)"""
    rec = getattr(controller, "rec", None)
    return rec is not None and rec.running


# -- on-screen indicator ----------------------------------------------------------------------------------

class RecIndicator(QWidget):
    """A tiny, faint always-on-top "12:34" in the bottom-left corner of the screen while a recording runs. It never takes focus
    and clicks pass through it. Modes: "full" (dot + REC + timer), "timer" (timer only), "hidden"."""

    def __init__(self, controller, settings) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.controller, self.settings = controller, settings
        self._font = QFont(theme.FONT_UI, 8)
        self._font.setWeight(QFont.DemiBold)
        self._timer = QTimer(self, interval=500)
        self._timer.timeout.connect(self._tick)
        controller.recording_changed.connect(self._on_state)

    def _on_state(self, state: str, _rec_id: int) -> None:
        if state == "recording" or _live(self.controller):
            self._timer.start()
            self._tick()
        else:
            self._timer.stop()
            self.hide()

    def _tick(self) -> None:
        rec = self.controller.rec
        mode = self.settings["recording_indicator"]
        if rec is None or not rec.running or mode == "hidden":
            self.hide()
            return
        text_w = QFontMetrics(self._font).horizontalAdvance(recsession.stamp(rec.elapsed))
        self.setFixedSize(text_w + (16 if mode == "timer" else 56), 20)
        geo = (QGuiApplication.primaryScreen()).availableGeometry()
        # small and faint in the bottom-left corner, out of the way of what is being watched
        self.move(geo.left() + 10, geo.bottom() - self.height() - 10)
        if not self.isVisible():
            self.show()
        try:   # stay above full-screen windows without taking focus
            ctypes.windll.user32.SetWindowPos(wintypes.HWND(int(self.winId())), wintypes.HWND(-1), 0, 0, 0, 0,
                                              0x0001 | 0x0002 | 0x0010)
        except Exception:
            pass
        self.update()

    def paintEvent(self, _event) -> None:
        rec = self.controller.rec
        if rec is None:
            return
        mode = self.settings["recording_indicator"]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        body = QColor(theme.INK)
        body.setAlphaF(0.28)                 # faint: just visible, never in the way
        text = QColor("white")
        text.setAlphaF(0.6)
        p.setPen(Qt.NoPen)
        p.setBrush(body)
        p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 10, 10)
        p.setFont(self._font)
        x = 8
        if mode != "timer":
            blink = int(time.monotonic() * 2) % 2 == 0
            dot = QColor("#ff4d4f") if blink else QColor("#8a2a2c")
            dot.setAlphaF(0.7)
            p.setBrush(dot)
            p.drawEllipse(QRectF(x, 7, 6, 6))
            p.setPen(text)
            p.drawText(QRectF(x + 10, 0, 30, self.height()), Qt.AlignVCenter | Qt.AlignLeft, "REC")
            x += 40
        p.setPen(text)
        p.drawText(QRectF(x, 0, self.width() - x - 4, self.height()), Qt.AlignVCenter | Qt.AlignLeft,
                   recsession.stamp(rec.elapsed))


# -- one recording ----------------------------------------------------------------------------------------

class RecordingDialog(QDialog):
    """Title (editable), summary, clean text, what was fixed and the full transcript of one saved recording."""

    def __init__(self, controller, rec_id: int, parent=None) -> None:
        super().__init__(parent)
        self.controller, self.store, self.rec_id = controller, controller.store, rec_id
        self.setWindowTitle("Recording")
        self.resize(760, 680)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(10)
        self.title = QLineEdit()
        self.title.setStyleSheet("font-size: 18px; font-weight: 600; padding: 6px 8px;")
        self.title.setToolTip("Click to rename")
        self.title.editingFinished.connect(self._rename)
        root.addWidget(self.title)
        self.meta = _label("", "rowMeta")
        root.addWidget(self.meta)
        self.tabs = QTabWidget()
        self.summary = QTextBrowser()
        self.clean = QPlainTextEdit()
        self.fixes = QTextBrowser()
        self.transcript = QPlainTextEdit()
        for box in (self.clean, self.transcript):
            box.setReadOnly(True)
        for name, box in (("Summary", self.summary), ("Clean text", self.clean), ("What was fixed", self.fixes),
                          ("Transcript", self.transcript)):
            self.tabs.addTab(box, name)
        root.addWidget(self.tabs, 1)
        row = QHBoxLayout()
        row.addWidget(_button("Copy summary", "primary", lambda: self._copy("summary")))
        row.addWidget(_button("Copy transcript", "ghost", lambda: self._copy("transcript")))
        row.addWidget(_button("Copy clean text", "ghost", lambda: self._copy("clean")))
        row.addWidget(_button("Save to file…", "ghost", self._save))
        row.addStretch(1)
        self.again = _button("Summarize again", "ghost", self._again)
        self.again.setToolTip("Writes the clean text and summary again with the model that is active now.")
        row.addWidget(self.again)
        row.addWidget(_button("Delete", "ghost", self._delete))
        root.addLayout(row)
        self.note = _label("", "rowMeta")
        root.addWidget(self.note)
        controller.recording_changed.connect(self._changed)
        self.reload()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            return          # Enter after renaming must not press "Copy summary"
        super().keyPressEvent(event)

    def reload(self) -> None:
        row = self.store.get(self.rec_id)
        if row is None:
            self.close()
            return
        self.row = row
        if not self.title.hasFocus():
            self.title.setText(row["title"])
        busy = {"recording": " · recording now…", "processing": " · writing the summary…",
                "failed": " · could not be finished"}.get(row["status"], "")
        self.meta.setText(f"{row['started'].replace('T', '  ')} · {recsession.stamp(row['seconds'])} · {row['sources']}"
                          f"{' · summary by ' + row['made_by'] if row['made_by'] else ''}{busy}")
        self.summary.setMarkdown(row["summary"] or "*The summary appears here when the recording is stopped.*")
        self.clean.setPlainText(row["clean"])
        self.fixes.setMarkdown(row["corrections"] or "*Nothing needed fixing, or the text was written in another "
                                                     "language than it was spoken in.*")
        self.transcript.setPlainText(row["transcript"])
        self.again.setEnabled(row["status"] == "ready" and bool(row["transcript"]))

    def _changed(self, _state: str, rec_id: int) -> None:
        if rec_id == self.rec_id:
            self.reload()

    def _rename(self) -> None:
        title = self.title.text().strip()
        if title and title != self.row["title"]:
            self.store.update(self.rec_id, title=title)
            self.controller.recording_changed.emit("renamed", self.rec_id)

    def _copy(self, key: str) -> None:
        text = self.row[key]
        if text:
            paste.copy_text(text.replace("**", "") if key == "summary" else text)
            self.note.setText({"summary": "Summary copied.", "transcript": "Transcript copied.",
                               "clean": "Clean text copied."}[key])

    def _save(self) -> None:
        safe = "".join(c for c in self.row["title"] if c not in '\\/:*?"<>|').strip() or "recording"
        path, _filter = QFileDialog.getSaveFileName(self, "Save recording", safe + ".md",
                                                    "Markdown (*.md);;Text (*.txt)")
        if path:
            recsession.save_export(self.row, path)
            self.note.setText(f"Saved to {path}")

    def _again(self) -> None:
        self.controller.resummarize(self.rec_id)

    def _delete(self) -> None:
        if QMessageBox.question(self, "Delete recording", "Delete this recording, its transcript and its summary? "
                                "This cannot be undone.") == QMessageBox.Yes:
            self.store.delete(self.rec_id)
            self.controller.recording_changed.emit("deleted", self.rec_id)
            self.close()


# -- Recordings page content --------------------------------------------------------------------------------

class RecordingsPanel(QWidget):
    """Start/stop, what to record, and the list of saved recordings. Placed inside a hub Page."""

    def __init__(self, controller, settings) -> None:
        super().__init__()
        self.controller, self.settings, self.store = controller, settings, controller.store
        self._dialogs: dict[int, RecordingDialog] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        top = QFrame()
        top.setObjectName("card")
        tl = QVBoxLayout(top)
        tl.setContentsMargins(18, 16, 18, 16)
        tl.setSpacing(10)
        row = QHBoxLayout()
        self.toggle = _button("Start recording", "primary", controller.toggle_recording)
        self.toggle.setMinimumWidth(170)
        row.addWidget(self.toggle)
        self.status = _label("", "rowMeta", wrap=True)
        row.addWidget(self.status, 1)
        tl.addLayout(row)
        src = QHBoxLayout()
        src.setSpacing(8)
        src.addWidget(_label("Record:", "rowText"))
        self.speaker, self.mic = Toggle(), Toggle()
        for box, name in ((self.speaker, "Laptop sound (class, call, video)"), (self.mic, "My microphone")):
            box.setAccessibleName(name)
            box.toggled.connect(self._sources_changed)
            src.addSpacing(8)
            src.addWidget(box)
            src.addWidget(_label(name, "rowText"))
        src.addStretch(1)
        tl.addLayout(src)
        self.hint = _label("", "rowMeta", wrap=True)
        tl.addWidget(self.hint)
        root.addWidget(top)

        root.addWidget(_label("SAVED RECORDINGS", "sectionLabel"))
        self.list_card = QFrame()
        self.list_card.setObjectName("listCard")
        self.list = QVBoxLayout(self.list_card)
        self.list.setContentsMargins(0, 4, 0, 4)
        self.list.setSpacing(0)
        root.addWidget(self.list_card)

        self._clock = QTimer(self, interval=1000)
        self._clock.timeout.connect(self._tick)
        controller.recording_changed.connect(self._on_state)
        controller.shortcuts_changed.connect(lambda _s: self._hint())
        self._load_sources()
        self._hint()
        self.refresh()

    def _load_sources(self) -> None:
        sources = self.settings["recording_sources"]
        for box, key in ((self.speaker, "speaker"), (self.mic, "mic")):
            box.sync(key in sources)

    def sync(self) -> None:
        """"What to record" can also be changed in Settings, and the shortcut in the Shortcuts window."""
        self._load_sources()
        self._hint()

    def showEvent(self, event) -> None:
        self.sync()
        super().showEvent(event)

    def _sources_changed(self) -> None:
        sources = [k for box, k in ((self.speaker, "speaker"), (self.mic, "mic")) if box.isChecked()]
        if not sources:                      # at least one: fall back to the laptop sound
            sources = ["speaker"]
            self._load_sources_later()
        self.settings["recording_sources"] = sources

    def _load_sources_later(self) -> None:
        QTimer.singleShot(0, lambda: (self.settings.__setitem__("recording_sources", ["speaker"]), self._load_sources()))

    def _hint(self) -> None:
        keys = self.settings["shortcuts"].get("record_toggle") or []
        shortcut = f"Shortcut: {keys_label(keys)} starts and stops it from any app. " if keys else ""
        self.hint.setText(shortcut + "It keeps recording until you stop it, then writes the bullet-point summary. "
                          "Change what is recorded here before you start; the microphone used is the one chosen in "
                          "Settings.")

    def _on_state(self, state: str, _rec_id: int) -> None:
        # "recording" arrives before controller.rec is set, so it is taken from the state itself
        recording = state == "recording" or _live(self.controller)
        self.toggle.setText("Stop recording" if recording else "Start recording")
        for box in (self.speaker, self.mic):
            box.setEnabled(not recording)
        if recording:
            self._clock.start()
        else:
            self._clock.stop()
            self.status.setText({"processing": "Stopped. Writing the transcript and the summary…",
                                 "ready": "The summary is ready: open the recording below.",
                                 "failed": "That recording could not be finished."}.get(state, ""))
        self.refresh()

    def _tick(self) -> None:
        rec = self.controller.rec
        if rec is not None and rec.running:
            self.status.setText(f"Recording…  {recsession.stamp(rec.elapsed)}")

    def refresh(self) -> None:
        while self.list.count():
            item = self.list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        rows = self.store.recent(100)
        if not rows:
            empty = _label("Nothing recorded yet. Press Start recording, or use the shortcut.", "rowMeta")
            empty.setContentsMargins(18, 16, 18, 16)
            self.list.addWidget(empty)
            return
        for i, row in enumerate(rows):
            if i:
                self.list.addWidget(divider())
            item = QWidget()
            lay = QHBoxLayout(item)
            lay.setContentsMargins(18, 12, 18, 12)
            text = QVBoxLayout()
            text.setSpacing(2)
            text.addWidget(_label(row["title"] or "Untitled recording", "rowText"))
            state = {"recording": "recording now", "processing": "writing the summary…", "failed": "not finished"}.get(
                row["status"], "")
            text.addWidget(_label(f"{row['started'][:16].replace('T', '  ')} · {recsession.stamp(row['seconds'])} · "
                                  f"{row['sources']}{' · ' + state if state else ''}", "rowMeta"))
            lay.addLayout(text, 1)
            lay.addWidget(_button("Open", "ghost", lambda _=False, r=row["id"]: self.open(r)))
            self.list.addWidget(item)

    def open(self, rec_id: int) -> None:
        dialog = self._dialogs.get(rec_id)
        if dialog is None or not dialog.isVisible():
            dialog = RecordingDialog(self.controller, rec_id, self.window())
            self._dialogs[rec_id] = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()


# -- API keys (Settings) ------------------------------------------------------------------------------------

class ApiKeysPanel(QWidget):
    """Up to 30 API keys: provider, model, key, on/off, in the order they are used."""

    _tested = Signal(int, str)
    _models = Signal(int, list, str)       # row, model names, problem (empty when it worked)

    def __init__(self, controller, settings, toggle_class) -> None:
        super().__init__()
        self.controller, self.settings, self._toggle_class = controller, settings, toggle_class
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 16)
        root.setSpacing(10)
        self.now = _label("", "rowText", wrap=True)
        root.addWidget(self.now)
        source_row = QHBoxLayout()
        source_row.addWidget(_label("Use:", "rowText"))
        self.source = QComboBox()
        for code, text in llm.AI_SOURCES.items():
            self.source.addItem(text, code)
        self.source.setCurrentIndex(max(0, self.source.findData(settings.get("ai_source", "auto"))))
        self.source.currentIndexChanged.connect(self._set_source)
        source_row.addWidget(self.source, 1)
        root.addLayout(source_row)
        stt_row = QHBoxLayout()
        stt_row.addWidget(_label("Voice to text online (Groq):", "rowText"))
        self.stt = QComboBox()
        for code, text in cloudstt.CLOUD_STT.items():
            self.stt.addItem(text, code)
        self.stt.setCurrentIndex(max(0, self.stt.findData(settings.get("cloud_stt", "cpu"))))
        self.stt.currentIndexChanged.connect(
            lambda _i: self.settings.__setitem__("cloud_stt", self.stt.currentData()))
        stt_row.addWidget(self.stt, 1)
        root.addLayout(stt_row)
        root.addWidget(_label("With a Groq key and internet, Whisper large-v3-turbo runs online in about a second and "
                              "no speech model is loaded on the GPU (the local one needs 15-50 s to load). This sends "
                              "your recording (not only the text) to Groq. With no internet, every Groq key failing, "
                              "or the switch on Local, the local model is used.",
                              "rowMeta", wrap=True))
        root.addWidget(_label("With no key, everything runs on the local model on this PC. Add a key and OnlyFlow "
                              "uses that provider for text cleanup, summaries and titles (the text is sent). With a "
                              "Groq key, your dictation audio is also sent to Groq unless voice to text above is set "
                              "to Never or the switch is on Local. Recording mode always transcribes on this PC. "
                              "The key marked "
                              "★ Default is used first and kept ready while you speak, so it answers fastest; if it has no "
                              "balance or gives an error, the next one that is switched on takes over.",
                              "rowMeta", wrap=True))
        self.rows = QVBoxLayout()
        self.rows.setSpacing(8)
        root.addLayout(self.rows)
        foot = QHBoxLayout()
        self.add = _button("+  Add an API key", "ghost", self._add)
        foot.addWidget(self.add)
        foot.addStretch(1)
        root.addLayout(foot)
        self._results: dict[int, QLabel] = {}
        self._model_boxes: dict[int, QComboBox] = {}
        self._tested.connect(self._show_test)
        self._models.connect(self._fill_box)
        self._status = QTimer(self, interval=3000)
        self._status.timeout.connect(self._show_now)
        self._status.start()
        self._build()

    def _keys(self) -> list[dict]:
        return [dict(e) for e in self.settings["api_keys"]]

    def _save(self, keys: list[dict]) -> None:
        self.settings["api_keys"] = keys[:llm.MAX_KEYS]
        self.controller.chain.reset()
        self._show_now()

    def _set_source(self, _index: int) -> None:
        self.settings["ai_source"] = self.source.currentData()
        self.controller.chain.reset()
        self.controller.chain.net.check_now()
        self._show_now()

    def _show_now(self) -> None:
        chain = self.controller.chain
        why = ""
        if chain.has_keys and not chain.available:
            why = "  (no internet: it switches back to the API by itself when you're online)" \
                if chain.mode == "auto" else "  (you chose the local model)"
        self.now.setText(f"Running now: {self.controller.current_model()}{why}")

    def _build(self) -> None:
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._results = {}
        self._model_boxes = {}
        keys = self._keys()
        for i, entry in enumerate(keys):
            self.rows.addWidget(self._row(i, entry))
        self.add.setVisible(len(keys) < llm.MAX_KEYS)
        self._show_now()

    def _row(self, i: int, entry: dict) -> QWidget:
        box = QFrame()
        box.setStyleSheet(f"QFrame#keyRow {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER}; "
                          "border-radius: 10px; }")
        box.setObjectName("keyRow")
        outer = QVBoxLayout(box)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(6)
        line = QHBoxLayout()
        line.addWidget(_label(f"{i + 1}.", "rowText"))
        provider = QComboBox()
        for code, info in llm.PROVIDERS.items():
            provider.addItem(info["label"], code)
        provider.setCurrentIndex(max(0, provider.findData(entry.get("provider", "xai"))))
        line.addWidget(provider)
        # The model: pick one from the list the provider gives for this key (all of them), or type a name.
        model = QComboBox()
        model.setEditable(True)
        model.setInsertPolicy(QComboBox.NoInsert)
        model.setMinimumWidth(170)
        model.lineEdit().setPlaceholderText(
            "Default model: " + (llm.PROVIDERS[provider.currentData()]["model"] or "type a model name"))
        model.setEditText(entry.get("model", ""))
        line.addWidget(model, 1)
        self._model_boxes[i] = model
        pick = _button("Models ▾", "ghost", lambda: model.showPopup())
        pick.setToolTip("Show every model this key can use, and pick one")
        line.addWidget(pick)
        toggle = self._toggle_class(bool(entry.get("enabled", True)))
        toggle.setToolTip("Use this key")
        line.addWidget(toggle)
        outer.addLayout(line)
        line2 = QHBoxLayout()
        key = QLineEdit()
        key.setEchoMode(QLineEdit.Password)
        masked = llm.mask_key(entry.get("key", ""))
        key.setPlaceholderText(f"✓ Key saved ({masked}). Paste a new key only to replace it." if masked
                               else "Paste the API key here")
        line2.addWidget(key, 1)
        url = QLineEdit(entry.get("base_url", ""))
        url.setPlaceholderText("Server URL, e.g. https://example.com/v1")
        url.setVisible(provider.currentData() == "custom")
        line2.addWidget(url, 1)
        is_default = bool(entry.get("default"))
        star = _button("★ Default" if is_default else "☆ Make default", "primary" if is_default else "ghost",
                       lambda: self._make_default(i))
        star.setToolTip("This key answers first (and is kept ready while you speak). Click again to clear it."
                        if is_default else "Use this key first; the others only if it fails")
        line2.addWidget(star)
        edit = _button("Edit", "ghost")
        edit.setToolTip("Unlock the provider and the model of this key to change them")
        line2.addWidget(edit)
        line2.addWidget(_button("Test", "ghost", lambda: self._test(i)))
        line2.addWidget(_button("Remove", "ghost", lambda: self._remove(i)))
        outer.addLayout(line2)

        # A key that is already saved keeps its provider and model locked, so nothing changes by accident (scrolling,
        # a stray click). "Edit" unlocks them; "Lock" locks them again.
        def lock(on: bool) -> None:
            provider.setEnabled(not on)
            model.setEnabled(not on)
            pick.setEnabled(not on)
            for box in (provider, model):
                box.setStyleSheet("background: #EFEDE7; color: #77736A;" if on else "")     # greyed while locked
            edit.setText("Edit" if on else "Lock")

        edit.clicked.connect(lambda: lock(provider.isEnabled()))
        lock(bool(masked))
        result = _label("", "rowMeta", wrap=True)
        outer.addWidget(result)
        self._results[i] = result

        def save() -> None:
            keys = self._keys()
            if i >= len(keys):
                return
            keys[i].update(provider=provider.currentData(), model=model.currentText().strip(), enabled=toggle.isChecked(),
                           base_url=url.text().strip())
            if key.text().strip():
                keys[i]["key"] = llm.protect_key(key.text())
                key.clear()
                key.setPlaceholderText(f"✓ Key saved ({llm.mask_key(keys[i]['key'])}). Paste a new key only to "
                                       "replace it.")
                self._save(keys)
                self._fill_models(i, force=True)
                return
            self._save(keys)

        def provider_changed() -> None:
            info = llm.PROVIDERS[provider.currentData()]
            model.lineEdit().setPlaceholderText("Default model: " + (info["model"] or "type a model name"))
            model.clear()
            model.setEditText("")
            url.setVisible(provider.currentData() == "custom")
            save()
            self._fill_models(i)

        provider.currentIndexChanged.connect(lambda _i: provider_changed())
        model.lineEdit().editingFinished.connect(save)
        model.activated.connect(lambda _n: (self._picked(model), save()))
        self._fill_models(i)
        url.editingFinished.connect(save)
        key.editingFinished.connect(save)
        toggle.toggled.connect(lambda _on: save())
        return box

    def _add(self) -> None:
        keys = self._keys()
        if len(keys) < llm.MAX_KEYS:
            keys.append({"provider": "xai", "model": "", "key": "", "enabled": True, "base_url": ""})
            self._save(keys)
            self._build()

    def _picked(self, box: QComboBox) -> None:
        """The first entry of the list ("Default model") means: no model chosen, the provider's default is used."""
        if box.currentIndex() >= 0 and box.itemData(box.currentIndex()) == "":
            box.setEditText("")

    def _fill_models(self, i: int, force: bool = False) -> None:
        """Ask the provider for the models of row i's key (in the background) and put them in its list."""
        keys = self._keys()
        if i >= len(keys) or not keys[i].get("key"):
            self._fill_box(i, [], "")
            return
        entry = dict(keys[i])

        def go() -> None:
            try:
                names, problem = llm.list_models(entry, force=force), ""
            except Exception as exc:
                names, problem = [], str(exc)[:120]
            self._models.emit(i, names, problem)
        threading.Thread(target=go, name="onlyflow-models", daemon=True).start()

    def _fill_box(self, i: int, names: list, problem: str) -> None:
        box = self._model_boxes.get(i)
        if box is None:
            return
        try:
            current = box.currentText()
            keys = self._keys()
            provider = keys[i].get("provider", "custom") if i < len(keys) else "custom"
            box.blockSignals(True)
            box.clear()
            default = llm.PROVIDERS.get(provider, llm.PROVIDERS["custom"])["model"]
            box.addItem("Default model" + (f" ({default})" if default else ""), "")
            for name in names:
                box.addItem(name, name)
            box.setEditText(current)
            box.blockSignals(False)
            box.setToolTip(f"{len(names)} models available for this key" if names else
                           (f"Could not list the models ({problem}). You can still type a model name." if problem else
                            "Add the key to see its models"))
        except RuntimeError:
            pass                               # the row was rebuilt while the list was loading

    def _make_default(self, i: int) -> None:
        """One key is the default: it is tried first. Choosing it again clears the choice."""
        keys = self._keys()
        if i >= len(keys):
            return
        on = not keys[i].get("default")
        for j, entry in enumerate(keys):
            entry["default"] = on and j == i
        self._save(keys)
        self._build()

    def _remove(self, i: int) -> None:
        keys = self._keys()
        if i < len(keys):
            del keys[i]
            self._save(keys)
            self._build()

    def _test(self, i: int) -> None:
        self.setFocus()                       # commits a key that was just pasted
        keys = self._keys()
        if i >= len(keys):
            return
        self._results[i].setText("Testing…")
        entry = keys[i]

        def go() -> None:
            started = time.perf_counter()
            try:
                answer = llm.ask_entry(entry, "You are a connection test. Reply with the single word OK.", "Reply OK.",
                                       max_tokens=300, timeout=20.0)
                message = f"Works ({time.perf_counter() - started:.1f} s): {llm.entry_label(entry)} answered “{answer[:40]}”."
            except Exception as exc:
                message = f"Did not work: {str(exc)[:220]}"
            self._tested.emit(i, message)
        threading.Thread(target=go, daemon=True).start()

    def _show_test(self, i: int, message: str) -> None:
        if i in self._results:
            self._results[i].setText(message)
        self.controller.chain.reset()
        self._show_now()
