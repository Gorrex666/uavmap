"""Downloaded areas (areas.py): the same maxima as Earth Engine, no Earth Engine for what they cover."""
import libpath  # noqa: F401  (lib/ on the path)
import contextlib
import gc
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import analysis  # noqa: E402
import areas  # noqa: E402
import los_settings  # noqa: E402

MISSION = (Path(__file__).resolve().parent.parent / "demo" / "demo_flight.mission").read_text()
BOX = (-58.47, -34.60, -58.38, -34.54)   # Palermo, around the demo mission


def make_area(bbox=BOX, seed=1, ground="fabdem", name="test"):
    """A made-up area: ground 10-20 m, buildings 4x4 pixels 10-80 m tall in one cell in 30."""
    rnd = np.random.default_rng(seed)
    lon0, lat1, dlon, dlat, w, h = areas.ob_grid(bbox)
    ob = np.full((h, w), 150, np.int16)           # 15.0 m everywhere
    for _ in range(w * h // 480):
        r, c = rnd.integers(0, h - 4), rnd.integers(0, w - 4)
        ob[r:r + 4, c:c + 4] = rnd.integers(250, 950)
    ob[rnd.random((h, w)) < 0.001] = areas.NODATA
    glon0, glat1, gstep, gw, gh = areas.g_grid(bbox)
    g = (10 + 10 * rnd.random((gh, gw))).astype(np.float32)
    return areas.save(bbox, name, ob, g, (lon0, lat1, dlon, dlat), (glon0, glat1, gstep), ground)


class AreaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(gc.collect)          # Windows: an area's file is open as long as something holds the area
        for p in (patch.object(areas, "DIR", Path(self.tmp.name) / "areas"),
                  patch.object(areas, "_metas", None), patch.dict(areas._cache, clear=True),
                  patch.object(analysis, "CITY", None),
                  patch.object(los_settings, "get", lambda: los_settings.parse(""))):
            p.start()
            self.addCleanup(p.stop)

    # ------------------------------------------------------------ mouse readout (offline)
    def test_readout_inside_an_area_needs_no_internet(self):
        aid = make_area()
        m = json.loads((areas.DIR / f"{aid}.json").read_text())
        a = areas.load(aid)
        lon0, lat1, dlon, dlat = m["ob_grid"]
        r, c = np.argwhere(a.ob > 200)[0]   # a building pixel
        lon, lat = lon0 + (c + 0.5) * dlon, lat1 - (r + 0.5) * dlat

        def no_ee(*a, **k):
            raise AssertionError("Earth Engine asked for a point inside a downloaded area")
        with patch.object(analysis, "layers", no_ee), patch.object(analysis, "GROUND", "fabdem"):
            got = analysis.ob_at(lon, lat)
            self.assertEqual(got["src"], "area")
            self.assertEqual(got["asl"], round(a.ob[r, c] / areas.SCALE, 1))
            self.assertEqual(got["area"], "test")
            self.assertIsNotNone(got["ground"])
            # Earth Engine not usable at all (offline start): areas still answer
            self.assertEqual(analysis.ob_at(lon, lat, ee_ok=False)["src"], "area")
            # an area made with the other ground model still gives the roof
            with patch.object(analysis, "GROUND", "copernicus"):
                self.assertEqual(analysis.ob_at(lon, lat)["asl"], got["asl"])

    def test_readout_outside_areas_offline_says_so_at_once(self):
        make_area()
        calls = []

        def offline(*a, **k):
            calls.append(1)
            raise OSError("no internet")
        with patch.object(analysis, "layers", offline), patch.object(analysis, "_ob_ee_pause", [0.0]):
            for _ in range(3):   # asked once, then not again for a while (no wait on every mouse move)
                with self.assertRaisesRegex(ValueError, "not in a downloaded area"):
                    analysis.ob_at(-58.30, -34.70)
            self.assertEqual(len(calls), 1)
            with self.assertRaisesRegex(ValueError, "not available"):
                analysis.ob_at(-58.30, -34.70, ee_ok=False)
        self.assertEqual(len(calls), 1)

    # ------------------------------------------------------------ boxes, list, files
    def test_box_limits_and_estimate(self):
        e = areas.estimate(BOX)
        self.assertAlmostEqual(e["km2"], areas.box_km2(BOX), places=0)
        self.assertGreater(e["mb"], 5)    # about 55 km²: 3.4 million 4 m pixels
        for bad in ((0, 0, 0, 0), (1, 2, 0, 3), ("a", 0, 1, 1), (-60, -36, -58, -34)):   # last: too big
            with self.assertRaises(ValueError):
                areas.estimate(bad)

    def test_saved_listed_found_removed(self):
        a = make_area()
        b = make_area((-58.45, -34.59, -58.40, -34.55), seed=2, name="small, newer")
        self.assertEqual([m["id"] for m in areas.metas()], [b, a])
        inside_both = (-58.44, -34.58, -58.41, -34.56)
        only_a = (-58.46, -34.59, -58.39, -34.55)
        self.assertEqual(list(areas.owner([inside_both, only_a, (-60, -35, -59.9, -34.9)], "fabdem")),
                         [b, a, None])
        self.assertEqual(list(areas.owner([inside_both], "copernicus")), [None])   # other ground model
        self.assertEqual(areas.load(a).ob.dtype, np.int16)
        areas.remove(a)
        self.assertEqual([m["id"] for m in areas.metas()], [b])
        with self.assertRaises(ValueError):
            areas.remove("../etc")

    # ------------------------------------------------------------ line of sight: same maxima as Earth Engine
    def reference(self, area, h0, tg, D, bm, w):
        """What Earth Engine counts: every pixel whose centre is inside the strip, in the step of its
        centre; and the same with the strip one pixel wider (nothing may come from further out)."""
        kx = areas.KX * math.cos(math.radians(h0["lat"]))
        ux, uy = (tg["lon"] - h0["lon"]) * kx / D, (tg["lat"] - h0["lat"]) * areas.KY / D
        r0 = int((area.lat1 - max(h0["lat"], tg["lat"])) / area.dlat) - 10
        r1 = int((area.lat1 - min(h0["lat"], tg["lat"])) / area.dlat) + 10
        c0 = int((min(h0["lon"], tg["lon"]) - area.lon0) / area.dlon) - 10
        c1 = int((max(h0["lon"], tg["lon"]) - area.lon0) / area.dlon) + 10
        rr, cc = np.mgrid[r0:r1, c0:c1]
        lon = area.lon0 + (cc + 0.5) * area.dlon
        lat = area.lat1 - (rr + 0.5) * area.dlat
        x, y = (lon - h0["lon"]) * kx, (lat - h0["lat"]) * areas.KY
        along, across = x * ux + y * uy, -x * uy + y * ux
        v = area.ob[rr, cc].astype(float) / areas.SCALE
        v[area.ob[rr, cc] == areas.NODATA] = -np.inf
        nb = max(1, math.ceil(D / bm - 1e-9))
        out = {}
        for name, wide in (("in", 0.0), ("near", areas.STEP_M * 1.5)):
            m = (np.abs(across) <= w + wide) & (along >= -wide) & (along <= D + wide)
            k = np.clip(np.floor(along[m] / bm).astype(int), 0, nb - 1)
            res = np.full(nb, -np.inf)
            np.maximum.at(res, k, v[m])
            out[name] = res
        return out

    def test_rays_read_every_pixel_earth_engine_would(self):
        a = areas.load(make_area())
        h0 = {"lat": -34.575, "lon": -58.425}
        rnd = np.random.default_rng(3)
        tgs, Ds = [], []
        for _ in range(25):
            ang, dist = rnd.random() * 2 * math.pi, 100 + rnd.random() * 2500
            tg = {"lat": h0["lat"] + dist * math.sin(ang) / areas.KY,
                  "lon": h0["lon"] + dist * math.cos(ang) / (areas.KX * math.cos(math.radians(h0["lat"])))}
            tgs.append(tg)
            Ds.append(dist)
        bm, w = 5.0, 15.0
        # both ways: native/fast.c, and numpy in batches
        ends = [np.array([t[k] for t in tgs]) for k in ("lon", "lat")]
        ob, g = areas.los_bins(a, h0, *ends, Ds, bm, w)
        with patch.dict(os.environ, {"UAVMAP_NO_FAST": "1"}), patch.object(areas, "BATCH", 20_000):
            for mine, numpys in zip((ob, g), areas.los_bins(a, h0, *ends, Ds, bm, w)):
                np.testing.assert_array_equal(mine, numpys)
        at = 0
        for tg, D in zip(tgs, Ds):
            nb = max(1, math.ceil(D / bm - 1e-9))
            mine = np.nan_to_num(ob[at:at + nb], nan=-np.inf)
            at += nb
            ref = self.reference(a, h0, tg, D, bm, w)
            pad = lambda arr: np.r_[-np.inf, arr, -np.inf]   # noqa: E731
            # nothing Earth Engine counts is missed (it may land one step over: within one pixel)
            got3 = np.maximum(np.maximum(pad(mine)[:-2], pad(mine)[1:-1]), pad(mine)[2:])
            self.assertTrue((got3 >= ref["in"] - 1e-9).all(), "a pixel inside the strip was missed")
            # and nothing comes from further than one pixel outside the strip
            near3 = np.maximum(np.maximum(pad(ref["near"])[:-2], pad(ref["near"])[1:-1]), pad(ref["near"])[2:])
            self.assertTrue((mine <= near3 + 1e-9).all(), "a value from outside the strip")
            self.assertGreater(np.isfinite(mine).mean(), 0.95)
        self.assertTrue(np.all(np.isnan(g) | ((g >= 10) & (g <= 20))))

    def test_route_corridor_reads_every_pixel(self):
        a = areas.load(make_area())
        wps = analysis.parse_mission(MISSION)
        pts, _ = analysis.sample_route(wps)
        idx = list(range(0, len(pts), 7))
        here, *values = areas.route(pts, idx, analysis.CORRIDOR_M, analysis.LINE_M, "fabdem")
        self.assertEqual(here.tolist(), idx)    # the demo mission is inside the box
        got = dict(zip(idx, zip(*values)))
        kx = areas.KX * math.cos(math.radians(pts[0]["lat"]))
        for i in idx[:40]:
            s = np.asarray(pts[i]["strip"], float)
            r = int((a.lat1 - s[:, 1].mean()) / a.dlat)
            c = int((s[:, 0].mean() - a.lon0) / a.dlon)
            rr, cc = np.mgrid[r - 15:r + 16, c - 15:c + 16]
            lon, lat = a.lon0 + (cc + 0.5) * a.dlon, a.lat1 - (rr + 0.5) * a.dlat
            # distance from each pixel centre to the strip polyline, metres
            px, py = lon * kx, lat * areas.KY
            dmin = np.full(px.shape, np.inf)
            for p0, p1 in zip(s[:-1], s[1:]) if len(s) > 1 else [(s[0], s[0])]:
                ax, ay, bx, by = p0[0] * kx, p0[1] * areas.KY, p1[0] * kx, p1[1] * areas.KY
                L2 = max((bx - ax) ** 2 + (by - ay) ** 2, 1e-12)
                t = np.clip(((px - ax) * (bx - ax) + (py - ay) * (by - ay)) / L2, 0, 1)
                dmin = np.minimum(dmin, np.hypot(px - ax - t * (bx - ax), py - ay - t * (by - ay)))
            v = a.ob[rr, cc].astype(float) / areas.SCALE
            v[a.ob[rr, cc] == areas.NODATA] = -np.inf
            ob, gr, line = got[i]
            self.assertGreaterEqual(ob, v[dmin <= analysis.CORRIDOR_M].max() - 1e-9)
            self.assertLessEqual(ob, v[dmin <= analysis.CORRIDOR_M + 1.5 * areas.STEP_M].max() + 1e-9)
            self.assertLessEqual(line, ob)
            self.assertTrue(10 <= gr <= 20)

    # ------------------------------------------------------------ in the checks: no Earth Engine inside
    def test_a_check_inside_an_area_asks_earth_engine_nothing(self):
        make_area()

        def no_ee(*a, **k):
            raise AssertionError("Earth Engine was asked")
        with patch.object(analysis, "query_los_ee", no_ee), patch.object(analysis, "query_route", no_ee):
            r = analysis.analyze(MISSION)
            los = analysis.line_of_sight(MISSION)
            est = analysis.estimate(MISSION)
        self.assertEqual(r["area_pts"], len(r["pts"]))
        self.assertTrue(all(p["ob"] is not None and p["ground"] is not None for p in r["pts"]))
        self.assertIsNotNone(r["home"])
        info = los["info"]
        self.assertEqual((info["ee_rays"], info["area_rays"]), (0, len(los["prof"]["ob"])))
        self.assertGreater(info["area_rays"], 100)
        self.assertEqual((est["ee_rays"], est["area_rays"]), (0, info["area_rays"]))

    def test_rays_leaving_the_area_still_go_to_earth_engine(self):
        make_area((-58.47, -34.60, -58.412, -34.54))   # home and the west part of the route only
        asked = []

        def fake_ee(h0, pts, items, note=None):
            asked.extend(j for j, _ in items)
            return {j: (np.full(analysis.n_bins(D), 30.0), np.full(analysis.n_bins(D), 12.0)) for j, D in items}
        with patch.object(analysis, "query_los_ee", fake_ee):
            los = analysis.line_of_sight(MISSION)
        info = los["info"]
        self.assertEqual(len(asked), info["ee_rays"])
        self.assertGreater(info["ee_rays"], 0)
        self.assertGreater(info["area_rays"], 0)
        self.assertEqual(info["area_rays"] + info["ee_rays"], len(los["prof"]["ob"]))

    def test_whole_mission_inside_and_stopping_between_batches(self):
        make_area()
        wps = analysis.parse_mission(MISSION)
        h0 = analysis.choose_home(MISSION, wps)
        self.assertTrue(areas.holds(wps, h0, "fabdem"))
        self.assertFalse(areas.holds(wps, dict(h0, lon=h0["lon"] - 0.2), "fabdem"))   # home far outside
        self.assertFalse(areas.holds(wps, h0, "copernicus"))
        seen = []

        def progress(stage, done, total):
            if stage == "profiles":
                seen.append((done, total))
                if len(seen) == 3:
                    raise analysis.Stopped("newer check")
        with patch.object(analysis, "BATCH_STEPS", 20_000), self.assertRaises(analysis.Stopped):
            analysis.line_of_sight(MISSION, progress=progress)
        self.assertTrue(0 == seen[0][0] < seen[1][0] < seen[2][0] < seen[2][1], seen)

    # ------------------------------------------------------------ download: tiles put together right
    def test_download_puts_the_tiles_together(self):
        box = (-58.44, -34.58, -58.43, -34.57)
        with google() as asked, patch.object(areas, "TILE", 70):
            steps = []
            area_id = begin(box, "tiles")
            areas.download(area_id, progress=lambda *a: steps.append(a))
            a = areas.load(area_id)
            h, w = a.ob.shape
            self.assertGreater(len(areas.tiles(w, h)), 4)   # several tiles, edges not whole
            self.assertEqual(len(asked), areas.estimate(box)["requests"])
        self.check_grid(a)
        self.assertEqual((steps[-2][0], steps[-1]), (steps[-2][1], (0, 0, "save")))
        meta = json.loads((areas.DIR / f"{area_id}.json").read_text())
        self.assertEqual((meta["name"], meta["ground"], meta["with_data"]), ("tiles", analysis.GROUND, h * w))
        self.assertEqual([p.name for p in areas.DIR.glob("*.tmp*")], [])

    def check_grid(self, a):
        h, w = a.ob.shape
        cc, rr = np.meshgrid(np.arange(w), np.arange(h))
        self.assertTrue((a.ob == pixel(a.lon0 + (cc + 0.5) * a.dlon, a.lat1 - (rr + 0.5) * a.dlat)).all())
        self.assertTrue(np.all(a.g == 12.5))


def pixel(lon, lat):   # a different number for every pixel, from its centre
    return (np.round((lon + 58.5) * 1e4) + 3 * np.round((lat + 34.6) * 1e4)).astype(np.int64) % 30000


def begin(box, name, ground=None):
    """What areas.start() does before its thread."""
    area_id = os.urandom(6).hex()
    areas.DIR.mkdir(parents=True, exist_ok=True)
    areas.Unfinished(area_id, areas.check_bbox(box), name, ground or analysis.GROUND).close()
    return area_id


@contextlib.contextmanager
def google(before=lambda n: None, value=pixel):
    """A made-up Earth Engine for areas.download(): gives the list of what it was asked for. before(n): called
    before the n-th answer."""
    asked = []

    class Img:
        def __init__(self, name=None):
            self.name = name

        def __getattr__(self, attr):   # unmask, multiply, round, max, min, toInt32, toFloat
            return lambda *a, **k: self

        def rename(self, name):
            return Img(name)

    def compute(req):
        g, name = req["grid"], req["expression"].name
        w, h, t = g["dimensions"]["width"], g["dimensions"]["height"], g["affineTransform"]
        asked.append((name, t["translateX"], t["translateY"]))
        before(len(asked))
        cc, rr = np.meshgrid(np.arange(w), np.arange(h))
        lon = t["translateX"] + (cc + 0.5) * t["scaleX"]
        lat = t["translateY"] + (rr + 0.5) * t["scaleY"]
        out = np.zeros((h, w), dtype=[(name, "f4" if name == "ground" else "i4")])
        out[name] = value(lon, lat) if name == "ob" else 12.5
        return out
    fake = type(sys)("ee")
    fake.data = type(sys)("ee.data")
    fake.data.computePixels = compute
    fake.Reducer = type(sys)("ee.Reducer")
    fake.Reducer.max = lambda: "max"
    with patch.dict(sys.modules, {"ee": fake}), patch.object(analysis, "layers", lambda: (None, Img(), Img())):
        yield asked


if __name__ == "__main__":
    unittest.main()
