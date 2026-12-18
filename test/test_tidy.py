"""Once at start: files left half written go, old lines of sight in plain text are packed (app.tidy_up)."""
import libpath  # noqa: F401  (lib/ on the path)
import gzip
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    import app
    import areas
except ImportError:
    raise unittest.SkipTest("the app's libraries needed")


class TidyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "missions"
        (self.dir / "drafts").mkdir(parents=True)
        for p in (patch.object(app, "CACHE", self.dir), patch.object(app, "DRAFTS", self.dir / "drafts"),
                  patch.object(areas, "DIR", Path(tmp.name) / "areas"), patch.object(areas, "_metas", None)):
            p.start()
            self.addCleanup(p.stop)

    def test_old_lines_of_sight_are_packed_and_still_open(self):
        old, first = self.dir / ("a" * 16 + ".los.json"), self.dir / ("b" * 16 + ".los.json")
        text = json.dumps({"rays": list(range(5000)), "prof": {}})
        old.write_text(text)
        first.write_text('{"prof": {}}')      # the first versions: never used, left alone
        os.utime(old, (1_750_000_000, 1_750_000_000))
        self.assertEqual(app.read_los("a" * 16).data().decode(), text)
        app.tidy_up()
        self.assertEqual(sorted(f.name for f in self.dir.glob("*.los*")), ["a" * 16 + ".los.json.gz", first.name])
        packed = app.read_los("a" * 16)
        self.assertEqual(packed.data().decode(), text)
        self.assertEqual(packed.path.stat().st_mtime, 1_750_000_000)
        self.assertEqual(gzip.decompress(packed.path.read_bytes()).decode(), text)
        self.assertIsNone(app.read_los("b" * 16))
        app.tidy_up()                          # nothing more to do
        self.assertEqual(packed.data().decode(), text)

    def test_half_written_files_go_unless_they_are_new(self):
        left, now, draft = self.dir / "x.1.los.tmp", self.dir / "y.tmp", self.dir / "drafts" / "z.tmp"
        for f in (left, now, draft):
            f.write_bytes(b"x")
        for f in (left, draft):
            os.utime(f, (time.time() - 7200,) * 2)
        app.tidy_up()
        self.assertEqual([f.exists() for f in (left, now, draft)], [False, True, False])


if __name__ == "__main__":
    unittest.main()
