"""native/fast.c gives the same numbers as numpy (fast.py): every height of the line of sight, the
choice of rays, the route check, downloaded areas. Skipped where there is no library for this
computer, except on 64-bit Linux, where it is part of the app."""
import libpath  # noqa: F401  (lib/ on the path)
import io
import json
import math
import os
import platform
import random
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed") from None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analysis
import areas
import city
import fast
import los_profiles
import los_settings
import rays
import route_file
from test_strip_many import KY, LAT0, LON0, ll, make_city

HERE_BY_DEFAULT = sys.platform == "linux" and platform.machine() == "x86_64" and sys.maxsize > 2 ** 32


def mission(points, alt=60):
    """points: metres from the test city's corner."""
    items = "".join(f'<missionitem no="{n}" action="WAYPOINT" lat="{ll(x, y)[1]:.7f}" lon="{ll(x, y)[0]:.7f}" alt="{alt}" '
                    f'parameter1="0" parameter2="0" parameter3="0" flag="{165 if n == len(points) else 0}"/>'
                    for n, (x, y) in enumerate(points, 1))
    return f"<mission>{items}</mission>"


class LibraryTest(unittest.TestCase):
    @unittest.skipUnless(HERE_BY_DEFAULT, "only 64-bit Linux has its library in the repository")
    def test_the_library_is_there_and_made_from_this_source(self):
        with patch.dict(os.environ, {"UAVMAP_NO_FAST": ""}):
            self.assertIsNotNone(fast.lib(), f"{fast.note()}: run python3 fast.py build")

    def test_one_from_another_source_or_missing_is_not_used(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"UAVMAP_NO_FAST": ""}):
            other = Path(d) / "fast.c"
            other.write_text("/* changed */")
            for p in (patch.object(fast, "SOURCE", other), patch.object(fast, "library", lambda: Path(d) / "none.so")):
                with p, patch.dict(fast.SAVED, {"lib": None, "note": None}):
                    self.assertIsNone(fast.lib())
                    self.assertTrue(fast.note())

    def test_it_can_be_switched_off(self):
        with patch.dict(os.environ, {"UAVMAP_NO_FAST": "1"}):
            self.assertIsNone(fast.lib())


class SameNumbersTest(unittest.TestCase):
    def setUp(self):
        if not fast.lib():
            self.skipTest(f"no library for this computer ({fast.note()})")
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.rnd = random.Random(11)
        self.np_rnd = np.random.default_rng(11)
        path = Path(d.name) / "city.sqlite"
        make_city(path, self.rnd)   # 1,500 buildings: boxes, L shapes, two parts, some too tall
        self.city = city.City(path)
        self.addCleanup(self.city.close)
        n = 120
        grid = (10 + 20 * self.np_rnd.random((n, n))).astype(np.float32)
        grid[self.np_rnd.random((n, n)) < 0.01] = np.nan   # gaps in the terrain, and a large one
        grid[50:58, 62:70] = np.nan
        self.city.ground = city.Ground(grid, LON0 - 0.012, LAT0 + 0.018, city.GRID_DEG)
        self.values = los_settings.parse("")[0]
        for p in (patch.object(analysis, "CITY", self.city), patch.object(areas, "DIR", Path(d.name) / "areas"),
                  patch.object(areas, "_metas", None), patch.dict(areas._cache, clear=True),
                  patch.object(analysis, "TIMING", Path(d.name) / "timing.json"),
                  patch.object(rays, "EDGES_DIR", Path(d.name)),
                  patch.dict(rays._cache, {"stamp": None, "edges": None}),
                  patch.object(analysis, "query_los_ee", self.ask_los), patch.object(analysis, "query_route", self.ask_route),
                  patch.object(los_settings, "get", lambda: (self.values, []))):
            p.start()
            self.addCleanup(p.stop)
        analysis.set_preset("AUTO")
        self.addCleanup(analysis.set_preset, "AUTO")

    @staticmethod
    def ask_los(h0, pts, items, note=None):
        """Made-up Earth Engine answers: the same for the same ray, with gaps."""
        out = {}
        for j, D in items:
            r = np.random.default_rng(int(abs(pts[j]["lat"] * 1e7)) % 2 ** 31)
            n = analysis.n_bins(D)
            g = 10 + 15 * r.random(n)
            ob = g + np.where(r.random(n) < 0.3, 60 * r.random(n), -2)
            g[r.random(n) < 0.03], ob[r.random(n) < 0.05] = np.nan, np.nan
            out[j] = ob, g
        return out

    @staticmethod
    def ask_route(home, pts, only=None):
        n = len(pts)
        return [30.0] * n, [12.0] * n, [25.0] * n, 12.0

    def both(self, fn):
        """(with the library, with numpy), nothing reused."""
        out = []
        for off in ("", "1"):
            for memo in (analysis.LOS_MEMO, analysis.ROUTE_MEMO, analysis.PLANS):
                memo.clear()
            with patch.dict(os.environ, {"UAVMAP_NO_FAST": off}), redirect_stdout(io.StringIO()):
                out.append(fn())
        return out

    def check(self, text, home):
        def run():
            los = analysis.line_of_sight(text, home=home)
            return los, analysis.estimate(text, home=home), json.dumps(route_file.plain(analysis.analyze(text, home=home)))
        (los, est, route), (los2, est2, route2) = self.both(run)
        self.assertEqual(los["rays"], los2["rays"])
        self.assertEqual(los["suspect"], los2["suspect"])
        self.assertEqual(los["prof"], los2["prof"])
        self.assertEqual({k: v for k, v in est.items() if k not in ("seconds", "device")},
                         {k: v for k, v in est2.items() if k not in ("seconds", "device")})
        self.assertEqual(route, route2)
        self.assertIn("fast library", los["info"]["device"])
        self.assertNotIn("fast library", los2["info"]["device"] or "")
        return los

    def home(self, x, y):
        lon, lat = ll(x, y)
        return {"lat": lat, "lon": lon, "src": "map"}

    INSIDE = [(40, 40), (560, 90), (500, 560), (60, 500), (300, 250)]
    OUTSIDE = [(-900, 300), (300, 300), (1500, 280), (700, 1500)]

    def test_inside_the_city(self):
        los = self.check(mission(self.INSIDE), self.home(250, 330))
        self.assertGreater(los["info"]["local_rays"], 200)
        self.assertEqual(los["info"]["ee_rays"], 0)
        self.assertGreater(los["suspect"], city.SUSPECT_M)
        heights = np.concatenate(list(los["prof"]["city"].values()))
        self.assertIn(los_profiles.GAP, heights)

    def test_across_the_edge_of_the_city(self):
        los = self.check(mission(self.OUTSIDE), self.home(250, 330))
        self.assertGreater(los["info"]["ee_rays"], 100)
        self.assertGreater(los["info"]["local_rays"], 20)
        city_, top = los["prof"]["city"], los["prof"]["max"]
        self.assertTrue(any(not np.array_equal(city_[j], top[j]) for j in city_))

    def test_other_step_sizes_and_widths(self):
        for bin_m, width in ((2.0, 5.0), (3.3, 15.0), (7.5, 30.0), (12.0, 15.0)):
            self.values = dict(self.values)
            self.values.update({("custom_preset", "bin_m"): bin_m, ("custom_preset", "half_width_m"): width,
                                ("custom_preset", "ray_step_m"): 12.0, ("custom_preset", "adaptive_rays"): width == 15.0})
            analysis.set_preset("CUSTOM")
            for points in (self.INSIDE, self.OUTSIDE):
                with self.subTest(bin_m=bin_m, width=width, points=points):
                    self.check(mission(points), self.home(250.5, 331.5))

    def test_no_city_data(self):
        with patch.object(analysis, "CITY", None):
            los = self.check(mission(self.OUTSIDE), self.home(10, 10))
        self.assertEqual(max((b.own & 1).max() for _, b in los["prof"].parts), 0)   # "ob" is never sent twice

    def test_a_downloaded_area(self):
        box = (*ll(-1500, -500), *ll(2000, 2000))
        x, y, dx, dy, w, h = areas.ob_grid(box)
        gx, gy, ds, gw, gh = areas.g_grid(box)
        ob = np.where(self.np_rnd.random((h, w)) < 0.05, self.np_rnd.integers(250, 950, (h, w)), 150).astype(np.int16)
        ob[self.np_rnd.random((h, w)) < 0.01] = areas.NODATA
        g = (10 + 10 * self.np_rnd.random((gh, gw))).astype(np.float32)
        g[self.np_rnd.random((gh, gw)) < 0.01] = np.nan
        areas.save(box, "a", ob, g, (x, y, dx, dy), (gx, gy, ds), analysis.GROUND)
        los = self.check(mission(self.OUTSIDE), self.home(250, 330))
        self.assertGreater(los["info"]["area_rays"], 100)
        # mountains: heights that need 4 bytes
        areas.remove(areas.metas()[0]["id"])
        areas.save(box, "high", np.full((h, w), 41234, np.int32), g + 4000, (x, y, dx, dy), (gx, gy, ds), analysis.GROUND)
        los = self.check(mission(self.OUTSIDE, alt=4200), self.home(250, 330))
        self.assertIn(41234, np.concatenate(list(los["prof"]["city"].values())))
        # an area from before 0.578 with clipped heights is refused either way
        areas.remove(areas.metas()[0]["id"])
        areas.save(box, "clipped", np.full((h, w), 32767, np.int16), g, (x, y, dx, dy), (gx, gy, ds), analysis.GROUND)
        for off in ("", "1"):
            with patch.dict(os.environ, {"UAVMAP_NO_FAST": off}), self.assertRaisesRegex(ValueError, "Download it again"):
                a = areas.load(areas.metas()[0]["id"])
                areas.los_bins(a, self.home(0, 0), np.array([LON0 + .005]), np.array([LAT0 + .005]), np.array([700.]), 5., 15.)

    def test_the_same_buildings_as_shapely(self):
        """Ray by ray against City.ray_profile(), buildings exactly along the rays included."""
        h0 = self.home(250, 330)
        ends = [(self.rnd.uniform(-200, 900), self.rnd.uniform(-200, 900)) for _ in range(120)]
        ends += [(250, 900), (900, 330), (250, -300), (-400, 330)]   # straight north, east, south, west
        lon, lat = np.array([ll(*p) for p in ends]).T
        kx = 111320 * math.cos(math.radians(h0["lat"]))
        D = np.hypot((lon - h0["lon"]) * kx, (lat - h0["lat"]) * KY)
        steps = analysis.bins_of(D)[0]
        ground = np.zeros(int(steps.sum()))
        e = rays.edges_for(self.city)
        own, h, tallest = fast.rays(fast.lib(), h0, kx, 110574.0, 15.0, 5.0, lon, lat, D, steps, city.SUSPECT_M,
                                    fast.city_c(e), True, None, (ground, ground), None)
        at = 0
        for i, n in enumerate(steps.tolist()):
            prof, big = self.city.ray_profile(h0, {"lon": lon[i], "lat": lat[i]}, 15.0)
            want = analysis.build_profiles(h0, {"lon": lon[i], "lat": lat[i]}, D[i], prof, ground[:n], ground[:n], True)
            np.testing.assert_allclose(h[0][at:at + n] / 10, want["city"], atol=1e-9, err_msg=f"ray {i}")
            self.assertEqual(tallest[i], big or 0)
            at += n


if __name__ == "__main__":
    unittest.main()
