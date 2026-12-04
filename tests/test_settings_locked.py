"""A settings file that is locked for a while (right after Windows logs in) is waited for, and if it stays locked
the defaults are used for the session but never saved over the user's settings."""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from onlyflow import config


class LockedSettingsTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "settings.json"
        mine = {"settings_version": 3, "api_keys": [{"provider": "groq", "key": "x"}],
                "shortcuts": {"push_to_talk": ["alt"]}}
        self.text = json.dumps(mine)
        self.path.write_text(self.text, encoding="utf-8")

    def test_waits_for_a_briefly_locked_file(self):
        real = Path.read_text
        unlock_at = time.monotonic() + 1.0

        def read_text(p, *a, **k):
            if time.monotonic() < unlock_at:
                raise PermissionError("locked")
            return real(p, *a, **k)

        with mock.patch.object(Path, "read_text", read_text):
            s = config.Settings(self.path)
        self.assertFalse(s.locked)
        self.assertEqual(len(s["api_keys"]), 1)
        self.assertEqual(s["shortcuts"]["push_to_talk"], ["alt"])

    def test_still_locked_never_overwrites(self):
        with mock.patch.object(config, "LOCKED_WAIT", 0.5), \
                mock.patch.object(Path, "read_text", side_effect=PermissionError("locked")):
            s = config.Settings(self.path)
        self.assertTrue(s.locked)
        s["hold_ms"] = 999                      # would save; must not touch the file
        self.assertEqual(self.path.read_text(encoding="utf-8"), self.text)
        self.assertTrue(self.path.exists())
        self.assertFalse((self.dir / "settings.json.broken").exists())


if __name__ == "__main__":
    unittest.main()
