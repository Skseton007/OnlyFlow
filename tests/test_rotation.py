"""30-key rotation: Default first, circular, instant move to the next key, cooldown that ends by itself."""

import time
import unittest
from unittest import mock

import numpy as np

from onlyflow import cloudstt, llm


class FakeSettings(dict):
    pass


def chain_of(n=30, default=None, providers=None):
    keys = []
    for i in range(n):
        keys.append({"provider": (providers or {}).get(i, "groq"), "model": "m", "key": f"k{i}", "enabled": True,
                     "base_url": "", "default": i == default})
    chain = llm.Chain(FakeSettings(api_keys=keys, ai_source="api"))
    chain.net.check = lambda: True
    chain.net.check_now = lambda: None
    return chain


class RotationTest(unittest.TestCase):
    def test_circular_from_the_default_key(self):
        c = chain_of(30, default=6)
        self.assertEqual([i for i, _e in c.order()][:3], [6, 7, 8])
        self.assertEqual([i for i, _e in c.order()][-2:], [4, 5])
        self.assertEqual(len(c.order()), 30)

    def test_a_failing_key_moves_on_at_once_and_rests(self):
        c = chain_of(5, default=2)
        tried = []

        def call(entry):
            tried.append(entry["key"])
            if entry["key"] in ("k2", "k3"):
                raise RuntimeError("HTTP 429: rate limited")
            return "ok"
        self.assertEqual(c.rotate(call), "ok")
        self.assertEqual(tried, ["k2", "k3", "k4"])
        tried.clear()
        self.assertEqual(c.rotate(call), "ok")          # resting keys are skipped: straight to k4
        self.assertEqual(tried, ["k4"])
        self.assertEqual(c.working()["key"], "k4")

    def test_cooldown_ends_by_itself_and_the_default_comes_back_first(self):
        c = chain_of(4, default=1)
        c.cool(1, c.entries()[1])
        self.assertEqual(c.order()[0][0], 2)
        self.assertEqual(c.order()[-1][0], 1)           # still tried as a last resort
        later = time.monotonic() + llm.DEFAULT_COOLDOWN_SECONDS + 1
        with mock.patch.object(llm.time, "monotonic", lambda: later):
            self.assertEqual(c.order()[0][0], 1)
        self.assertLess(llm.DEFAULT_COOLDOWN_SECONDS, llm.COOLDOWN_SECONDS)
        self.assertTrue(120 <= llm.DEFAULT_COOLDOWN_SECONDS and llm.COOLDOWN_SECONDS <= 300)

    def test_one_key_at_a_time(self):
        c = chain_of(3)
        calls = []
        c.rotate(lambda e: calls.append(e["key"]) or "ok")
        self.assertEqual(calls, ["k0"])

    def test_every_key_failing_raises(self):
        c = chain_of(3)
        with self.assertRaises(llm.LLMError):
            c.rotate(lambda e: (_ for _ in ()).throw(RuntimeError("HTTP 500")))

    def test_a_timeout_rests_the_key(self):
        c = chain_of(2)
        c.rotate(lambda e: (_ for _ in ()).throw(OSError("The read operation timed out")) if e["key"] == "k0" else "ok")
        self.assertEqual(c.working()["key"], "k1")

    def test_voice_uses_only_groq_keys_and_rests_apart_from_text(self):
        c = chain_of(4, default=0, providers={0: "gemini", 2: "xai"})
        seen = []

        def fake(entry, audio, prompt, timeout, language=""):
            seen.append(entry["key"])
            if entry["key"] == "k1":
                raise RuntimeError("HTTP 401: invalid key")
            return "namaste", "hi"
        with mock.patch.object(cloudstt, "transcribe", fake):
            self.assertEqual(cloudstt.transcribe_any(c, np.zeros(16000, np.float32)), ("namaste", "hi"))
        self.assertEqual(seen, ["k1", "k3"])
        self.assertEqual(c.working()["key"], "k0")      # the text AI is not affected by the voice failure
        self.assertEqual(cloudstt.entry_for(c)["key"], "k3")

    def test_startup_check_rests_refused_keys(self):
        c = chain_of(3)

        def fake_list(entry, force=False):
            if entry["key"] == "k0":
                raise RuntimeError("HTTP 401")
            return ["m"]
        with mock.patch.object(llm, "list_models", fake_list):
            c.check_keys()
        self.assertEqual(c.working()["key"], "k1")


if __name__ == "__main__":
    unittest.main()
