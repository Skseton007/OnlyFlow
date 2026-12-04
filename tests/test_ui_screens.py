"""The main window, with throwaway settings and a stand-in controller: every button can be pressed without an error,
and choices shown in two places stay in step."""

import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QAbstractButton, QApplication

from onlyflow import audio, hub, llm, paste, settings_ui, shortcuts_ui, startup
from onlyflow.config import Settings
from onlyflow.history import History
from onlyflow.insights_ui import streaks, summarize
from onlyflow.home_ui import day_title
from onlyflow.recstore import RecordingStore

app = QApplication.instance() or QApplication([])


class FakeController(QObject):
    model_status = Signal(str, str)
    paused_changed = Signal(bool)
    shortcuts_changed = Signal(dict)
    history_changed = Signal()
    recording_changed = Signal(str, int)

    def __init__(self, settings, folder: Path):
        super().__init__()
        self.settings = settings
        self.store = RecordingStore(folder / "recordings.db")
        self.chain = llm.Chain(settings)
        self.engine = SimpleNamespace(device=None, device_note=None)
        self.recorder = SimpleNamespace(active=False, rescan=lambda: None)
        self.prepare_microphone = lambda: None
        self.listener = SimpleNamespace(capture=lambda cb: None, cancel_capture=lambda: None)
        self.rec, self.paused, self.text_local = None, False, False
        self.calls = []

    def __getattr__(self, name):
        if name in ("stop_service", "restart_service", "use_device", "device_settings_changed", "apply_settings",
                    "toggle_recording", "resummarize"):
            return lambda *a: self.calls.append(name)
        raise AttributeError(name)

    def set_text_local(self, on):
        self.text_local = on

    def current_model(self):
        return llm.LOCAL

    def cloud_stt_entry(self):
        return None


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        folder = Path(self.tmp.name)
        self.errors, self.opened = [], []
        patches = [mock.patch.object(audio, "input_devices", lambda: ["Test mic"]),
                   mock.patch.object(audio, "resolve_device", lambda name: (0, "Test mic")),
                   mock.patch.object(audio, "refresh_devices", lambda: None),
                   mock.patch.object(paste, "copy_text", lambda text: self.opened.append(("copy", text))),
                   mock.patch.object(startup, "is_enabled", lambda: False),
                   mock.patch.object(startup, "enable", lambda: None),
                   mock.patch.object(startup, "disable", lambda: None),
                   mock.patch.object(os, "startfile", lambda path: self.opened.append(("open", path)), create=True),
                   mock.patch("shutil.which", lambda name: None),
                   mock.patch.object(settings_ui.QMessageBox, "question", lambda *a: settings_ui.QMessageBox.No),
                   mock.patch.object(settings_ui.QMessageBox, "warning", lambda *a: None),
                   mock.patch.object(shortcuts_ui.ShortcutsDialog, "exec", lambda dialog: 0),
                   mock.patch.object(sys, "excepthook", lambda kind, value, tb: self.errors.append(value))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.settings = Settings(folder / "settings.json")
        self.history = History(folder / "history.db")
        self.history.add("Hello <b>there</b>", "um hello there", "WhatsApp", "personal", 2.0)
        self.controller = FakeController(self.settings, folder)
        self.window = hub.HubWindow(self.settings, self.history, self.controller)
        self.window.show()
        app.processEvents()

    def tearDown(self):
        for timer in self.window.findChildren(QTimer):        # none may fire after the databases are closed
            timer.stop()
        self.window.settings_dialog.hide()
        self.window.hide()
        self.window.deleteLater()
        app.processEvents()
        self.history._db.close()
        self.controller.store.close()
        self.tmp.cleanup()

    def test_every_button_and_switch_can_be_pressed(self):
        pressed = 0
        for owner, names, show in (
                (self.window, list(self.window.pages), self.window.show_page),
                (self.window.settings_dialog, list(self.window.settings_dialog.pages),
                 self.window.settings_dialog.show_section)):
            owner.show()
            for name in names:
                show(name)
                app.processEvents()
                for widget in owner.findChildren(QAbstractButton):
                    try:
                        if not widget.isVisible() or not widget.isEnabled() or widget is self.window.settings_button \
                                or widget is getattr(self.window.help, "open_button", None):
                            continue
                        widget.click()
                        pressed += 1
                    except RuntimeError:
                        continue                  # the list was rebuilt: that button is gone
                    show(name)
                    app.processEvents()
        self.assertGreater(pressed, 60)
        self.assertEqual(self.errors, [])

    def test_settings_and_help_buttons_open_the_settings_window(self):
        for button in (self.window.settings_button, self.window.help.open_button):
            button.click()
            app.processEvents()
            self.assertTrue(self.window.settings_dialog.isVisible())
            self.window.settings_dialog.close()
        self.assertEqual(self.errors, [])

    def test_voice_command_switch_is_the_same_on_style_and_settings(self):
        style, dialog = self.window.style_page, self.window.settings_dialog
        style.toggles["compose"].click()
        self.assertFalse(self.settings["cleanup"]["compose"])
        dialog.show()
        self.assertFalse(dialog.master.isChecked())
        self.assertFalse(dialog.command_toggles["email"].isEnabled())
        dialog.master.click()
        dialog.close()
        app.processEvents()
        self.assertTrue(style.toggles["compose"].isChecked())

    def test_what_to_record_is_the_same_on_recordings_and_settings(self):
        dialog, panel = self.window.settings_dialog, self.window.recordings.panel
        dialog.show()
        dialog.sources.setCurrentIndex(dialog.sources.findText("My microphone only"))
        dialog.close()
        app.processEvents()
        self.assertEqual((panel.speaker.isChecked(), panel.mic.isChecked()), (False, True))
        panel.speaker.click()
        dialog.show()
        self.assertEqual(dialog.sources.currentData(), ["speaker", "mic"])

    def test_status_click_switches_only_while_voice_runs_on_this_pc(self):
        self.controller.engine.device = "cuda"
        self.window.set_status("asleep", "Ready · API mode")
        self.window._status_clicked()
        self.assertNotIn("use_device", self.controller.calls)
        self.window.set_status("ready", "Ready · voice on this PC · GPU")
        self.window._status_clicked()
        self.assertIn("use_device", self.controller.calls)

    def test_home_date_moves_on_and_history_is_searched(self):
        home = self.window.home
        home.update_header(dt.datetime(2030, 1, 2, 15, 0))
        self.assertEqual(home.title_label.text(), "Good afternoon")
        self.assertIn("02 January", home.subtitle_label.text())
        home.search.setText("nothing like this")
        home.refresh()
        self.assertIn("No dictation matches", home.list_layout.itemAt(0).widget().text())

    def test_a_word_learned_meanwhile_is_not_overwritten(self):
        editor = self.window.dictionary.reps
        self.settings["replacements"].append({"heard": "teh", "written": "the", "counts": {"the": 1}})   # learned
        editor.inputs[0].setText("grok")
        editor.inputs[1].setText("Groq")
        editor.add_button.click()
        self.assertEqual([r["heard"] for r in self.settings["replacements"]], ["teh", "grok"])
        editor._remove(self.settings["replacements"][0])
        self.assertEqual([r["heard"] for r in self.settings["replacements"]], ["grok"])

    def test_start_with_windows_shows_what_is_really_set(self):
        def refuse():
            raise OSError("no")
        with mock.patch.object(startup, "enable", refuse):
            self.window.settings_dialog.start_toggle.click()
        self.assertFalse(self.window.settings_dialog.start_toggle.isChecked())

    def test_enter_in_the_settings_window_presses_nothing(self):
        dialog = self.window.settings_dialog
        dialog.show()
        app.sendEvent(dialog, QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
        self.assertTrue(dialog.isVisible())
        self.assertEqual(self.controller.calls, [])


class HiddenAndDialogButtonsTest(WindowTest):
    """Buttons the sweep above can't see: those that appear on hover, in dialogs, or after adding a row."""

    def test_history_row_buttons(self):
        from onlyflow.home_ui import HistoryRow
        row = self.window.home.findChildren(HistoryRow)[0]
        QApplication.sendEvent(row, QEvent(QEvent.Enter))
        self.assertFalse(row.actions.isHidden())
        row.copy.click()
        row.original.click()
        self.assertEqual(self.opened, [("copy", "Hello <b>there</b>"), ("copy", "um hello there")])
        row.delete.click()
        self.assertEqual(self.history.recent(10), [])
        self.assertEqual(self.errors, [])

    def test_api_key_row_buttons(self):
        panel = self.window.settings_dialog.keys_panel
        self.window.settings_dialog.show()
        self.window.settings_dialog.show_section("API keys")
        with mock.patch.object(llm, "list_models", lambda entry, force=False: []):
            panel.add.click()
            panel.add.click()

            def press(text):
                app.processEvents()
                next(b for b in panel.findChildren(QAbstractButton) if b.isVisible() and b.text() == text).click()

            press("☆ Make default")
            self.assertTrue(self.settings["api_keys"][0]["default"])
            press("★ Default")
            self.assertFalse(self.settings["api_keys"][0]["default"])
            press("Lock")               # a row with no key yet starts unlocked
            press("Edit")
            press("Test")
            press("Remove")
            self.assertEqual(len(self.settings["api_keys"]), 1)
        self.assertEqual(self.errors, [])

    def test_shortcut_window_buttons(self):
        dialog = shortcuts_ui.ShortcutsDialog(self.settings, self.controller.listener, self.window)
        dialog.show()
        for b in dialog.findChildren(QAbstractButton):
            try:
                if b.isVisible() and b.text() not in ("Done", "Cancel"):
                    b.click()
                    app.processEvents()
            except RuntimeError:
                continue
        next(b for b in dialog.findChildren(QAbstractButton) if b.text() == "Done").click()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(self.errors, [])

    def test_recording_window_buttons(self):
        rec_id = self.controller.store.create("laptop sound", "en")
        self.controller.store.update(rec_id, status="ready", transcript="[00:01] hi", clean="Hi.", summary="- hi")
        panel = self.window.recordings.panel
        panel.refresh()
        panel.open(rec_id)
        dialog = panel._dialogs[rec_id]
        from onlyflow import rec_ui
        with mock.patch.object(rec_ui.QFileDialog, "getSaveFileName", lambda *a: ("", "")), \
                mock.patch.object(rec_ui.QMessageBox, "question", lambda *a: rec_ui.QMessageBox.Yes):
            for text in ("Copy summary", "Copy transcript", "Copy clean text", "Save to file…", "Summarize again",
                         "Delete"):
                next(b for b in dialog.findChildren(QAbstractButton) if b.text() == text).click()
        self.assertIn("resummarize", self.controller.calls)
        self.assertIsNone(self.controller.store.get(rec_id))
        self.assertEqual(self.errors, [])


# the sweep and the other window tests run once, in WindowTest only
for _name in [n for n in vars(WindowTest) if n.startswith("test_")]:
    setattr(HiddenAndDialogButtonsTest, _name, None)


class NumbersTest(unittest.TestCase):
    def test_streaks_and_totals(self):
        today = dt.date(2026, 12, 4)
        days = {today - dt.timedelta(days=n) for n in (1, 2, 5, 6, 7, 8)}
        self.assertEqual(streaks(days, today), (2, 4))
        rows = [{"ts": "2026-12-04T10:00:00", "app": "Claude", "words": 10},
                {"ts": "2026-11-20T10:00:00", "app": "", "words": 4}]
        data = summarize(rows, today)
        self.assertEqual((data["today"], data["week"], data["dictations"]), (10, 10, 2))
        self.assertEqual(data["apps"], [("Claude", 10), ("Unknown", 4)])

    def test_day_titles(self):
        today = dt.date(2026, 12, 4)
        self.assertEqual(day_title(today, today), "TODAY")
        self.assertEqual(day_title(today - dt.timedelta(days=1), today), "YESTERDAY")
        self.assertEqual(day_title(dt.date(2025, 3, 1), today), "01 MARCH 2025")


if __name__ == "__main__":
    unittest.main()
