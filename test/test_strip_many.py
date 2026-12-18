"""Route check: CITY.strip_max_many() gives the same numbers as strip_max() one strip at a time."""
import libpath  # noqa: F401  (lib/ on the path)
import math
import random
import sqlite3
import tempfile
import unittest
from pathlib import Path

try:
    import numpy  # noqa: F401
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed")

import build_city
import city

LAT0, LON0 = -34.60, -58.44
KX, KY = 111320 * math.cos(math.radians(LAT0)), 110574


def ll(x, y):
    return (LON0 + x / KX, LAT0 + y / KY)


def make_city(path, rnd):
    """Lots of buildings 0-600 m from the origin: boxes, L shapes, two-part ones, some too tall."""
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
        CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
        CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);""")
    for n in range(1, 1500):
        x, y = rnd.uniform(0, 600), rnd.uniform(0, 600)
        w, d = rnd.uniform(4, 15), rnd.uniform(4, 30)
        box = [(x, y), (x + w, y), (x + w, y + d), (x, y + d), (x, y)]
        kind = rnd.random()
        if kind < 0.15:   # L shape
            rings = [[(x, y), (x + w, y), (x + w, y + 4), (x + 4, y + 4), (x + 4, y + d), (x, y + d), (x, y)]]
        elif kind < 0.25:   # two parts
            rings = [box, [(x + 20, y), (x + 25, y), (x + 25, y + 5), (x + 20, y + 5), (x + 20, y)]]
        else:
            rings = [box]
        rings = [[ll(*p) for p in r] for r in rings]
        h = rnd.choice([300.0, 400.0]) if rnd.random() < 0.02 else rnd.uniform(3, 120)
        xs = [p[0] for r in rings for p in r]
        ys = [p[1] for r in rings for p in r]
        db.execute("INSERT INTO idx VALUES (?,?,?,?,?)", (n, min(xs), max(xs), min(ys), max(ys)))
        db.execute("INSERT INTO b VALUES (?,?,?)", (n, h, build_city.pack(rings)))
    cell = 0.0025
    cells = {(math.floor(ll(x, y)[0] / cell) + i, math.floor(ll(x, y)[1] / cell) + j)
             for x in range(0, 601, 100) for y in range(0, 601, 100) for i in (-1, 0, 1) for j in (-1, 0, 1)}
    db.executemany("INSERT INTO cover VALUES (?,?)", sorted(cells))
    db.executemany("INSERT INTO meta VALUES (?,?)", [("source", "test"), ("cell_deg", str(cell)),
                                                    ("built", "today"), ("count", "1499")])
    db.commit()
    db.close()


class StripManyTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.rnd = random.Random(7)
        path = Path(d.name) / "city.sqlite"
        make_city(path, self.rnd)
        self.c = city.City(path)
        self.addCleanup(self.c.close)

    def route_strips(self):
        """A route sampled like analysis.sample_route(): 2 m steps, strips to the halfway points,
        with turns, a leg along the edge of the data and a sample with a single point."""
        wps = [(-50, 300), (300, 310), (310, 590), (650, 0), (100, 100)]
        pts = []
        for k, ((ax, ay), (bx, by)) in enumerate(zip(wps, wps[1:])):
            n = max(1, math.ceil(math.hypot(bx - ax, by - ay) / 2))
            for i in range(0 if k == 0 else 1, n + 1):
                t = i / n
                pts.append(ll(ax + (bx - ax) * t, ay + (by - ay) * t))
        strips = []
        for i, p in enumerate(pts):
            line = [p]
            if i > 0:
                line.insert(0, ((pts[i - 1][0] + p[0]) / 2, (pts[i - 1][1] + p[1]) / 2))
            if i < len(pts) - 1:
                line.append(((pts[i + 1][0] + p[0]) / 2, (pts[i + 1][1] + p[1]) / 2))
            strips.append(line)
        strips.append([ll(200, 200)])   # one point
        return strips

    def test_same_as_one_by_one(self):
        strips = self.route_strips()
        for half_w in (20, 1):
            hs, sus = self.c.strip_max_many(strips, half_w)
            want = [self.c.strip_max(s, half_w) for s in strips]
            self.assertEqual(hs, [w[0] for w in want], half_w)
            self.assertEqual(sus, [w[1] for w in want], half_w)
        self.assertTrue(any(s for s in sus), "the test should include a too-tall building")
        self.assertTrue(any(h == 0 for h in hs) and any(h > 0 for h in hs))

    def test_empty(self):
        self.assertEqual(self.c.strip_max_many([], 20), ([], []))
        far = [[(LON0 + 1, LAT0 + 1), (LON0 + 1.0001, LAT0 + 1)]]
        self.assertEqual(self.c.strip_max_many(far, 20), ([0.0], [None]))


if __name__ == "__main__":
    unittest.main()
