"""The map squares when zoomed far out (below city.MIN_ZOOM): made from the ones of the next zoom, for the
city data and for the outlines of downloaded areas. Until 0.585 there were none: the map went black."""
import libpath  # noqa: F401  (lib/ on the path)
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import numpy as np
    import shapely  # noqa: F401
    from PIL import Image
except ImportError:
    raise unittest.SkipTest("numpy, shapely and pillow needed")

import areas
import city
import outlines
from test_roof_label import LAT0, LON0, box, ll, make


def pixels(png):
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))


def solid(rgba):
    buf = io.BytesIO()
    Image.new("RGBA", (256, 256), rgba).save(buf, "PNG")
    return buf.getvalue()


def at(z, lon=LON0, lat=LAT0):
    (got,) = city.tiles_covering((lon, lat, lon, lat), (z,))
    return got


class Smaller(unittest.TestCase):
    def test_four_become_one(self):
        red, blue = (200, 0, 0, 255), (0, 0, 200, 255)
        p = pixels(city.smaller([solid(red), None, None, solid(blue)]))
        self.assertEqual(p.shape, (256, 256, 4))
        self.assertEqual(tuple(p[10, 10]), red)
        self.assertEqual(tuple(p[200, 200]), blue)
        self.assertEqual(p[10, 200, 3], 0)
        self.assertEqual(p[200, 10, 3], 0)

    def test_a_street_thins_a_roof_but_keeps_its_colour(self):
        a = np.zeros((256, 256, 4), np.uint8)
        a[:, ::2] = (0, 100, 200, 255)
        buf = io.BytesIO()
        Image.fromarray(a, "RGBA").save(buf, "PNG")
        p = pixels(city.smaller([buf.getvalue()] * 4))[64, 64]
        self.assertTrue(abs(int(p[3]) - 128) <= 1 and abs(int(p[1]) - 100) <= 1 and abs(int(p[2]) - 200) <= 1, p)

    def test_only_squares_with_data_are_asked_for(self):
        asked = []
        city.low_tile((LON0, LAT0, LON0 + 1e-4, LAT0 + 1e-4), *at(9), lambda *t: asked.append(t) or solid((1, 2, 3, 255)))
        self.assertEqual(asked, [at(10)])


class Outlines(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        for p in (mock.patch.object(areas, "DIR", self.dir), mock.patch.object(areas, "_metas", None)):
            p.start()
            self.addCleanup(p.stop)
        make(outlines.path("a1"), [(60, box(40 * i, 40 * j, 35, 35)) for i in range(40) for j in range(40)])
        self.addCleanup(outlines.forget, "a1")
        (self.dir / "a1.npz").write_bytes(b"")
        w, s = ll(-50, -50)
        e, n = ll(1650, 1650)
        (self.dir / "a1.json").write_text(json.dumps(
            {"id": "a1", "name": "x", "bbox": [w, s, e, n], "ground": "fabdem", "outlines": 1600, "outlines_t": 1, "t": 1}))

    def test_there_at_every_zoom(self):
        for z in range(22, 2, -1):
            self.assertGreater(pixels(outlines.tile(*at(z, *ll(800, 800))))[..., 3].max(), 20 if z > 8 else 0, f"zoom {z}")

    def test_kept_and_the_same_again(self):
        tile = at(11)
        first = outlines.tile(*tile)
        db = sqlite3.connect(outlines.path("a1"))
        kept = db.execute(f"SELECT DISTINCT z FROM {outlines.LOW} ORDER BY z").fetchall()
        db.close()   # Windows cannot remove an open file
        self.assertEqual(kept, [(11,), (12,), (13,)])
        with mock.patch.object(city, "tile_png", side_effect=AssertionError("drawn again")):
            self.assertEqual(outlines.tile(*tile), first)

    def test_warm_makes_them_all_once(self):
        with mock.patch.object(outlines.time, "sleep"):
            outlines.warm()
            with mock.patch.object(city, "tile_png", side_effect=AssertionError("drawn again")):
                outlines.warm()
                for z in (city.MIN_ZOOM, *city.LOW_ZOOMS, outlines.KEPT_ZOOM):
                    outlines.tile(*at(z))

    def test_a_file_that_cannot_be_written_still_shows(self):
        real = sqlite3.connect

        def connect(p, *a, **k):
            if "mode=rw" in str(p):
                raise sqlite3.OperationalError("attempt to write a readonly database")
            return real(p, *a, **k)
        with mock.patch.object(sqlite3, "connect", connect):
            self.assertGreater(pixels(outlines.tile(*at(12, *ll(800, 800))))[..., 3].max(), 20)

    def test_a_removed_area_leaves_no_file(self):
        outlines.tile(*at(12))
        m = areas.metas()[0]
        c = outlines._city("a1")
        outlines.remove("a1")
        self.assertFalse(outlines.path("a1").exists())
        try:
            outlines._low(m, c, *at(10))   # a square that was still being made
        except sqlite3.Error:
            pass
        self.assertFalse(outlines.path("a1").exists())


if __name__ == "__main__":
    unittest.main()
