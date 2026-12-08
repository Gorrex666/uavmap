"""Saved route checks: re-checks while editing are drafts, only the newest are kept; the list
reads small files, not every saved check."""
import json
import os
import re
import tempfile
import time
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

try:
    import numpy  # noqa: F401
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed")

import analysis
import app
import los_settings

MISSION = Path(__file__).resolve().parent.parent / "demo" / "demo_flight.mission"


def moved(text, n):
    """The mission with WP1 moved a little: another mission for the cache."""
    return re.sub(r'lat="(-34\.5690000)"', f'lat="{-34.5690 - n * 1e-5:.7f}"', text, count=1)


class SavedChecksTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        cache = Path(d.name) / "missions"
        real = analysis.analyze
        for p in (patch.object(app, "CACHE", cache), patch.object(app, "DRAFTS", cache / "drafts"),
                  patch.object(app, "args", Namespace(fake_obstacles=False, preset="AUTO", project=None)),
                  patch.object(app, "EE", {"project": None, "problem": None}),
                  patch.object(app, "ee_changed", lambda: False),
                  patch.object(analysis, "CITY", None),
                  patch.object(los_settings, "get", lambda: los_settings.parse("")),
                  # made-up heights, saved as if real (the app never saves them itself)
                  patch.object(analysis, "analyze",
                               lambda text, fake=False, home=None, mission=1: real(text, True, home, mission))):
            p.start()
            self.addCleanup(p.stop)
        self.cache = cache
        self.text = MISSION.read_text()

    def check(self, text, draft=False):
        return app.compute("/api/analyze", {"mission": text, "preset": "AUTO", "draft": draft})

    def files(self, folder):
        return sorted(f.name for f in folder.glob("*.json") if not f.name.endswith(".meta.json")) \
            if folder.is_dir() else []

    def test_edit_rechecks_are_drafts_and_only_the_newest_stay(self):
        self.check(self.text)                                  # the mission as opened
        for n in range(1, app.KEEP_DRAFTS + 6):                # then many edits
            self.check(moved(self.text, n), draft=True)
            time.sleep(0.01)
        self.assertEqual(len(self.files(self.cache)), 1)
        self.assertEqual(len(self.files(self.cache / "drafts")), app.KEEP_DRAFTS)
        listed = app.saved_missions()
        self.assertEqual(len(listed), app.KEEP_DRAFTS + 1)
        self.assertEqual(sum(m["label"].endswith("(edited)") for m in listed), app.KEEP_DRAFTS)
        self.assertTrue(listed[0]["label"].endswith("(edited)"))   # newest first

    def test_opening_a_draft_as_a_mission_keeps_it(self):
        self.check(moved(self.text, 1), draft=True)
        self.assertEqual(len(self.files(self.cache / "drafts")), 1)
        self.check(moved(self.text, 1))                         # the same mission, opened: reused
        self.assertEqual(len(self.files(self.cache)), 1)
        self.assertEqual(self.files(self.cache / "drafts"), [])
        stem = self.files(self.cache)[0][:-5]
        self.assertIsNotNone(app.saved_file(stem))

    def test_the_list_reads_the_small_file_not_the_check(self):
        self.check(self.text)
        (f,) = [f for f in self.cache.glob("*.json") if not f.name.endswith(".meta.json")]
        f.write_text("not read for the list")                   # only the small .meta.json is
        (m,) = app.saved_missions()
        self.assertRegex(m["label"], r"\d\.\d\d km  5 WPs  AUTO$")

    def test_checks_saved_before_get_their_small_file_once(self):
        self.check(self.text)
        (meta,) = self.cache.glob("*.meta.json")
        meta.unlink()
        (m,) = app.saved_missions()
        self.assertTrue(meta.is_file())
        self.assertIn("5 WPs", m["label"])


if __name__ == "__main__":
    unittest.main()
