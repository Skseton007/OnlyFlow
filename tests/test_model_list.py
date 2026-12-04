"""After a key is added, every model it can use is listed to choose from."""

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


class ModelListTest(unittest.TestCase):
    def entry(self, provider="gemini"):
        return {"provider": provider, "model": "", "key": llm.protect_key("k-" + provider), "enabled": True}

    def test_lists_chat_models_best_first_without_speech_or_image_models(self):
        llm._models_cache.clear()
        listing = {"data": [{"id": "models/gemini-3.8-flash-tts"}, {"id": "models/gemini-3.8-flash"},
                            {"id": "models/gemini-flash-lite-latest"}, {"id": "models/gemini-3.1-flash-image"},
                            {"id": "models/gemini-omni-flash-preview"}, {"id": "models/text-embedding-004"},
                            {"id": "models/gemini-2.5-flash"}]}
        with mock.patch.object(llm.urllib.request, "urlopen",
                               lambda *a, **k: FakeResponse(json.dumps(listing).encode())):
            names = llm.list_models(self.entry())
        self.assertEqual(names[0], "gemini-flash-lite-latest")
        self.assertIn("gemini-3.8-flash", names)
        self.assertIn("gemini-2.5-flash", names)
        self.assertFalse([n for n in names if "tts" in n or "image" in n or "embedding" in n or "omni" in n])

    def test_needs_a_key_and_reports_a_wrong_key(self):
        with self.assertRaises(RuntimeError):
            llm.list_models({"provider": "groq", "key": ""})
        llm._models_cache.clear()

        def deny(*a, **k):
            raise llm.urllib.error.HTTPError("u", 401, "no", {}, None)

        with mock.patch.object(llm.urllib.request, "urlopen", deny):
            with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
                llm.list_models(self.entry("groq"))

    def test_the_answer_is_cached(self):
        llm._models_cache.clear()
        calls = []

        def fake(*a, **k):
            calls.append(1)
            return FakeResponse(json.dumps({"data": [{"id": "openai/gpt-oss-120b"}]}).encode())

        with mock.patch.object(llm.urllib.request, "urlopen", fake):
            llm.list_models(self.entry("groq"))
            llm.list_models(self.entry("groq"))
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
