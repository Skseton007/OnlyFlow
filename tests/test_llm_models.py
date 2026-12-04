"""A retired model is replaced by one the key can use."""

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


class RetiredModelTest(unittest.TestCase):
    def test_model_gone_is_recognised(self):
        self.assertTrue(llm._model_gone('HTTP 404: {"error":{"code":"model_not_found"}}'))
        self.assertTrue(llm._model_gone("HTTP 400: The model `x` has been decommissioned"))
        self.assertFalse(llm._model_gone("HTTP 401: invalid api key"))
        self.assertFalse(llm._model_gone("HTTP 402: no credits left"))

    def test_picks_a_chat_model_from_the_list(self):
        listing = {"data": [{"id": "whisper-large-v3"}, {"id": "meta-llama/llama-prompt-guard-2-22m"},
                            {"id": "openai/gpt-oss-20b"}, {"id": "openai/gpt-oss-120b"}]}
        with mock.patch.object(llm.urllib.request, "urlopen",
                               lambda *a, **k: FakeResponse(json.dumps(listing).encode())):
            self.assertEqual(llm._pick_model("https://x/v1", "k", "groq"), "openai/gpt-oss-120b")
            self.assertEqual(llm._pick_model("https://x/v1", "k", "custom"), "openai/gpt-oss-20b")


if __name__ == "__main__":
    unittest.main()
