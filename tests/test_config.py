import json
import tempfile
import unittest
from pathlib import Path

from onlyflow.config import DEFAULTS, Settings


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "settings.json"

    def test_a_corrupted_file_falls_back_to_defaults_and_is_kept_aside(self):
        self.path.write_text("{ not json", encoding="utf-8")
        s = Settings(self.path)
        self.assertEqual(s["shortcuts"]["push_to_talk"], DEFAULTS["shortcuts"]["push_to_talk"])
        self.assertTrue((self.dir / "settings.json.broken").exists())
        s["hold_ms"] = 250                       # saving works and does not touch the kept copy
        self.assertEqual((self.dir / "settings.json.broken").read_text(encoding="utf-8"), "{ not json")

    def test_old_files_are_migrated_and_new_defaults_filled_in(self):
        self.path.write_text(json.dumps({"microphone": 1, "language": "bn", "hold_ms": 200}), encoding="utf-8")
        s = Settings(self.path)
        self.assertIsNone(s["microphone"])       # a device index is not stable; Automatic is used
        self.assertEqual(s["languages"], ["bn"])
        self.assertEqual(s["hold_ms"], 200)
        self.assertEqual(s["idle_minutes_ac"], DEFAULTS["idle_minutes_ac"])

    def test_version_4_moves_the_voice_to_api_mode_and_the_battery_timer_to_15(self):
        self.path.write_text(json.dumps({"settings_version": 3, "cloud_stt": "cpu", "idle_minutes_battery": 2,
                                         "hold_ms": 250}), encoding="utf-8")
        s = Settings(self.path)
        self.assertEqual(s["cloud_stt"], "api")
        self.assertEqual(s["idle_minutes_battery"], 15)
        self.path.write_text(json.dumps({"settings_version": 3, "cloud_stt": "off", "idle_minutes_battery": 5,
                                         "hold_ms": 250}), encoding="utf-8")
        s = Settings(self.path)
        self.assertEqual(s["cloud_stt"], "off")          # a choice the user made is kept
        self.assertEqual(s["idle_minutes_battery"], 5)

    def test_changes_survive_a_reload(self):
        s = Settings(self.path)
        s["shortcuts"] = {"push_to_talk": ["alt"], "double_tap": True, "hands_free": ["f9"]}
        s["idle_minutes_ac"] = 15
        again = Settings(self.path)
        self.assertEqual(again["shortcuts"]["push_to_talk"], ["alt"])
        self.assertEqual(again["idle_minutes_ac"], 15)

    def test_nested_settings_keep_new_keys_added_later(self):
        self.path.write_text(json.dumps({"cleanup": {"fillers": False}}), encoding="utf-8")
        s = Settings(self.path)
        self.assertFalse(s["cleanup"]["fillers"])          # the user's choice is kept
        self.assertTrue(s["cleanup"]["structure"])         # keys added by newer versions get their defaults
        self.assertTrue(s["cleanup"]["emphasis"])


class SurvivesRestartTest(unittest.TestCase):
    def test_a_damaged_settings_file_is_restored_from_the_backup(self):
        import tempfile
        from pathlib import Path
        from onlyflow.config import Settings
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            s = Settings(path)
            s["shortcuts"] = {**s["shortcuts"], "push_to_talk": ["alt"]}
            s["languages"] = ["en", "hinglish"]
            self.assertTrue(s.backup_path.exists())
            path.write_text('{"shortcuts": {"push_to', encoding="utf-8")      # cut off mid-write
            again = Settings(path)
            self.assertEqual(again["shortcuts"]["push_to_talk"], ["alt"])
            self.assertEqual(again["languages"], ["en", "hinglish"])
            path.unlink()
            self.assertEqual(Settings(path)["languages"], ["en", "hinglish"])


if __name__ == "__main__":
    unittest.main()
