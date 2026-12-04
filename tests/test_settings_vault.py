"""The user's settings are never lost: dated backups, restore when OnlyFlow starts with factory settings, repair
when settings.json is lost or reset while OnlyFlow runs."""

import json
import tempfile
import unittest
from pathlib import Path

from onlyflow import config

MINE = {"settings_version": 3, "hold_ms": 150,
        "api_keys": [{"provider": "groq", "model": "", "key": "secret-1", "enabled": True, "base_url": ""}],
        "shortcuts": {"push_to_talk": ["alt"], "push_to_talk_more": [["tab"]], "double_tap": True, "hands_free": [],
                      "copy_last": ["alt", "c"], "open_app": ["alt", "v"], "record_toggle": ["alt", "space"]}}


class VaultTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "settings.json"

    def mine(self):
        s = config.Settings(self.path)
        s.data.update(json.loads(json.dumps(MINE)))
        s.save()
        return s

    def backups(self):
        return sorted((self.dir / "backups").glob("settings-*.json"))

    def test_save_keeps_a_dated_backup_only_when_something_changed(self):
        s = self.mine()
        self.assertEqual(len(self.backups()), 1)
        s.save()
        self.assertEqual(len(self.backups()), 1)
        s["hold_ms"] = 200
        self.assertEqual(len(self.backups()), 2)

    def test_factory_settings_on_disk_are_replaced_by_the_backup(self):
        self.mine()
        self.path.write_text(json.dumps({"settings_version": 3}), encoding="utf-8")   # a reset file
        (self.dir / "settings.backup.json").write_text(json.dumps({"settings_version": 3}), encoding="utf-8")
        s = config.Settings(self.path)
        self.assertEqual(len(s["api_keys"]), 1)
        self.assertEqual(s["shortcuts"]["push_to_talk"], ["alt"])
        self.assertIsNotNone(s.restored_from)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["shortcuts"]["copy_last"], ["alt", "c"])

    def test_missing_settings_file_is_restored(self):
        self.mine()
        self.path.unlink()
        (self.dir / "settings.backup.json").unlink()
        s = config.Settings(self.path)
        self.assertEqual(s["api_keys"][0]["key"], "secret-1")
        self.assertTrue(self.path.exists())

    def test_heal_writes_the_running_settings_back(self):
        s = self.mine()
        self.path.write_text("{}", encoding="utf-8")
        self.assertTrue(s.heal())
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["api_keys"][0]["key"], "secret-1")
        self.assertFalse(s.heal())                  # nothing to repair now

    def test_factory_settings_never_overwrite_a_backed_up_user(self):
        self.mine()
        fresh = config.Settings(self.path)
        fresh.data = json.loads(json.dumps(config.DEFAULTS))     # something reset the running settings
        before = self.path.read_text(encoding="utf-8")
        fresh.save()
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_a_new_user_with_nothing_saved_starts_with_the_factory_settings(self):
        s = config.Settings(self.path)
        self.assertEqual(s["shortcuts"]["push_to_talk"], ["tab"])
        self.assertIsNone(s.restored_from)


if __name__ == "__main__":
    unittest.main()
