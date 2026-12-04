"""Buttons that did the wrong thing: Stop, Restart and the Local switch (controller), and the recording button and
on-screen timer while an older recording is renamed or summarized again."""

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from onlyflow import controller as controller_mod, rec_ui

app = QApplication.instance() or QApplication([])


class FakeEngine:
    def __init__(self, running=False):
        self.running = self.ready = running
        self.device = "cuda" if running else None
        self.keep_awake = False
        self.calls = []

    def stop(self, reason=""):
        self.calls.append("stop")
        self.running = self.ready = False

    def restart(self, reason=""):
        self.calls.append("restart")

    def ensure_started(self):
        self.calls.append("start")

    def warm(self):
        pass


def fake_controller(engine, online=True):
    c = controller_mod.Controller.__new__(controller_mod.Controller)   # no hooks, no audio, no engine process
    QObject.__init__(c)
    c.engine = engine
    c.listener = SimpleNamespace(set_enabled=lambda on: None)
    c.chain = SimpleNamespace(warm=lambda: None, available=online)
    c.paused, c.text_local, c._gpu_retry_after = False, False, 0.0
    c._voice_online = lambda: online
    c.seen = []
    c.model_status.connect(lambda state, text: c.seen.append((state, text)))
    return c


class StopAndRestartTest(unittest.TestCase):
    def test_stop_says_stopped_even_with_no_model_loaded(self):
        c = fake_controller(FakeEngine(running=False))
        c.set_paused(True)
        self.assertEqual(c.seen[-1][1], "Stopped · dictation is off")
        c.set_paused(False)
        self.assertIn("Ready", c.seen[-1][1])

    def test_restart_in_api_mode_loads_no_speech_model(self):
        c = fake_controller(FakeEngine(running=False), online=True)
        c.paused = True
        c.restart_service()
        c._mode_changed()                       # what the background thread does
        self.assertFalse(c.paused)
        self.assertNotIn("restart", c.engine.calls)
        self.assertNotIn("start", c.engine.calls)

    def test_restart_reloads_the_models_in_local_mode_and_offline(self):
        for local, online in ((True, True), (False, False)):
            c = fake_controller(FakeEngine(), online=online)
            c.text_local = local
            c.restart_service()
            self.assertIn("restart", c.engine.calls)


class RecordingButtonTest(unittest.TestCase):
    def panel(self):
        class Fake(QObject):
            recording_changed = Signal(str, int)
            shortcuts_changed = Signal(dict)
            rec = None

            def __init__(self):
                super().__init__()
                self.store = SimpleNamespace(recent=lambda n: [])

            def toggle_recording(self):
                pass

        controller = Fake()
        settings = {"recording_sources": ["speaker"], "shortcuts": {}, "recording_indicator": "timer"}
        return controller, rec_ui.RecordingsPanel(controller, settings), rec_ui.RecIndicator(controller, settings)

    def test_another_recording_changing_does_not_stop_the_running_one(self):
        controller, panel, indicator = self.panel()
        controller.recording_changed.emit("recording", 2)       # arrives before controller.rec is set
        self.assertEqual(panel.toggle.text(), "Stop recording")
        controller.rec = SimpleNamespace(running=True, elapsed=5.0)
        for state in ("renamed", "deleted", "processing", "ready"):
            controller.recording_changed.emit(state, 1)
            self.assertEqual(panel.toggle.text(), "Stop recording", state)
            self.assertTrue(indicator._timer.isActive(), state)
        controller.rec.running = False
        controller.recording_changed.emit("processing", 2)
        self.assertEqual(panel.toggle.text(), "Start recording")
        self.assertFalse(indicator._timer.isActive())
        indicator.hide()


if __name__ == "__main__":
    unittest.main()
