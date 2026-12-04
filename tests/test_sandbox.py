"""OnlyFlow data left in an app container is taken over by a normal start, never mixed the wrong way."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from onlyflow import sandbox


class SandboxImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.local = self.tmp / "Local"
        self.data = self.tmp / "Roaming" / "OnlyFlow"
        self.box = self.local / "Packages" / "Claude_x" / "LocalCache" / "Roaming" / "OnlyFlow"
        self.box.mkdir(parents=True)
        self.data.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.local)})
        self.env.start()
        self.pkg = mock.patch.object(sandbox, "in_package", return_value=False)
        self.pkg.start()

    def tearDown(self):
        self.env.stop()
        self.pkg.stop()

    def write(self, folder, keys, age):
        p = folder / "settings.json"
        p.write_text(json.dumps({"keys": keys, "api_keys": [{"key": "k"}] * keys}), encoding="utf-8")
        t = time.time() - age
        os.utime(p, (t, t))

    def test_newer_container_data_is_imported_and_old_kept(self):
        self.write(self.data, 0, 3600)
        self.write(self.box, 6, 10)
        (self.box / "history.db").write_bytes(b"new history")
        self.assertIsNotNone(sandbox.import_newer(self.data))
        self.assertEqual(json.loads((self.data / "settings.json").read_text())["keys"], 6)
        self.assertEqual((self.data / "history.db").read_bytes(), b"new history")
        self.assertTrue(any(p.name.startswith("OnlyFlow.before-import-") for p in self.data.parent.iterdir()))
        self.assertFalse(self.box.exists())          # renamed: never read again

    def test_older_container_data_is_only_set_aside(self):
        self.write(self.data, 6, 10)
        self.write(self.box, 0, 3600)
        sandbox.import_newer(self.data)
        self.assertEqual(json.loads((self.data / "settings.json").read_text())["keys"], 6)
        self.assertFalse(self.box.exists())

    def test_container_with_keys_beats_a_just_touched_empty_file(self):
        self.write(self.box, 6, 3600)
        self.write(self.data, 0, 5)        # written a moment ago by a start that loaded old settings
        sandbox.import_newer(self.data)
        self.assertEqual(json.loads((self.data / "settings.json").read_text())["keys"], 6)

    def test_nothing_to_do(self):
        self.write(self.data, 6, 10)
        self.assertIsNone(sandbox.import_newer(self.data))

    def test_contained_copy_never_imports(self):
        with mock.patch.object(sandbox, "in_package", return_value=True):
            self.write(self.data, 0, 3600)
            self.write(self.box, 6, 10)
            self.assertIsNone(sandbox.import_newer(self.data))


if __name__ == "__main__":
    unittest.main()
