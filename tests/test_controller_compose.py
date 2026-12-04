"""The real Controller._process (transcript -> cleanup -> compose -> paste) with a fake engine and a fake paste."""

import copy
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PySide6.QtCore import QObject

from onlyflow import controller as ctl
from onlyflow.config import DEFAULTS
from onlyflow.stt import Result


class FakeEngine:
    def __init__(self, text, language="en", writer_error=False):
        self.text, self.language, self.writer_error = text, language, writer_error
        self.writes = []

    def transcribe(self, audio, languages, hints):
        return Result(self.text, self.language, "fake")

    def correct(self, text, language):
        return SimpleNamespace(text=text, was_modified=False, accepted=False, seconds=0.0, reason="fake")

    def write(self, system, examples, text):
        self.writes.append(text)
        if self.writer_error:
            raise RuntimeError("engine stopped")
        return "Shoot cancelled because of rain"


class ProcessTest(unittest.TestCase):
    def run_process(self, spoken, language="en", **kwargs):
        pasted, history, finished, failed = [], [], [], []
        engine = FakeEngine(spoken, language, **kwargs)
        c = ctl.Controller.__new__(ctl.Controller)
        QObject.__init__(c)
        c.engine, c.last_raw, c.last_rule_text, c.last_text, c.last_rich = engine, "", "", "", ""
        c.history = SimpleNamespace(add=lambda *a: history.append(a))
        c._finished.connect(lambda *a: finished.append(a))   # the real Qt signals; a direct call, no event loop needed
        c._failed.connect(lambda *a: failed.append(a))
        snap = copy.deepcopy(DEFAULTS)
        snap["cleanup"]["compose"] = True
        snap["cleanup"]["ai"] = True
        snap["keep_recordings"] = False
        ctx = SimpleNamespace(category="other", display_name="Notepad", exe="notepad.exe")
        with mock.patch.object(ctl.paste, "paste_text", lambda text, on_pasted=None, keep=False, hwnd=0: pasted.append(text)), \
\
                mock.patch.object(ctl.Controller, "_finished", finished), \
                mock.patch.object(ctl.Controller, "_failed", mock.MagicMock()):
            c._process(1, np.zeros(16000, dtype=np.float32), 2.0, ctx, snap)
        return c, engine, pasted, history, finished

    def test_prompt_command_pastes_the_finished_prompt(self):
        said = ("Create a detailed prompt. I want a telegram bot where users share payment screenshots. "
                "If the owner accepts, remove the post for all other admins. Don't show the payment details to any other admin.")
        c, engine, pasted, history, finished = self.run_process(said)
        self.assertEqual(len(pasted), 1)
        self.assertTrue(pasted[0].startswith("**Role:**\nYou are a senior software engineer."), pasted[0][:80])
        self.assertTrue(pasted[0].endswith(" "))                       # trailing space, as for ordinary dictation
        self.assertEqual(history[0][0].split("\n")[0], "Role:")        # history keeps the marker-free text
        self.assertEqual(c.last_raw, said)
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0][:3], (1, history[0][0], said))

    def test_email_command_uses_the_model_for_the_subject_only_when_grounded(self):
        c, engine, pasted, *_ = self.run_process("Tell Rahul that tomorrow's shoot is cancelled because of rain, in email format.")
        self.assertIn("**Subject:** Shoot cancelled because of rain", pasted[0])
        self.assertEqual(len(engine.writes), 1)

    def test_a_dead_model_still_gives_an_email(self):
        c, engine, pasted, *_ = self.run_process("Tell Rahul that the meeting moved to Friday at 4 PM, in email format.",
                                                writer_error=True)
        self.assertIn("Dear Rahul,", pasted[0])
        self.assertIn("**Subject:** Meeting moved to Friday at 4 PM", pasted[0])

    def test_ordinary_dictation_is_unchanged_but_grammar_is_fixed(self):
        c, engine, pasted, history, finished = self.run_process("she don't know how to make this video")
        self.assertEqual(pasted, ["She doesn't know how to make this video. "])
        self.assertEqual(engine.writes, [])
        self.assertEqual(c.last_text, "")   # set later by _on_finished, which is a Qt slot
        self.assertEqual(len(finished), 1)

    def test_hindi_comes_out_as_hinglish(self):
        c, engine, pasted, history, _ = self.run_process("मुझे एक वेबसाइट बनानी है।", language="hi")
        self.assertEqual(pasted, ["Mujhe ek website banani hai. "])
        self.assertEqual(c.last_raw, "मुझे एक वेबसाइट बनानी है।")   # the original transcript is kept

    def test_hindi_command_in_roman_letters(self):
        c, engine, pasted, *_ = self.run_process("प्रॉम्प्ट बनाओ एक वेबसाइट जो मेरे बिजनेस के लिए हो और ग्राहकों को मैसेज भेजे", language="hi")
        self.assertTrue(pasted[0].startswith("**Role:**"), pasted[0][:60])
        self.assertIn("ek website jo mere business ke liye ho", pasted[0])


if __name__ == "__main__":
    unittest.main()
