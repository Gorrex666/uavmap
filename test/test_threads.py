"""Line of sight in batches on threads: the same numbers as one ray at a time."""
import json
import math
import random
import threading
import unittest
from unittest.mock import patch

try:
    import numpy as np
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed")

import analysis
import city
import los_settings

H0 = {"lat": -34.58, "lon": -58.42}


class FakeCity:
    """Ground on a 25 m grid (with holes), full coverage west of -58.40, partial to -58.39."""
    def __init__(self, rnd):
        grid = (10 + 20 * np.array([[rnd.random() for _ in range(160)] for _ in range(160)])).astype("float32")
        grid[40:50, 60:90] = np.nan
        self.ground = city.Ground(grid, -58.44, -34.56, city.GRID_DEG)

    def coverage_many(self, lons, lats):
        lons = np.asarray(lons)
        return np.where(lons < -58.40, 2, np.where(lons < -58.39, 1, 0)).astype(np.int8)


class BatchTest(unittest.TestCase):
    def setUp(self):
        self.rnd = random.Random(5)
        for p in (patch.object(analysis, "CITY", FakeCity(self.rnd)),
                  patch.object(los_settings, "get", lambda: los_settings.parse(""))):
            p.start()
            self.addCleanup(p.stop)
        analysis.set_preset("AUTO")

    def rays(self, n=300):
        out = []
        for _ in range(n):
            D = self.rnd.choice([21.0, 25.0, 30.5]) if self.rnd.random() < 0.1 else 20 + 3000 * self.rnd.random()
            a = self.rnd.random() * 2 * math.pi
            tg = {"lon": H0["lon"] + D * math.sin(a) / (111320 * math.cos(math.radians(H0["lat"]))),
                  "lat": H0["lat"] + D * math.cos(a) / 110574}
            D = analysis.ray_geom(H0, tg)["D"]
            k = self.rnd.choice([0, 0, 1, 3, 8])
            s = np.array(sorted(self.rnd.uniform(-2, D) for _ in range(k)))
            prof = None if self.rnd.random() < 0.2 else (s, s + np.array([self.rnd.uniform(0, 40) for _ in range(k)]),
                                                        np.array([self.rnd.uniform(3, 60) for _ in range(k)]))
            out.append((tg, D, prof))
        return out

    def bins(self, D, holes):
        nb = analysis.n_bins(D)
        a = np.array([self.rnd.uniform(5, 40) for _ in range(nb)])
        a[[i for i in range(nb) if self.rnd.random() < holes]] = np.nan
        return a

    def test_local_ground_bins_match(self):
        rays = self.rays()
        many = analysis.local_ground_bins_many(H0, [t for t, _, _ in rays], [D for _, D, _ in rays])
        one = np.concatenate([analysis.local_ground_bins(H0, t, D) for t, D, _ in rays])
        np.testing.assert_array_equal(many, one)

    def test_missing_terrain_survives_profile_encoding(self):
        g = np.array([0, -3, np.nan, np.nan, 4, 4, 4, 4], dtype=float)
        tg = {"lon": -58.42, "lat": -34.57964}
        profiles = analysis.build_profiles_many(
            H0, [tg, tg], [40, 40], [None, None], np.r_[g, np.full_like(g, np.nan)],
            np.full(16, np.nan), all_city=True, as_json=True)
        for source in ("ob", "city", "max"):
            # Measured sea-level and below-sea-level terrain remain distinct from a gap.
            self.assertEqual(json.loads(profiles[0][source]), [[0, 50, 100, 200, 400], [0, -30, None, 40]])
            self.assertEqual(json.loads(profiles[1][source]), [[0, 400], [None]])

    def test_profiles_match_for_local_and_earth_engine_rays(self):
        rays = self.rays()
        for all_city in (True, False):
            g = [self.bins(D, 0.1 if all_city else 0.3) for _, D, _ in rays]
            g[3][:] = np.nan                       # a ray with no ground pixel at all
            ob = [np.full(len(x), np.nan) if all_city else self.bins(len(x) * 5.0, 0.4)[:len(x)] for x in g]
            many = analysis.build_profiles_many(H0, [t for t, _, _ in rays], [D for _, D, _ in rays],
                                                [p for _, _, p in rays], np.concatenate(g), np.concatenate(ob),
                                                all_city=all_city)
            one = [analysis.build_profiles(H0, t, D, p, gg, oo, all_city=all_city)
                   for (t, D, p), gg, oo in zip(rays, g, ob)]
            self.assertEqual(json.dumps(many), json.dumps(one), all_city)
            # as text ("v": 3, what the check keeps): the same runs in half the numbers
            text = analysis.build_profiles_many(H0, [t for t, _, _ in rays], [D for _, D, _ in rays],
                                                [p for _, _, p in rays], np.concatenate(g), np.concatenate(ob),
                                                all_city=all_city, as_json=True)
            self.assertTrue(all(isinstance(v, analysis.RawJSON) for per in text for v in per.values()))
            self.assertEqual([{k: analysis.v3_to_v2(v) for k, v in per.items()} for per in text], many, all_city)
            v3 = sum(len(v) for per in text for v in per.values())
            v2 = sum(len(json.dumps(v, separators=(",", ":"))) for per in many for v in per.values())
            self.assertLess(v3, 0.6 * v2)

    def test_worker_threads_use_this_requests_precision(self):
        custom = dict(los_settings.parse("")[0])
        custom["custom_preset", "bin_m"] = 3.0
        # the first two jobs wait for each other, so they surely run on two threads at once
        # (8 tiny jobs could all be done by the pool's first thread, as on Windows)
        both = threading.Barrier(2, timeout=10)

        def job(k):
            if k < 2:
                both.wait()
            return analysis.P.name(), analysis.P["bin_m"], threading.get_ident()
        with patch.object(los_settings, "get", lambda: (custom, [])):
            analysis.set_preset("CUSTOM")
            seen = analysis.run_parallel(job, list(range(8)), 4)
        self.assertEqual({(n, b) for n, b, _ in seen}, {("CUSTOM", 3.0)})
        self.assertGreater(len({t for _, _, t in seen}), 1)   # really on other threads

    def test_results_stay_in_order_and_errors_come_through(self):
        self.assertEqual(analysis.run_parallel(lambda x: x * x, list(range(50)), 4), [x * x for x in range(50)])
        progress = []
        analysis.run_parallel(lambda x: x, list(range(5)), 3, done=progress.append)
        self.assertEqual(progress, [1, 2, 3, 4, 5])

        def boom(x):
            if x == 7:
                raise ValueError("ray 7")
            return x
        with self.assertRaisesRegex(ValueError, "ray 7"):
            analysis.run_parallel(boom, list(range(20)), 4)


if __name__ == "__main__":
    unittest.main()


class FakeEE:
    """Just enough of the earthengine-api for query_los_ee() and query_route(): every request
    (getInfo) takes 0.2 s and answers from the features it was given."""
    def __init__(self):
        import types
        self.calls, self.lock, self.busy, self.most = 0, threading.Lock(), 0, 0
        fake = self

        class Img:
            def addBands(self, *a): return self
            def reduceRegions(self, collection, **k): return collection
            def reduceRegion(self, **k): return Value(7.5)

        class Value:
            def __init__(self, v): self.v = v
            def get(self, *a): return self

        class FC:
            def __init__(self, feats): self.feats = feats
            def map(self, fn): return self
            def filter(self, *a): return self
            def aggregate_array(self, k):
                if k in ("j", "id"):
                    return [f[k] for f in self.feats]
                if k == "g":
                    return [[{"b": 0, "max": [30.0, 10.0]}] for _ in self.feats]
                return [float(f["id"] % 50) for f in self.feats]   # obstacle, ground

        class Dictionary:
            def __init__(self, d): self.d = d
            def getInfo(self):
                import time
                with fake.lock:
                    fake.calls += 1
                    fake.busy += 1
                    fake.most = max(fake.most, fake.busy)
                time.sleep(0.2)
                with fake.lock:
                    fake.busy -= 1
                return {k: (v.v if isinstance(v, Value) else v) for k, v in self.d.items()}

        class Geom:
            def buffer(self, *a): return self
        self.module = types.SimpleNamespace(
            Feature=lambda geom, props=None: props, FeatureCollection=FC, Dictionary=Dictionary,
            Geometry=types.SimpleNamespace(LineString=lambda *a: Geom(), Point=lambda *a: Geom()),
            Filter=types.SimpleNamespace(notNull=lambda *a: None),
            Reducer=types.SimpleNamespace(max=lambda: None, first=lambda: None))
        self.layers = lambda: (None, Img(), Img())


class EarthEngineTest(unittest.TestCase):
    def setUp(self):
        import sys
        self.ee = FakeEE()
        for p in (patch.dict(sys.modules, {"ee": self.ee.module}),
                  patch.object(analysis, "layers", self.ee.layers),
                  patch.object(los_settings, "get", lambda: los_settings.parse(""))):
            p.start()
            self.addCleanup(p.stop)
        analysis.set_preset("AUTO")

    def test_line_of_sight_requests_go_four_at_a_time(self):
        pts = [{"lat": H0["lat"] + 0.001 * (i % 30 + 1), "lon": H0["lon"]} for i in range(1000)]
        items = [(i, analysis.ray_geom(H0, p)["D"]) for i, p in enumerate(pts)]
        progress = []
        out = analysis.query_los_ee(H0, pts, items, note=lambda *a: progress.append(a))
        self.assertEqual(self.ee.calls, 5)                   # 200 rays per request
        self.assertEqual(self.ee.most, 4)                    # config.ini ee_parallel = 4
        self.assertEqual(sorted(out), list(range(1000)))
        ob, gd = out[17]
        self.assertEqual((ob[0], gd[0]), (30.0, 10.0))
        self.assertTrue(np.isnan(ob[1:]).all())
        self.assertEqual(progress[0], ("Earth Engine", 0, 5))
        self.assertEqual(progress[-1], ("Earth Engine", 5, 5))

    def test_route_requests_go_four_at_a_time_and_keep_their_samples(self):
        pts = [{"strip": [[H0["lon"], H0["lat"] + 1e-5 * i], [H0["lon"], H0["lat"] + 1e-5 * (i + 1)]]}
               for i in range(2600)]
        ob, g, line, home = analysis.query_route(H0, pts)
        self.assertEqual(self.ee.calls, 3)                   # 1000 samples per request
        self.assertEqual(self.ee.most, 3)
        self.assertEqual(home, 7.5)
        self.assertEqual(ob[1234], 1234 % 50)
        self.assertEqual(line[2599], (2599 + 2600) % 50)
