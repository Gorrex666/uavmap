"""A newer line-of-sight request from the same page stops the older one."""
import libpath  # noqa: F401  (lib/ on the path)
import threading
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
import los_profiles
import los_settings

MISSION = (Path(__file__).resolve().parent.parent / "demo" / "demo_flight.mission").read_text()


def slow_line_of_sight(text, fake=False, home=None, progress=None, **alts):
    """Reports progress every 10 ms for 0.5 s, like a long check."""
    for k in range(50):
        progress("profiles", k, 50)
        time.sleep(0.01)
    return {"rays": [], "prof": los_profiles.Profiles(5.0), "home_pt": {"lat": 0, "lon": 0}, "info": {}}


class StopTest(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(app, "args", Namespace(fake_obstacles=True, preset="AUTO", project=None)),
                  patch.object(analysis, "CITY", None),
                  patch.object(los_settings, "get", lambda: los_settings.parse("")),
                  patch.object(analysis, "line_of_sight", slow_line_of_sight)):
            p.start()
            self.addCleanup(p.stop)
        app.los_latest.clear()

    def run_two(self, first_page, second_page):
        got = {}

        def ask(name, page, wait):
            time.sleep(wait)
            try:
                app.compute("/api/los", {"mission": MISSION, "page": page})
                got[name] = "done"
            except analysis.Stopped:
                got[name] = "stopped"
        a = threading.Thread(target=ask, args=("first", first_page, 0))
        b = threading.Thread(target=ask, args=("second", second_page, 0.15))
        a.start(); b.start(); a.join(); b.join()
        return got

    def test_the_same_page_asking_again_stops_the_old_check(self):
        self.assertEqual(self.run_two("p1", "p1"), {"first": "stopped", "second": "done"})
        self.assertEqual(app.los_latest, {})           # nothing left behind
        self.assertIsNone(app.los_progress["stage"])

    def test_another_page_does_not_stop_it(self):
        self.assertEqual(self.run_two("p1", "p2"), {"first": "done", "second": "done"})

    def test_without_a_page_id_nothing_is_stopped(self):
        self.assertEqual(self.run_two("", ""), {"first": "done", "second": "done"})

    def test_tabs_poll_their_own_active_job(self):
        with app.los_job("first") as first:
            first("rays", 3, 12)
            with app.los_job("second") as second:
                second("profiles", 5, 10)
                first("rays", 4, 12)
                self.assertEqual(app.progress_for("first")["done"], 4)
                self.assertEqual(app.progress_for("second")["stage"], "profiles")
                self.assertIsNone(app.progress_for("unrelated")["stage"])
            self.assertIsNone(app.progress_for("second")["stage"])
            self.assertEqual(app.progress_for("first")["stage"], "rays")
        self.assertIsNone(app.progress_for("first")["stage"])

    def test_progress_shows_the_newest_check(self):
        seen = []
        orig = slow_line_of_sight

        def watch(*a, **k):
            seen.append(app.los_progress["owner"])
            return orig(*a, **k)
        with patch.object(analysis, "line_of_sight", watch):
            self.run_two("p1", "p1")
        self.assertEqual(len(seen), 2)
        self.assertEqual(app.los_progress["stage"], None)


if __name__ == "__main__":
    unittest.main()
