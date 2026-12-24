"""Fixes from the review of 0.604 (server side): the demo flight with a check it cannot fly."""
import libpath  # noqa: F401  (lib/ on the path)
import io
import threading
import time
import unittest
from unittest.mock import patch

try:
    import numpy  # noqa: F401
    import shapely  # noqa: F401
except ImportError:
    raise unittest.SkipTest("numpy and shapely needed")

import app


class DemoFlightTest(unittest.TestCase):
    def test_a_check_it_cannot_fly_is_said_once_and_the_app_goes_on(self):
        """--demo without --window flies in the main thread: an error there ended uavmap without a word."""
        out = io.StringIO()
        old = {"pts": [{"lat": 1, "lon": 2, "obs": 3}], "wps": [], "total": 100, "home": None}   # only obs: an old one
        nap = time.sleep
        with patch("sys.stdout", out), patch.object(app, "current", old), patch.object(app.time, "sleep", lambda s: nap(0.01)):
            t = threading.Thread(target=app.demo_flight, daemon=True)
            t.start()
            nap(0.3)
            self.assertTrue(t.is_alive())
            self.assertEqual(out.getvalue().count("Demo flight: this mission cannot be flown"), 1)
            app.current = {"pts": None, "wps": [], "total": 0, "home": None}   # another one: said too
            nap(0.3)
            self.assertTrue(t.is_alive())
            self.assertEqual(out.getvalue().count("Demo flight: this mission cannot be flown"), 2)


if __name__ == "__main__":
    unittest.main()


class WindowsIconTest(unittest.TestCase):
    """Files dropped on the icons of uavmap.exe and uavmap-standalone.exe (packaging/windows/uavmap_win.py)."""
    def setUp(self):
        import sys
        sys.path.insert(0, str(libpath.ROOT / "packaging" / "windows"))
        self.addCleanup(sys.path.remove, str(libpath.ROOT / "packaging" / "windows"))
        import uavmap_win
        self.win, self.did, self.patches = uavmap_win, [], {}
        for name in ("console", "pause", "standalone", "build_city", "sign_in"):
            p = self.patches[name] = patch.object(uavmap_win, name, lambda *a, name=name: self.did.append((name, a)))
            p.start()
            self.addCleanup(p.stop)

    def run_main(self, *args, standalone=True):
        self.did.clear()
        with patch.object(self.win, "STANDALONE", standalone), patch("sys.argv", ["uavmap.exe", *args]):
            self.win.main()
        return self.did

    def test_a_mission_dropped_on_the_standalone_icon_opens_its_window(self):
        """It opened a console and the browser (never for the standalone version, the user's choice), or failed."""
        self.assertEqual(self.run_main(r"C:\flights\route.mission"), [("standalone", ([],))])
        self.assertEqual(self.run_main(r"C:\flights\route.mission", "--port", "8770"), [("standalone", (["--port", "8770"],))])
        self.assertEqual(self.run_main(r"C:\data\tejido.shp"), [("console", ()), ("build_city", (r"C:\data\tejido.shp",))])
        self.assertEqual(self.run_main("--sign-in"), [("console", ()), ("sign_in", ())])

    def test_building_data_dropped_while_uavmap_runs(self):
        """Windows does not replace the open file: it failed after minutes, and the window closed at once."""
        self.patches["build_city"].stop()
        out = io.StringIO()
        with patch.object(self.win, "up", lambda port: True), patch("sys.stdout", out), \
                patch.dict("sys.modules", {"build_city": None}):   # (not even read)
            self.win.build_city(r"C:\data\tejido.zip")
        self.assertIn("uavmap is running", out.getvalue())
        self.assertEqual(self.did, [("pause", ())])
