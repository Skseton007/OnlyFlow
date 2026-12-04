"""Recording mode, summaries, output language, API-key fallback and the MCP server."""

import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

from onlyflow import llm, recsession, textai
from onlyflow.config import DEFAULTS
from onlyflow.recstore import RecordingStore


class FakeSettings(dict):
    pass


def chain_with(keys):
    return llm.Chain(FakeSettings(api_keys=keys))


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        key = self.headers["Authorization"].split()[-1]
        self.server.calls.append((key, body["model"]))
        if key == "empty-balance":
            self.send_response(402)
            self.end_headers()
            self.wfile.write(b'{"error": "no credits left"}')
            return
        answer = self.server.answer(body["messages"][-1]["content"])
        data = json.dumps({"choices": [{"message": {"content": answer}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class ApiKeyFallbackTest(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), _Handler)
        self.server.calls = []
        self.server.answer = lambda text: "answer: " + text
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def key(self, key, enabled=True, model="m1"):
        return {"provider": "custom", "model": model, "key": llm.protect_key(key), "enabled": enabled, "base_url": self.url}

    def test_a_key_without_balance_falls_through_to_the_next_one(self):
        chain = chain_with([self.key("empty-balance"), self.key("good", model="m2")])
        self.assertEqual(chain.ask("s", "hello"), "answer: hello")
        self.assertEqual(self.server.calls, [("empty-balance", "m1"), ("good", "m2")])
        self.assertIn("m2", chain.last_used)
        self.assertIn("402", chain.last_error[0])
        chain.ask("s", "again")                       # the dead key is skipped for a while: the good one goes first
        self.assertEqual(self.server.calls[-1], ("good", "m2"))
        self.assertIn("m2", chain.current())

    def test_keys_switched_off_are_skipped_and_no_key_means_local(self):
        chain = chain_with([self.key("good", enabled=False)])
        self.assertFalse(chain.available)
        self.assertEqual(chain.current(), llm.LOCAL)
        with self.assertRaises(llm.LLMError):
            chain.ask("s", "hello")
        self.assertEqual(self.server.calls, [])

    def test_every_key_failing_raises_so_the_caller_uses_the_local_model(self):
        chain = chain_with([self.key("empty-balance"), self.key("empty-balance")])
        with self.assertRaises(llm.LLMError):
            chain.ask("s", "hello")
        summary, made_by = textai.summarize("The server went down at nine. We fixed it by ten.", "spoken", chain)
        self.assertEqual(made_by, "local")
        self.assertIn("**Main points**", summary)

    def test_keys_are_stored_encrypted(self):
        stored = llm.protect_key("xai-secret-123456")
        self.assertTrue(stored.startswith("dpapi:"))
        self.assertNotIn("secret", stored)
        self.assertEqual(llm.reveal_key(stored), "xai-secret-123456")
        self.assertEqual(llm.mask_key(stored), "…3456")

    def test_polish_keeps_grammar_fixes_and_rejects_a_rewrite(self):
        chain = chain_with([self.key("good")])
        self.server.answer = lambda text: "She doesn't know the answer to this question."
        self.assertEqual(textai.polish("she don't know the answer to this question", "spoken", chain),
                         "She doesn't know the answer to this question.")
        self.server.answer = lambda text: "Sure! Here is a poem about spring and flowers for you."
        self.assertEqual(textai.polish("she don't know the answer to this question", "spoken", chain), "")


class OutputLanguageTest(unittest.TestCase):
    def test_hinglish_writes_hindi_and_bengali_in_roman_letters(self):
        out = textai.to_output("मैं कल office जाऊँगा", "hinglish", None)
        self.assertNotRegex(out, "[ऀ-ॿ]")
        self.assertIn("office", out)
        out = textai.to_output("আমি আজ বাজারে যাব", "hinglish", None)
        self.assertNotRegex(out, "[ঀ-৿]")
        self.assertTrue(out.startswith("ami"), out)

    def test_english_and_spoken_are_left_alone(self):
        self.assertEqual(textai.to_output("I will go tomorrow.", "hinglish", None), "I will go tomorrow.")
        self.assertEqual(textai.to_output("मैं कल जाऊँगा", "spoken", None), "मैं कल जाऊँगा")
        self.assertFalse(textai.needs_conversion("আমি যাব", "bn"))
        self.assertTrue(textai.needs_conversion("আমি যাব", "en"))


class SummaryTest(unittest.TestCase):
    TEXT = ("Today we will learn about photosynthesis. Photosynthesis is the process plants use to make food from "
            "sunlight. It happens in the chloroplast, which contains chlorophyll. The plant takes in carbon dioxide "
            "and water. It gives out oxygen, which is important for all animals. Remember that light is needed for "
            "the first stage. You must submit the homework on photosynthesis by Friday. Does anyone have a question "
            "about the chloroplast? Okay, that is all for today.")

    def test_local_summary_uses_only_sentences_that_were_said(self):
        summary = textai.local_summary(self.TEXT)
        self.assertIn("**Main points**", summary)
        said = {s.strip().lower() for s in textai.split_sentences(self.TEXT)}
        bullets = [line[2:].strip() for line in summary.splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(bullets), 3)
        for bullet in bullets:
            self.assertTrue(any(bullet.lower() in s or s in bullet.lower() for s in said), bullet)
        self.assertIn("homework", summary)

    def test_title_and_corrections(self):
        self.assertEqual(textai.local_title(self.TEXT), "Today we will learn about photosynthesis")
        pairs = textai.corrections("she don't know um the answer", "She doesn't know the answer.")
        self.assertIn(("don't", "doesn't"), pairs)
        self.assertIn(("um", ""), pairs)
        self.assertIn("removed “um”", textai.corrections_text(pairs))


class StoreTest(unittest.TestCase):
    def test_save_search_rename_and_read_only_access(self):
        with tempfile.TemporaryDirectory() as folder:
            store = RecordingStore(Path(folder) / "rec.db")
            rec_id = store.create("laptop sound", "hinglish")
            store.append_transcript(rec_id, "[00:00] photosynthesis makes food")
            store.append_transcript(rec_id, "[00:28] from sunlight")
            store.update(rec_id, title="Biology class", summary="- plants make food", status="ready", seconds=61.0)
            row = store.get(rec_id)
            self.assertEqual(row["transcript"], "[00:00] photosynthesis makes food\n[00:28] from sunlight")
            self.assertEqual(store.search("sunlight photosynthesis")[0]["id"], rec_id)
            self.assertEqual(store.search("volcano"), [])
            self.assertEqual(store.find_by_title("biology")[0]["title"], "Biology class")
            reader = RecordingStore(Path(folder) / "rec.db", readonly=True)
            self.assertEqual(reader.recent(5)[0]["title"], "Biology class")
            self.assertEqual(recsession.raw_pieces_of(row["transcript"]), ["photosynthesis makes food", "from sunlight"])
            self.assertIn("## Summary", recsession.export_text(row))
            store.delete(rec_id)
            self.assertIsNone(store.get(rec_id))
            reader._db.close()
            store._db.close()

    def test_a_recording_cut_short_by_a_crash_keeps_its_transcript(self):
        with tempfile.TemporaryDirectory() as folder:
            store = RecordingStore(Path(folder) / "rec.db")
            a, b = store.create("microphone", "en"), store.create("microphone", "en")
            store.append_transcript(a, "[00:00] hello")
            self.assertEqual(store.recover_interrupted(), 2)
            self.assertEqual((store.get(a)["status"], store.get(b)["status"]), ("ready", "failed"))
            store._db.close()


class _FakeSource(threading.Thread):
    """Feeds 65 s of 'audio' quickly instead of opening a sound device."""

    def __init__(self, kind, microphone, stop):
        super().__init__(daemon=True)
        import queue
        self.kind, self.blocks, self.error, self.device = kind, queue.Queue(), None, "fake " + kind
        self.opened, self._stop_flag = threading.Event(), stop

    def run(self):
        self.opened.set()
        rng = np.random.default_rng(1)
        for _ in range(65 * 4):
            self.blocks.put((rng.standard_normal(recsession.BLOCK) * 0.05).astype(np.float32))
        while not self._stop_flag.is_set():
            time.sleep(0.01)


class SessionTest(unittest.TestCase):
    def test_long_audio_is_cut_into_pieces_transcribed_and_summarized(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(recsession, "_Source", _FakeSource):
            store = RecordingStore(Path(folder) / "rec.db")
            heard, states = [], []
            sentences = iter(["Today we will learn about photosynthesis and how plants make food.",
                              "The plant takes in carbon dioxide and water and gives out oxygen.",
                              "You must submit the homework on photosynthesis by Friday."])

            def transcribe(audio):
                heard.append(audio.size / recsession.RATE)
                return next(sentences), "en"

            settings = {**DEFAULTS, "output_language": "spoken"}
            session = recsession.RecordingSession(store, transcribe, settings, None,
                                                  lambda state, rec_id: states.append(state), ("speaker", "mic"))
            session.start()
            deadline = time.time() + 10
            while len(heard) < 2 and time.time() < deadline:
                time.sleep(0.05)
            session.stop()
            while "ready" not in states and time.time() < deadline:
                time.sleep(0.05)
            self.assertEqual(states, ["recording", "processing", "ready"])
            self.assertEqual(len(heard), 3)
            self.assertTrue(all(20 < seconds <= 28.5 for seconds in heard[:2]), heard)
            self.assertAlmostEqual(sum(heard), 65, delta=0.5)
            row = store.get(session.rec_id)
            self.assertEqual(row["status"], "ready")
            self.assertEqual(row["sources"], "laptop sound + microphone")
            self.assertEqual(len(row["transcript"].splitlines()), 3)
            self.assertTrue(row["transcript"].startswith("[00:00] Today we will learn"))
            self.assertIn("**Main points**", row["summary"])
            self.assertIn("photosynthesis", row["title"].lower())
            self.assertEqual(row["made_by"], "Local model")
            store._db.close()

    def test_quiet_cut_prefers_the_pause(self):
        audio = np.ones(10 * recsession.RATE, np.float32) * 0.3
        audio[int(7.0 * recsession.RATE):int(7.6 * recsession.RATE)] = 0.0
        cut = recsession.quiet_cut(audio) / recsession.RATE
        self.assertTrue(7.0 <= cut <= 7.6, cut)


class McpServerTest(unittest.TestCase):
    def test_tools_read_the_saved_recordings(self):
        import onlyflow_mcp as server
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rec.db"
            store = RecordingStore(path)
            rec_id = store.create("laptop sound", "en")
            store.update(rec_id, title="Biology class", summary="- plants make food", transcript="[00:00] photosynthesis",
                         status="ready", seconds=125.0)
            with mock.patch.object(server, "DB_PATH", path):
                init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                      "params": {"protocolVersion": "2025-06-18"}})
                self.assertEqual(init["result"]["serverInfo"]["name"], "onlyflow")
                self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
                names = [t["name"] for t in server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]]
                self.assertEqual(names, ["list_recordings", "search_recordings", "get_recording", "search_dictations"])

                def call(name, **arguments):
                    reply = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                           "params": {"name": name, "arguments": arguments}})
                    return reply["result"]["content"][0]["text"]

                self.assertIn("Biology class", call("list_recordings"))
                self.assertIn(f"#{rec_id}", call("search_recordings", query="photosynthesis"))
                full = call("get_recording", title="biology")
                self.assertIn("## Summary", full)
                self.assertIn("[00:00] photosynthesis", full)
                self.assertEqual(call("get_recording", id=rec_id, part="summary"), "# Biology class\n\n- plants make food")
                self.assertIn("no recording with id", call("get_recording", id=999))
            store._db.close()


if __name__ == "__main__":
    unittest.main()
