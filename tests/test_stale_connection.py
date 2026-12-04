"""A kept-open API connection the server already closed is retried on a fresh one, not given up on."""

import ssl
import unittest
from unittest import mock

from onlyflow import llm


class FakeResponse:
    status = 200

    def read(self):
        return b'{"ok": true}'

    def getheader(self, name, default=""):
        return default


class FakeConn:
    def __init__(self, fail):
        self.fail, self.closed = fail, False

    def request(self, *a, **k):
        if self.fail:
            raise ssl.SSLEOFError(8, "EOF occurred in violation of protocol")

    def getresponse(self):
        return FakeResponse()

    def close(self):
        self.closed = True


class StaleConnectionTest(unittest.TestCase):
    def test_retries_on_fresh_connection(self):
        stale, fresh = FakeConn(True), FakeConn(False)
        conns = iter([(stale, True), (fresh, False)])
        with mock.patch.object(llm, "_take", lambda host, timeout: next(conns)):
            self.assertEqual(llm.post_raw("https://api.example.com/v1", "/x", {}, b"{}", "application/json", 5),
                             b'{"ok": true}')
        self.assertTrue(stale.closed)

    def test_fresh_connection_failure_is_raised(self):
        with mock.patch.object(llm, "_take", lambda host, timeout: (FakeConn(True), False)):
            with self.assertRaises(OSError):
                llm.post_raw("https://api.example.com/v1", "/x", {}, b"{}", "application/json", 5)


if __name__ == "__main__":
    unittest.main()
