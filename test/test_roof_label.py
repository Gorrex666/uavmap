"""The roof height at the mouse (/api/city_at) is the one the map shows there: same roof, same ground."""
import libpath  # noqa: F401  (lib/ on the path)
import io
import math
import random
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import numpy as np
    import shapely  # noqa: F401
    from PIL import Image
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy, shapely and pillow needed")

import build_city
import city

LAT0, LON0 = -34.60, -58.44
KX, KY = 111320 * math.cos(math.radians(LAT0)), 110574
Z = 20


def ll(x, y):
    return LON0 + x / KX, LAT0 + y / KY


def box(x, y, w, d, turn=0.0):
    """Corners of a w x d metre box around (x, y), turned by some radians."""
    c, s = math.cos(turn), math.sin(turn)
    pts = [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2), (-w / 2, -d / 2)]
    return [ll(x + a * c - b * s, y + a * s + b * c) for a, b in pts]


def make(path, buildings):
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
        CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
        CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);""")
    for n, (h, ring) in enumerate(buildings, 1):
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        db.execute("INSERT INTO idx VALUES (?,?,?,?,?)", (n, min(xs), max(xs), min(ys), max(ys)))
        db.execute("INSERT INTO b VALUES (?,?,?)", (n, h, build_city.pack([ring])))
    cell = 0.0025
    c0, r0 = math.floor(LON0 / cell), math.floor(LAT0 / cell)
    db.executemany("INSERT INTO cover VALUES (?,?)", [(c0 + i, r0 + j) for i in range(-2, 4) for j in range(-2, 4)])
    db.executemany("INSERT INTO meta VALUES (?,?)", [("source", "test"), ("cell_deg", str(cell)),
                                                    ("built", "today"), ("count", str(len(buildings)))])
    db.commit()
    db.close()


class RoofLabel(unittest.TestCase):
    def city(self, buildings, grid=None):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "c.sqlite"
        make(path, buildings)
        c = city.City(path)
        self.addCleanup(c.close)
        if grid is not None:   # ground cells of about 25 m
            c.ground = city.Ground(np.asarray(grid, float), LON0 - 0.001, LAT0 + 0.002, 0.00025)
        return c

    def at(self, c, x, y, near=0.1):
        return city.building_at(c, *ll(x, y), near)

    def test_tower_with_steps(self):
        """The user's building: a wide low part, a higher one on it and the highest in the middle."""
        c = self.city([(60, box(0, 0, 64, 36, -0.06)), (72, box(0, 0, 56, 28, -0.06)), (80, box(0, 0, 25, 12, -0.06))],
                      np.full((20, 20), 6.8))
        for x, y, want in ((0, 0, 86.8), (0, -8, 78.8), (0, -13, 78.8), (0, -15.5, 66.8), (-30, 0, 66.8)):
            self.assertAlmostEqual(self.at(c, x, y)["asl"], want, places=6, msg=(x, y))
        r = self.at(c, 0, -19)   # 1 m outside: was the roof
        self.assertEqual((r["h"], r["asl"], r["ground"]), (None, None, 6.8))

    def test_one_roof_has_one_height(self):
        """The ground changes under a long building: its roof does not."""
        grid = np.tile(np.arange(20.0), (20, 1))
        c = self.city([(30, box(20, 0, 100, 20))], grid)
        heights = {round(self.at(c, x, 0)["asl"], 6) for x in range(-28, 69, 4)}
        self.assertEqual(len(heights), 1)

    def test_thin_structures_can_be_read(self):
        """A mast drawn as a slice a few cm wide: within a pixel of the map it is the one shown."""
        c = self.city([(20, box(0, 0, 30, 30)), (90, box(5, 0, 0.05, 2))], np.full((20, 20), 5.0))
        self.assertAlmostEqual(self.at(c, 5.1, 0, near=0.12)["asl"], 95)
        self.assertAlmostEqual(self.at(c, 5.5, 0, near=0.12)["asl"], 25)

    def test_no_ground_file(self):
        c = self.city([(20, box(0, 0, 30, 30)), (40, box(0, 0, 10, 10))])
        self.assertEqual(self.at(c, 0, 0), {"h": 40, "ground": None, "asl": None})

    def test_label_is_the_colour_of_the_map(self):
        rnd = random.Random(5)
        buildings = []
        for _ in range(60):
            x, y, w, d, t, h = rnd.uniform(-20, 110), rnd.uniform(-20, 110), rnd.uniform(6, 40), rnd.uniform(6, 40), rnd.uniform(0, 3), rnd.uniform(5, 90)
            buildings.append((h, box(x, y, w, d, t)))
            if rnd.random() < 0.6:
                buildings.append((h + rnd.uniform(3, 30), box(x, y, w * 0.6, d * 0.6, t)))
        grid = [[rnd.uniform(0, 30) for _ in range(20)] for _ in range(20)]
        c = self.city(buildings, grid)
        n, lut = 2 ** Z, city.colour_lut()
        px = 40075016.7 * math.cos(math.radians(LAT0)) / n / 256
        lon, lat = ll(30, 40)
        tx = int((lon + 180) / 360 * n)
        s = math.sin(math.radians(lat))
        ty = int((0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n)
        seen = set()
        for x, y in ((tx, ty), (tx + 1, ty), (tx, ty + 1)):
            img = np.array(Image.open(io.BytesIO(city.tile_png(c, Z, x, y))).convert("RGBA"))
            for _ in range(700):
                i, j = rnd.randrange(2, 254), rnd.randrange(2, 254)
                around = img[j - 2:j + 3, i - 2:i + 3].reshape(-1, 4)
                if (around != around[0]).any():
                    continue   # at an edge: either side is right
                plon = (x + (i + 0.5) / 256) / n * 360 - 180
                plat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + (j + 0.5) / 256) / n))))
                r = city.building_at(c, plon, plat, px)
                if r["asl"] is None:
                    self.assertEqual(around[0][3], 0, (x, y, i, j))
                    seen.add(None)
                else:
                    k = min(city.LUT_N - 1, max(0, round(r["asl"] / city.H_MAX * (city.LUT_N - 1))))
                    self.assertEqual(tuple(around[0]), tuple(lut[k]), (x, y, i, j, r))
                    seen.add(round(r["asl"], 3))
        self.assertGreater(len(seen), 15)


if __name__ == "__main__":
    unittest.main()
