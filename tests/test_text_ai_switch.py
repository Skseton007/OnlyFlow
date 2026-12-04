"""The manual Text AI switch (API / Local) beside the status box: only the text AI changes, voice stays on the API,
the choice is never saved, and a local model that isn't ready keeps the text AI on API."""

import os
import tempfile
import unittest
from unittest import mock

from onlyflow import controller as controller_mod, llm, netstate


class FakeSettings(dict):
    pass


def make_chain():
    key = {"provider": "groq", "model": "", "key": llm.protect_key("gsk_test_123456"), "enabled": True, "base_url": ""}
    c = llm.Chain(FakeSettings(api_keys=[key], ai_source="auto"))
    with mock.patch.object(netstate, "reachable", lambda host, timeout=1.5: True):
        c.net.check()
    return c


class FakeEngine:
    def __init__(self, tried=False, has_ai=False):
        self.ai_tried, self.has_ai = tried, has_ai


def fake_controller(model_dir, ai_on=True, engine=None):
    c = controller_mod.Controller.__new__(controller_mod.Controller)   # no hooks, no audio, no engine process
    c.settings = FakeSettings(cleanup={"ai": ai_on}, ai_model_dir=model_dir)
    c.engine = engine or FakeEngine()
    c.chain = make_chain()
    c.text_local = False
    c.text_chain = llm.TextChain(c.chain, lambda: c.text_local)
    return c


class TextAiSwitchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        open(os.path.join(self.tmp.name, "model.bin"), "wb").close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_starts_on_api_and_switches_both_ways(self):
        c = fake_controller(self.tmp.name)
        self.assertTrue(c.text_chain.available)
        self.assertIn("Groq", c.text_chain.current())
        self.assertIsNone(c.set_text_local(True))
        self.assertFalse(c.text_chain.available)
        self.assertEqual(c.text_chain.current(), llm.LOCAL)
        self.assertIsNone(c.set_text_local(False))
        self.assertTrue(c.text_chain.available)

    def test_voice_keeps_the_api_while_text_is_local(self):
        c = fake_controller(self.tmp.name)
        c.set_text_local(True)
        self.assertTrue(c.chain.available)                 # what cloud voice to text checks
        self.assertEqual(c.text_chain.active(), c.chain.active())

    def test_the_choice_is_never_saved(self):
        c = fake_controller(self.tmp.name)
        before = dict(c.settings)
        c.set_text_local(True)
        self.assertEqual(dict(c.settings), before)
        self.assertEqual(c.chain.mode, "auto")

    def test_local_not_ready_stays_on_api(self):
        for c, word in ((fake_controller(os.path.join(self.tmp.name, "missing")), "not installed"),
                        (fake_controller(self.tmp.name, ai_on=False), "off"),
                        (fake_controller(self.tmp.name, engine=FakeEngine(tried=True, has_ai=False)), "failed")):
            message = c.set_text_local(True)
            self.assertIn(word, message)
            self.assertIn("staying on API", message)
            self.assertFalse(c.text_local)
            self.assertTrue(c.text_chain.available)


if __name__ == "__main__":
    unittest.main()
