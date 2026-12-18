"""Automatic precision: 2 m rays on any route length; only the work limit spreads them."""
import libpath  # noqa: F401  (lib/ on the path)
import math
import unittest
from unittest.mock import patch

try:
    import numpy  # noqa: F401
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed")

import analysis
import los_settings


def straight(km, lat=-34.6, lon=-58.45):
    """A mission: home at the start, one straight leg east of km kilometres."""
    dlon = km * 1000 / (111320 * math.cos(math.radians(lat)))
    return [{"lat": lat, "lon": lon, "alt": 60, "p3": 0}, {"lat": lat, "lon": lon + dlon, "alt": 60, "p3": 0}]


class AutomaticTest(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(analysis, "CITY", None),   # no city data: uniform rays
                  patch.object(los_settings, "get", lambda: los_settings.parse(""))):   # default settings
            p.start()
            self.addCleanup(p.stop)

    def rays(self, km, preset="AUTO"):
        analysis.set_preset(preset)
        wps = straight(km)
        pts, total = analysis.sample_route(wps)
        h0 = {"lat": wps[0]["lat"], "lon": wps[0]["lon"]}
        chosen, info = analysis.make_rays(h0, pts, total)
        return chosen, info, total, analysis.rays_work(analysis.ray_lengths(h0, pts), chosen)

    def test_old_names_open_automatic(self):
        for old in ("LOW", "MID", "HIGH", "EXTREME", "LITE", "BALANCED", "PRECISE"):
            analysis.set_preset(old)
            self.assertEqual(analysis.P.name(), "AUTO")
        self.assertEqual(list(analysis.PRESETS), ["AUTO", "CUSTOM"])
        self.assertTrue(analysis.preset_values("AUTO")["fit_work"])
        self.assertFalse(analysis.preset_values("CUSTOM")["fit_work"])

    def test_two_metre_rays_whatever_the_route_length(self):
        for km in (3, 12, 30):
            chosen, info, total, _ = self.rays(km)
            self.assertEqual(info["step_m"], 2.0, km)       # was: wider past 10 km on Mid
            self.assertFalse(info["widened"])
            self.assertAlmostEqual(len(chosen), total / 2, delta=3)

    def test_too_much_work_spreads_rays_just_enough(self):
        _, _, _, work = self.rays(12)
        with patch.object(analysis, "WORK_LIMIT", work // 2):
            chosen, info, _, fitted = self.rays(12)
        self.assertTrue(info["widened"])
        self.assertLessEqual(fitted, work // 2)
        self.assertGreater(fitted, work // 2 * 0.8)        # not much more spread than needed
        self.assertGreater(info["step_m"], 3.5)
        self.assertLess(info["step_m"], 5)

    def test_custom_keeps_its_own_route_length(self):
        _, info, _, _ = self.rays(30, "CUSTOM")              # Custom: full_km from config.ini (10)
        self.assertGreater(info["step_m"], 5)
        self.assertFalse(info["widened"])


if __name__ == "__main__":
    unittest.main()
