"""Re-checks after a waypoint edit reuse the unchanged part of the route (analysis.ROUTE_MEMO,
LOS_MEMO): the same result as a fresh check, and only the samples and rays next to the edit
are worked out again."""
import libpath  # noqa: F401  (lib/ on the path)
import hashlib
import re
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed")

import analysis
import los_settings

MISSION = (Path(__file__).resolve().parent.parent / "demo" / "demo_flight.mission").read_text()


def h(*v):
    """A made-up height that depends only on the numbers given (like a map would)."""
    return 10 + int(hashlib.sha1(repr(v).encode()).hexdigest()[:6], 16) % 400 / 10


def fake_query_route(home_pt, pts, only=None):
    idx = list(range(len(pts))) if only is None else list(only)
    fake_query_route.asked.append(len(idx))
    n = len(pts)
    ob, g, line = [None] * n, [None] * n, [None] * n
    for i in idx:
        s = tuple(map(tuple, pts[i]["strip"]))
        ob[i], g[i], line[i] = h("ob", s), h("g", s), h("line", s)
    return ob, g, line, h("home", home_pt["lat"], home_pt["lon"])


def fake_query_los_ee(h0, pts, items, note=None):
    fake_query_los_ee.asked.append(len(items))
    out = {}
    for j, D in items:
        nb = analysis.n_bins(D)
        k = np.arange(nb)
        base = h("ray", pts[j]["lat"], pts[j]["lon"])
        out[j] = (base + (k * 7 % 13), np.full(nb, 12.0) + (k % 3))
    return out


def moved(text, no, dlat):
    """The mission with waypoint `no` moved north by dlat degrees."""
    def fix(m):
        lat = float(m.group(2)) + dlat
        return f'{m.group(1)}{lat:.7f}"'
    return re.sub(rf'(<missionitem no="{no}"[^>]*?lat=")([-0-9.]+)"', fix, text, count=1)


class ReuseTest(unittest.TestCase):
    def setUp(self):
        fake_query_route.asked, fake_query_los_ee.asked = [], []
        for p in (patch.object(analysis, "CITY", None),
                  patch.object(analysis, "query_route", fake_query_route),
                  patch.object(analysis, "query_los_ee", fake_query_los_ee),
                  patch.object(los_settings, "get", lambda: los_settings.parse(""))):
            p.start()
            self.addCleanup(p.stop)
        analysis.set_preset("AUTO")
        analysis.ROUTE_MEMO.clear()
        analysis.LOS_MEMO.clear()
        self.addCleanup(analysis.ROUTE_MEMO.clear)
        self.addCleanup(analysis.LOS_MEMO.clear)

    def fresh(self, fn, text):
        analysis.ROUTE_MEMO.clear()
        analysis.LOS_MEMO.clear()
        return fn(text)

    def test_route(self):
        first = analysis.analyze(MISSION)
        n = len(first["pts"])
        self.assertEqual(fake_query_route.asked, [n])
        again = analysis.analyze(MISSION)
        self.assertEqual(fake_query_route.asked[-1], n)   # nothing new: home only (not asked again)
        self.assertEqual(len(fake_query_route.asked), 1)
        self.assertEqual(again["pts"], first["pts"])
        edited = moved(MISSION, 3, 0.0003)
        got = analysis.analyze(edited)
        self.assertLess(fake_query_route.asked[-1], n * 0.6)   # only the legs next to WP3
        self.assertGreater(fake_query_route.asked[-1], 0)
        want = self.fresh(analysis.analyze, edited)
        self.assertEqual(got["pts"], want["pts"])
        self.assertEqual(got["home"], want["home"])

    def test_line_of_sight(self):
        los = analysis.line_of_sight
        first = los(MISSION)
        rays = sum(fake_query_los_ee.asked)
        self.assertGreater(rays, 10)
        again = los(MISSION)
        self.assertEqual(sum(fake_query_los_ee.asked), rays)   # all reused
        self.assertEqual(again["prof"], first["prof"])
        self.assertEqual(again["info"]["reused_rays"], len([j for j in first["prof"]["city"]]))
        edited = moved(MISSION, 3, 0.0003)
        got = los(edited)
        asked = sum(fake_query_los_ee.asked) - rays
        self.assertGreater(asked, 0)
        self.assertLess(asked, rays * 0.6)
        want = self.fresh(los, edited)
        self.assertEqual(got["prof"], want["prof"])
        self.assertEqual(got["rays"], want["rays"])
        self.assertEqual(got["info"]["ee_rays"], want["info"]["ee_rays"])

    def test_other_settings_are_not_reused(self):
        analysis.line_of_sight(MISSION)
        before = sum(fake_query_los_ee.asked)
        with patch.object(analysis, "GROUND", "copernicus"):
            analysis.line_of_sight(MISSION)
            analysis.analyze(MISSION)
        self.assertEqual(sum(fake_query_los_ee.asked), 2 * before)
        self.assertEqual(len(fake_query_route.asked), 1)

    def test_made_up_heights_are_never_kept(self):
        analysis.line_of_sight(MISSION, fake=True)
        analysis.analyze(MISSION, fake=True)
        self.assertEqual(len(analysis.LOS_MEMO.d) + len(analysis.ROUTE_MEMO.d), 0)

    def test_memo_drops_the_oldest(self):
        m = analysis.Memo(10)
        m.put_many([(k, k, 4) for k in range(5)])
        self.assertEqual(list(m.d), [3, 4])
        self.assertEqual(m.get_many({"a": 3, "b": 0}), {"a": 3})
        m.put_many([(9, 9, 4)])
        self.assertEqual(list(m.d), [3, 9])   # 3 was used last, so 4 went


if __name__ == "__main__":
    unittest.main()
