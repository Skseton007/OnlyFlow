"""Gemini's retired model is replaced (never by the same retired one), and the Default key is tried first."""

import io
import json
import unittest
from unittest import mock

from onlyflow import llm


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


GONE = ('HTTP 404: [{"error": {"code": 404, "message": "This model models/gemini-2.5-flash is no longer '
        'available to new users."}}]')


class GeminiTest(unittest.TestCase):
    def test_a_listed_but_retired_model_is_skipped(self):
        llm._auto_models.clear()
        listing = {"data": [{"id": "models/gemini-2.5-flash"}, {"id": "models/gemini-3.8-flash"},
                            {"id": "models/text-embedding-004"}]}
        asked = []

        def chat(base_url, key, model, *a, **k):
            asked.append(model)
            if model == "gemini-2.5-flash":
                raise RuntimeError(GONE)
            return "OK"

        entry = {"provider": "gemini", "model": "gemini-2.5-flash", "key": llm.protect_key("k"), "enabled": True}
        with mock.patch.object(llm, "_openai_chat", chat), \
                mock.patch.object(llm.urllib.request, "urlopen",
                                  lambda *a, **k: FakeResponse(json.dumps(listing).encode())):
            self.assertEqual(llm.ask_entry(entry, "s", "u"), "OK")
            self.assertEqual(llm.ask_entry(entry, "s", "u"), "OK")
        self.assertEqual(asked, ["gemini-2.5-flash", "gemini-3.8-flash", "gemini-3.8-flash"])   # remembered

    def test_the_default_model_for_gemini_is_a_current_one(self):
        self.assertEqual(llm.PROVIDERS["gemini"]["model"], "gemini-flash-lite-latest")


class DefaultKeyTest(unittest.TestCase):
    def chain(self, entries):
        return llm.Chain({"api_keys": entries, "ai_source": "api"})

    def key(self, name, **extra):
        return {"provider": "groq", "model": name, "key": llm.protect_key("k-" + name), "enabled": True, **extra}

    def test_default_is_first_then_the_saved_order(self):
        chain = self.chain([self.key("a"), self.key("b", default=True), self.key("c")])
        self.assertEqual([e["model"] for _i, e in chain.active()], ["b", "a", "c"])

    def test_no_default_keeps_the_saved_order(self):
        chain = self.chain([self.key("a"), self.key("b")])
        self.assertEqual([e["model"] for _i, e in chain.active()], ["a", "b"])

    def test_default_answers_first_and_the_next_one_takes_over_when_it_fails(self):
        chain = self.chain([self.key("a"), self.key("b", default=True)])
        calls = []

        def ask(entry, *a, **k):
            calls.append(entry["model"])
            if entry["model"] == "b":
                raise RuntimeError("HTTP 429: rate limited")
            return "answer"

        with mock.patch.object(llm, "ask_entry", ask):
            self.assertEqual(chain.ask("s", "u"), "answer")
            self.assertEqual(calls, ["b", "a"])
            calls.clear()
            chain.ask("s", "u")                   # b is resting after the failure: a answers at once
            self.assertEqual(calls, ["a"])

    def test_a_disabled_default_is_not_used(self):
        chain = self.chain([self.key("a"), self.key("b", default=True, enabled=False)])
        self.assertEqual([e["model"] for _i, e in chain.active()], ["a"])


if __name__ == "__main__":
    unittest.main()
