"""Saved route checks: re-checks while editing are drafts, only the newest are kept; the list
reads small files, not every saved check."""
import libpath  # noqa: F401  (lib/ on the path)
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
    import numpy as np
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed")

import analysis
import app
import areas
import city
import los_settings
import route_file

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
        return sorted(f.name for f in app.check_files(folder)) if folder.is_dir() else []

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
        stem = Path(self.files(self.cache)[0]).stem
        self.assertIsNotNone(app.saved_file(stem))

    def test_the_list_reads_the_small_file_not_the_check(self):
        self.check(self.text)
        (f,) = app.check_files(self.cache)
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

    def test_saved_checks_preserve_the_document_and_selected_mission(self):
        items = self.text[self.text.index("  <missionitem"):self.text.index("</mission>")]
        both = self.text.replace("</mission>", items + "</mission>")
        edited = self.text.replace("</mission>", items.replace('alt="72"', 'alt="73"') + "</mission>")
        self.check(both)
        self.assertEqual(self.check(edited)["text"], edited)
        second = app.compute("/api/analyze", {"mission": both, "mission_no": 2})
        self.assertEqual(second["mission"], 2)
        saved = [app.read_check(self.cache / name) for name in self.files(self.cache)]
        self.assertEqual({(m["text"], m["mission"]) for m in saved}, {(both, 1), (edited, 1), (both, 2)})

    def test_checks_saved_as_text_still_open(self):
        new = self.check(self.text)
        (f,) = app.check_files(self.cache)
        text = json.dumps(route_file.plain(app.read_check(f)))          # as 0.586 wrote it
        f.unlink()
        old = f.with_suffix(".json")
        old.write_text(text)
        self.assertEqual(app.saved_file(f.stem), old)
        self.assertEqual(app.read_check(old), new)
        with patch.object(analysis, "analyze", side_effect=AssertionError("checked again")):
            self.assertEqual(self.check(self.text), new)
        self.assertEqual(len(app.saved_missions()), 1)
        # the oldest ones had one height per sample, without saying from where: the page reads them as they are
        m = json.loads(text)
        m["pts"] = [{k: p[k] for k in ("leg", "t", "d", "lat", "lon", "strip")} | {"obs": 12.5} for p in m["pts"]]
        old.write_text(json.dumps(m))
        self.assertEqual(app.read_check(old), m)

    def test_clear_all(self):
        self.assertEqual(app.clear_missions(), {"missions": 0, "bytes": 0, "kept": 0})   # no folder yet
        self.check(self.text)
        self.check(moved(self.text, 1), draft=True)
        real = analysis.line_of_sight
        with patch.object(app, "save_los", lambda los: None), \
                patch.object(analysis, "line_of_sight", lambda text, **k: real(text, **{**k, "fake": True})):   # its file is still being written
            app.compute("/api/los", {"mission": self.text, "preset": "AUTO", "page": "p"})
        for name in ("a.los.gz", "b.los.json.gz", "c.los-link", "drafts/d.los.gz"):
            (self.cache / name).write_bytes(b"12345")
        other = self.cache / "notes.txt"                                # not the app's: it stays
        other.write_text("mine")
        there = sorted(self.cache.rglob("*"))
        say = app.clear_missions(ask=True)
        self.assertEqual((say["missions"], say["kept"]), (2, 0))
        self.assertGreater(say["bytes"], 10_000)
        self.assertEqual(sorted(self.cache.rglob("*")), there)           # only asked
        (los,) = app.unsaved.values()
        self.assertEqual(app.clear_missions(), say)
        app.save_los(los)                                               # the writer comes to it later: not written
        self.assertEqual([f for f in self.cache.rglob("*") if f.is_file()], [other])
        self.assertEqual(app.saved_missions(), [])
        self.assertEqual((app.unsaved, len(analysis.LOS_MEMO.d), len(analysis.ROUTE_MEMO.d), len(analysis.PLANS)), ({}, 0, 0, 0))
        self.check(self.text)                                           # and it goes on as usual
        self.assertEqual(len(app.saved_missions()), 1)

    def test_clear_all_keeps_a_file_in_use(self):
        self.check(self.text)
        (f,) = app.check_files(self.cache)
        unlink = Path.unlink

        def busy(path, *a, **k):
            if path == f:
                raise PermissionError("in use")   # Windows
            unlink(path, *a, **k)
        with patch.object(Path, "unlink", busy):
            self.assertEqual(app.clear_missions()["kept"], 1)
        self.assertEqual(len(app.saved_missions()), 1)
        self.assertEqual(app.clear_missions()["kept"], 0)
        self.assertEqual(app.saved_missions(), [])

    def test_cache_tracks_downloaded_areas_and_city_ground(self):
        # The two ground grids have the same shape and sum, but heights at these points differ.
        def ground(values):
            return city.Ground(np.array([values], dtype=np.float32), -58.5, -34.5, 0.00025)

        buildings = Namespace(source="test", stamp="same buildings", bbox=(1, 2, 3, 4), ground=ground([1, 2]))
        none = np.zeros(0)
        result = {"home_pt": {"src": "test"}, "wps": [], "total": 0, "pts": route_file.Points(none, none, none, none, none)}
        with patch.object(analysis, "CITY", buildings), patch.object(analysis, "analyze", return_value=result) as run, \
                patch.object(areas, "usable", return_value=[]) as areas_list:
            self.check(self.text)
            self.check(self.text)
            self.assertEqual(run.call_count, 1)
            areas_list.return_value = [{"id": "new download"}]
            self.check(self.text)
            buildings.ground = ground([2, 1])
            self.check(self.text)
            self.assertEqual(run.call_count, 3)
            areas_list.return_value = []
            self.check(self.text)
            self.assertEqual(run.call_count, 4)
            buildings.ground = ground([1, 2])
            self.check(self.text)
            self.assertEqual(run.call_count, 4)


@unittest.skipUnless(os.name == "posix", "the Linux installer")
class InstallCountTest(unittest.TestCase):
    def test_the_installer_counts_what_the_list_shows(self):
        """packaging/linux/1install.sh says how many saved missions there are: .check files since 0.587, and a
        mission named like 'close...' is one too."""
        import subprocess
        script = (Path(__file__).resolve().parent.parent / "packaging" / "linux" / "1install.sh").read_text()
        line = next(x for x in script.splitlines() if x.startswith("[ -d missions ]"))
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "missions"
            (folder / "drafts").mkdir(parents=True)
            for name in ("a_1.check", "a_1.meta.json", "a_1.los.gz", "a_1.los-link", "close_2.check", "old.json",
                         "old.meta.json", "old.los.json.gz", "close_old.json", "drafts/b_3.check"):
                (folder / name).write_text("")
            out = subprocess.run(["sh", "-c", line], cwd=d, capture_output=True, text=True).stdout
            self.assertEqual(out.split(":")[1].split()[0], str(len(app.check_files(folder))))
            self.assertIn("Saved missions: 4 ", out)


if __name__ == "__main__":
    unittest.main()
