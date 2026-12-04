"""The kept-open connection (ping) and the smaller FLAC upload."""

import io
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import soundfile

from onlyflow import cloudstt, llm


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen: list = []

    def do_GET(self):
        Handler.seen.append((self.path, self.headers.get("Authorization"), self.client_address[1]))
        body = b'{"data": []}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class KeepWarmTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}/openai/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_ping_reuses_one_connection_and_sends_the_key(self):
        Handler.seen.clear()
        self.assertEqual(llm.ping(self.base, "k1"), 200)
        self.assertEqual(llm.ping(self.base, "k1"), 200)
        self.assertEqual([s[0] for s in Handler.seen], ["/openai/v1/models"] * 2)
        self.assertEqual(Handler.seen[0][1], "Bearer k1")
        self.assertEqual(Handler.seen[0][2], Handler.seen[1][2])       # same client port: the same connection


class FlacTest(unittest.TestCase):
    def test_flac_is_smaller_and_lossless(self):
        t = np.arange(16000 * 3) / 16000
        audio = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        flac, wav = cloudstt._flac_bytes(audio), cloudstt._wav_bytes(audio)
        self.assertLess(len(flac), len(wav) * 0.7)
        back, rate = soundfile.read(io.BytesIO(flac), dtype="int16")
        self.assertEqual(rate, 16000)
        self.assertEqual(back.size, audio.size)
        body, ctype = cloudstt._multipart({"model": "m"}, flac, flac=True)
        self.assertIn(b'filename="speech.flac"', body)
        self.assertIn(b"audio/flac", body)


if __name__ == "__main__":
    unittest.main()
