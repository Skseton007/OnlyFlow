"""Clicks and the dictation key must react at once: the microphone is kept ready and never blocks, lists are not
rebuilt without reason, and a frozen window is written to the log."""

import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLabel

from onlyflow import audio
from onlyflow.config import DEFAULTS
from onlyflow.controller import Controller
from onlyflow.history import History
from onlyflow.home_ui import FIRST, HistoryRow, HomePage
from onlyflow.stallwatch import StallWatch
from onlyflow.widgets import ListEditor

app = QApplication.instance() or QApplication([])


class FakeStream:
    made: list = []
    stuck = False

    def __init__(self, **kwargs):
        self.callback, self.starts, self.stops, self.closed = kwargs["callback"], 0, 0, False
        FakeStream.made.append(self)

    def start(self):
        self.starts += 1

    def stop(self):
        if FakeStream.stuck:
            threading.Event().wait(3)
        self.stops += 1

    def close(self):
        self.closed = True

    def speak(self, n=1):
        for _ in range(n):
            self.callback(np.full((960, 1), 0.1, np.float32), 960, None, None)


class ReadyMicrophoneTest(unittest.TestCase):
    def setUp(self):
        FakeStream.made, FakeStream.stuck = [], False
        info = {"default_samplerate": 48000.0, "max_input_channels": 1}
        for p in (mock.patch.object(audio, "resolve_device", lambda name: (3, name or "Realtek")),
                  mock.patch.object(audio.sd, "query_devices", lambda *a, **k: info),
                  mock.patch.object(audio.sd, "InputStream", FakeStream),
                  mock.patch.object(audio, "refresh_devices", lambda: None)):
            p.start()
            self.addCleanup(p.stop)

    def test_one_stream_is_prepared_and_reused(self):
        r = audio.Recorder(keep_ready=True)
        r.prepare(None)
        self.assertEqual((len(FakeStream.made), FakeStream.made[0].starts), (1, 0))   # created, not capturing
        for _ in range(3):
            r.start(None)
            FakeStream.made[0].speak(5)
            raw, rate = r.stop_raw()
            self.assertEqual((raw.size, rate), (4800, 48000))
        self.assertEqual(len(FakeStream.made), 1)
        self.assertEqual((FakeStream.made[0].starts, FakeStream.made[0].stops), (3, 3))
        self.assertFalse(FakeStream.made[0].closed)

    def test_another_microphone_or_switching_it_off_lets_go_of_the_stream(self):
        r = audio.Recorder(keep_ready=True)
        r.prepare(None)
        r.start("Headset")
        self.assertTrue(FakeStream.made[0].closed)
        self.assertEqual(r.device_name, "Headset")
        r.keep_ready = False
        FakeStream.made[1].speak()
        r.stop_raw()
        for t in threading.enumerate():
            if t.name == "onlyflow-mic-close":
                t.join(2)
        self.assertTrue(FakeStream.made[1].closed)

    def test_a_stream_that_delivers_nothing_is_replaced(self):
        r = audio.Recorder(keep_ready=True)
        r.start(None)
        self.assertFalse(r.silent_stream)            # too early to tell
        time.sleep(audio.SILENT_STREAM + 0.05)
        self.assertTrue(r.silent_stream)
        r.reopen(None)
        self.assertEqual(len(FakeStream.made), 2)
        self.assertTrue(r.active)

    def test_a_dead_microphone_is_replaced_soon_after_the_key_goes_down(self):
        r = audio.Recorder(keep_ready=True)
        r.prepare(None)
        c = Controller.__new__(Controller)
        c.recorder, c.settings, c._prerolling = r, {"capture_on_press": True, "microphone": None}, False
        with mock.patch.object(audio, "refresh_devices") as rescan, \
                self.assertLogs("onlyflow.controller", "WARNING") as logs:
            c._on_press()                              # the key goes down; the hold is not confirmed yet
            end = time.monotonic() + 0.25
            while len(FakeStream.made) < 2 and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.005)
            self.assertEqual(len(FakeStream.made), 2)  # a new stream before the 300 ms hold is over
            rescan.assert_not_called()                 # the quick try
            FakeStream.made[1].speak()
            end = time.monotonic() + 0.3
            while time.monotonic() < end:
                app.processEvents()
                time.sleep(0.005)
        self.assertEqual((len(FakeStream.made), len(logs.output)), (2, 1))   # it works now: left alone
        self.assertIn("kept ready for", logs.output[0])

    def test_a_working_microphone_is_left_alone(self):
        r = audio.Recorder(keep_ready=True)
        c = Controller.__new__(Controller)
        c.recorder, c.settings, c._prerolling = r, {"capture_on_press": True, "microphone": None}, False
        c._on_press()
        FakeStream.made[0].speak()
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        self.assertEqual(len(FakeStream.made), 1)

    def test_a_stuck_device_never_hangs_the_stop(self):
        r = audio.Recorder(keep_ready=True)
        r.start(None)
        FakeStream.made[0].speak(2)
        FakeStream.stuck = True
        began = time.perf_counter()
        raw, _rate = r.stop_raw()
        self.assertLess(time.perf_counter() - began, audio.STOP_WAIT + 0.4)
        self.assertEqual(raw.size, 1920)             # what was said is still there
        FakeStream.made[0].speak()                   # late sound from the abandoned stream is ignored
        self.assertEqual(r.stop_raw()[0].size, 0)


class ListSpeedTest(unittest.TestCase):
    def test_rows_are_only_rebuilt_when_the_list_changed(self):
        items = [{"heard": "a", "written": "b"}]
        editor = ListEditor([("heard", "h"), ("written", "w")], lambda r: QLabel(r["heard"]),
                            lambda: items, lambda new: items.__setitem__(slice(None), new))
        with mock.patch.object(editor, "_fill", wraps=editor._fill) as fill:
            editor.rebuild()
            editor.rebuild()
            self.assertEqual(fill.call_count, 0)
            items.append({"heard": "c", "written": "d"})
            editor.rebuild()
            self.assertEqual(fill.call_count, 1)
            items[0]["written"] = "z"                 # changed in place, as learning does
            editor.rebuild()
            self.assertEqual(fill.call_count, 2)


class HomeSpeedTest(unittest.TestCase):
    def home(self):
        folder = Path(tempfile.mkdtemp())
        history = History(folder / "history.db")
        for i in range(40):
            history.add(f"dictation number {i}", f"um dictation number {i}", "Claude", "other", 2.0)
        controller = SimpleNamespace(settings={"shortcuts": DEFAULTS["shortcuts"]})
        page = HomePage(controller, history)
        page.show()
        self.addCleanup(history._db.close)
        self.addCleanup(page.deleteLater)
        self.addCleanup(page._more.stop)
        return page, history

    def rows(self, page):
        return [w for w in page.list_box.findChildren(HistoryRow) if not w.isHidden() or not w.parentWidget()]

    def finish(self, page):
        while page._pending:
            page._add_rows()
        app.processEvents()

    def test_a_long_history_is_drawn_in_steps(self):
        page, _history = self.home()
        self.assertEqual(len(page.list_box.findChildren(HistoryRow)), FIRST)
        self.finish(page)
        self.assertEqual(len(page.list_box.findChildren(HistoryRow)), 40)

    def test_delete_takes_out_one_row_and_keeps_the_others(self):
        page, history = self.home()
        self.finish(page)
        before = page.list_box.findChildren(HistoryRow)
        for target in (before[0], before[7], before[-1]):      # first of the day, a middle one, the last
            page._delete(target.record["id"])
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        after = page.list_box.findChildren(HistoryRow)
        self.assertEqual(len(after), 37)
        self.assertEqual(len(history.recent(100)), 37)
        self.assertIs(after[0], before[1])                     # the rows were not made again
        self.assertIsNone(after[0].line)


class StallWatchTest(unittest.TestCase):
    def test_a_frozen_window_is_logged(self):
        watch = StallWatch(limit=0.4)
        try:
            with self.assertLogs("onlyflow.stallwatch", "WARNING") as logs:
                end = time.monotonic() + 0.2
                while time.monotonic() < end:
                    app.processEvents()
                time.sleep(1.0)                       # the "freeze"
                end = time.monotonic() + 0.8
                while time.monotonic() < end:
                    app.processEvents()
                    time.sleep(0.02)
            self.assertIn("has not responded", logs.output[0])
            self.assertIn("responding again", logs.output[-1])
        finally:
            watch.stop()


if __name__ == "__main__":
    unittest.main()
