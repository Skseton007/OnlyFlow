"""Scrolling never changes a choice, and a saved API key keeps its provider and model locked until Edit is pressed."""

import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QScrollArea, QVBoxLayout, QWidget

from onlyflow.__main__ import _NoWheelChange

app = QApplication.instance() or QApplication([])


def wheel(widget, delta=-120):
    pos = QPointF(widget.width() / 2, widget.height() / 2)
    event = QWheelEvent(pos, widget.mapToGlobal(pos), QPoint(0, 0), QPoint(0, delta), Qt.NoButton, Qt.NoModifier,
                        Qt.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)


class WheelTest(unittest.TestCase):
    def test_wheel_over_a_combo_scrolls_the_page_and_keeps_the_choice(self):
        guard = _NoWheelChange(app)
        app.installEventFilter(guard)
        try:
            inner = QWidget()
            lay = QVBoxLayout(inner)
            combo = QComboBox()
            combo.addItems(["Groq", "xAI", "OpenAI"])
            lay.addWidget(combo)
            for _ in range(40):
                lay.addWidget(QPushButton("x"))
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(inner)
            area.resize(300, 200)
            area.show()
            app.processEvents()
            wheel(combo)
            app.processEvents()
            self.assertEqual(combo.currentIndex(), 0)
            self.assertGreater(area.verticalScrollBar().value(), 0)
        finally:
            app.removeEventFilter(guard)


class LockTest(unittest.TestCase):
    def test_saved_key_is_locked_until_edit(self):
        from onlyflow import llm, rec_ui
        from onlyflow.hub import Toggle
        stored = llm.protect_key("sk-test-1234567890abcd")
        settings = {"api_keys": [{"provider": "groq", "model": "", "key": stored, "enabled": True, "base_url": ""},
                                 {"provider": "xai", "model": "", "key": "", "enabled": True, "base_url": ""}],
                    "ai_source": "auto", "cloud_stt": "cpu"}

        class S(dict):
            def save(self):
                pass

            def get(self, k, d=None):
                return dict.get(self, k, d)

        sets = S(settings)
        controller = SimpleNamespace(current_model=lambda: "x", chain=llm.Chain(sets))
        with mock.patch.object(llm, "list_models", lambda entry, force=False: []):
            panel = rec_ui.ApiKeysPanel(controller, sets, Toggle)
        combos = [c for c in panel.findChildren(QComboBox) if not c.isEditable() and c.count() > 4]  # provider boxes
        self.assertEqual(len(combos), 2)
        self.assertFalse(combos[0].isEnabled())      # saved key: locked
        self.assertTrue(combos[1].isEnabled())       # empty new row: open
        edit = [b for b in panel.findChildren(QPushButton) if b.text() == "Edit"][0]
        edit.click()
        self.assertTrue(combos[0].isEnabled())
        self.assertEqual(edit.text(), "Lock")
        edit.click()
        self.assertFalse(combos[0].isEnabled())


if __name__ == "__main__":
    unittest.main()
