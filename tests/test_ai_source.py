"""Text AI follows the internet: API keys while online, the local model while offline, or a fixed choice."""

import time
import unittest
from unittest import mock

from onlyflow import llm, netstate


class FakeSettings(dict):
    pass


def chain(mode="auto"):
    key = {"provider": "groq", "model": "", "key": llm.protect_key("gsk_test_123456"), "enabled": True, "base_url": ""}
    return llm.Chain(FakeSettings(api_keys=[key], ai_source=mode))


class AiSourceTest(unittest.TestCase):
    def test_auto_uses_the_api_online_and_the_local_model_offline(self):
        c = chain("auto")
        self.assertEqual(c.hosts(), ["api.groq.com"])
        with mock.patch.object(netstate, "reachable", lambda host, timeout=1.5: False):
            c.net.check()
        self.assertFalse(c.available)
        self.assertEqual(c.current(), llm.LOCAL)
        with mock.patch.object(netstate, "reachable", lambda host, timeout=1.5: True):
            c.net.check()
        self.assertTrue(c.available)
        self.assertIn("Groq", c.current())

    def test_coming_back_online_retries_failed_keys_at_once(self):
        c = chain("auto")
        c._failed_until[0] = time.monotonic() + 300
        with mock.patch.object(netstate, "reachable", lambda host, timeout=1.5: False):
            c.net.check()
        with mock.patch.object(netstate, "reachable", lambda host, timeout=1.5: True):
            c.net.check()
        self.assertIsNotNone(c.working())

    def test_fixed_choices(self):
        self.assertFalse(chain("local").available)
        self.assertEqual(chain("local").hosts(), [])
        c = chain("api")
        with mock.patch.object(netstate, "reachable", lambda host, timeout=1.5: False):
            c.net.check()
        self.assertTrue(c.available)          # "always the API" even when the check says offline

    def test_offline_request_gives_up_at_once(self):
        c = chain("auto")

        def no_network(*a, **k):
            raise RuntimeError("could not connect: [Errno 11001] getaddrinfo failed")
        with mock.patch.object(llm, "ask_entry", no_network), \
                mock.patch.object(netstate, "reachable", lambda host, timeout=1.5: False):
            started = time.perf_counter()
            with self.assertRaises(llm.LLMError):
                c.ask("s", "hello")
            self.assertLess(time.perf_counter() - started, 0.5)
        self.assertFalse(c.net.online)
        self.assertEqual(c._failed_until, {})   # the key is not blocked: it is used again once online


if __name__ == "__main__":
    unittest.main()
