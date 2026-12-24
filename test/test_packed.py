"""The packed building outlines (rays.Edges, DATA/city_edges-*.bin) are the same buildings as the database: in the
outlines for shapely, on the map squares and along a route line, with and without the fast library."""
import libpath  # noqa: F401  (lib/ on the path)
import io
import os
import random
import sqlite3
import sys
import tempfile
import unittest
import zlib
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import numpy as np
    import shapely
    from PIL import Image, ImageDraw
except ImportError:
    raise unittest.SkipTest("numpy, shapely and pillow needed")

import build_city
import city
import fast
import rays
from test_strip_many import ll, make_city


def add(path, shapes):
    """More buildings [(height, rings in metres)], as they are: also crossing themselves, not closed, too few points."""
    db = sqlite3.connect(path)
    n = db.execute("SELECT max(id) FROM b").fetchone()[0]
    for k, (h, rings) in enumerate(shapes, n + 1):
        rings = [[ll(*p) for p in r] for r in rings]
        xs, ys = zip(*(p for r in rings for p in r))
        db.execute("INSERT INTO idx VALUES (?,?,?,?,?)", (k, min(xs), max(xs), min(ys), max(ys)))
        db.execute("INSERT INTO b VALUES (?,?,?)", (k, h, build_city.pack(rings)))
    db.commit()
    db.close()


ODD = [(50, [[(10, 700), (40, 730), (40, 700), (10, 730), (10, 700)]]),          # crosses itself
       (60, [[(60, 700), (90, 700), (90, 730), (60, 730)]]),                     # not closed
       (70, [[(110, 700), (140, 700), (125, 730)]]),                             # three points
       (80, [[(160, 700), (190, 700), (190, 730), (160, 730), (160, 700)], [(170, 710), (180, 710), (180, 720), (170, 710)]]),
       (90, [[(210, 700), (210, 700), (240, 700), (240, 730), (210, 700)]]),     # a point twice
       (95, [[(260, 700), (290, 700)]]),                                         # no area at all
       (45, [[(300, 700), (330, 700)], [(340, 700), (360, 700), (360, 720), (340, 700)]])]


class PackedTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d, self.rnd = Path(d.name), random.Random(4)
        path = self.d / "city.sqlite"
        make_city(path, self.rnd)
        add(path, ODD)
        for p in (patch.object(rays, "EDGES_DIR", self.d), patch.dict(rays._cache, {"stamp": None, "edges": None})):
            p.start()
            self.addCleanup(p.stop)
        self.plain, self.c = city.City(path), city.City(path)   # out of the database; with the packed ones
        for c in (self.c, self.plain):
            self.addCleanup(c.close)
        self.local = city.Local(*reversed(ll(300, 300)))

    def test_not_before_the_file_is_there_and_not_after_close(self):
        self.assertIsNone(city.packed(self.c))
        with redirect_stdout(io.StringIO()):
            rays.edges_for(self.c)
        self.assertIsNotNone(city.packed(self.c))
        self.c.close()
        self.assertIsNone(city.packed(self.c))

    def test_saved_and_opened(self):
        e = rays.pack(self.c)
        rays.save(e, self.c.stamp)
        back = rays.load(self.c.stamp)
        for k in rays.Edges.ARRAYS[:-2]:
            self.assertTrue(np.array_equal(getattr(back, k), getattr(e, k)), k)
        self.assertEqual((back.n, back.lat_ref), (e.n, e.lat_ref))
        self.assertIsNone(rays.load("other data"))
        file = rays.edges_file(self.c.stamp)
        whole = file.read_bytes()
        (self.d / "cut").write_bytes(whole[:-100])
        with patch.object(rays, "edges_file", lambda stamp: self.d / "cut"):   # half written: not used
            self.assertIsNone(rays.load(self.c.stamp))
        with patch.object(np, "memmap", side_effect=OSError("no room")):      # 32-bit Windows: read instead
            self.assertIsNone(rays.load(self.c.stamp, mapped=True))
            self.assertTrue(np.array_equal(rays.load(self.c.stamp).xy, e.xy))
        del back

    def test_old_files_are_removed(self):
        for name in ("city_edges.npz", "city_edges-0000abcd.bin"):
            (self.d / name).write_bytes(b"old")
        with redirect_stdout(io.StringIO()):
            rays.edges_for(self.c)
        self.assertEqual([f for f in self.d.glob("city_edges*")], [rays.edges_file(self.c.stamp)])

    def pack(self):
        with redirect_stdout(io.StringIO()):
            return rays.edges_for(self.c)

    def test_the_same_outlines(self):
        e = self.pack()
        ids = [i for i, in self.c.conn().execute("SELECT id FROM b")]
        old = self.plain.decode(ids, self.local)
        with patch.object(zlib, "decompress", wraps=zlib.decompress) as unpacked:
            new = self.c.decode(ids, self.local)
        several = int((e.odd != 0).sum())
        self.assertGreater(several, 100)
        self.assertLess(unpacked.call_count, several + 5)     # only those come from the database
        self.assertEqual(sorted(old), sorted(new))
        for i in old:
            self.assertEqual(old[i][1], new[i][1])
            self.assertTrue(old[i][0].equals_exact(new[i][0], 1e-9) or old[i][0].equals(new[i][0]), i)
        cache = {}
        some = ids[:40]
        self.c.decode(some, self.local, cache)
        self.assertEqual(sorted(cache), some)
        self.assertIs(self.c.decode(some, self.local, cache)[7], cache[7])
        self.assertEqual(self.c.decode([10 ** 6], self.local), {})

    def test_the_same_map_squares(self):
        self.pack()
        for z in (13, 14, 15, 16, 17, 18, 19):
            squares = {next(city.tiles_covering((lon, lat, lon, lat), (z,)))
                       for lon, lat in (ll(self.rnd.uniform(-50, 650), self.rnd.uniform(-50, 760)) for _ in range(12))}
            for t in squares:
                a, b = (city.tile_png.__wrapped__(c, *t) for c in (self.plain, self.c))
                self.assertEqual(a, b, t)
                with patch.object(city, "flat_ok", lambda: False):   # another Pillow
                    self.assertEqual(city.tile_png.__wrapped__(self.c, *t), a, t)
        self.assertTrue(np.asarray(Image.open(io.BytesIO(a)).convert("RGBA")).any() or len(squares) > 1)

    def test_shapes_filled_in_c_and_by_pillow(self):
        L = fast.lib()
        if not L:
            self.skipTest(f"no library for this computer ({fast.note()})")
        rnd = np.random.default_rng(4)
        for n in range(600):
            shapes = []
            for _ in range(1 if n % 6 else 40):
                size = rnd.choice([2, 3, 5, 12, 60, 400, 3000])
                p = np.trunc(rnd.uniform(-60, 316, 2) + rnd.uniform(-size / 2, size / 2, (rnd.integers(3, 14), 2)))
                shapes.append(np.vstack((p, p[:1])) if rnd.random() < 0.6 else p)   # closed or not, also across itself
            end = np.cumsum([len(p) for p in shapes])
            colours = rnd.integers(1, 2 ** 32, len(shapes), dtype=np.uint32)
            mine = np.zeros((256, 256, 4), np.uint8)
            fast.fill(L, mine, np.vstack(shapes), end - [len(p) for p in shapes], end, colours)
            img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            for p, colour in zip(shapes, colours.tolist()):
                d.polygon(p.ravel().tolist(), fill=tuple(colour.to_bytes(4, "little")))
            self.assertTrue(np.array_equal(mine, np.asarray(img)), [p.tolist() for p in shapes])

    def test_a_picture_with_a_list_of_its_colours_is_the_same_picture(self):
        rnd = np.random.default_rng(6)
        for n, kind in ((1, 3), (2, 3), (255, 3), (256, 3), (257, 6), (5000, 6)):
            some = np.unique(rnd.integers(0, 256, (2 * n, 4), np.uint8), axis=0)
            some = some[rnd.permutation(len(some))[:n]]
            at = rnd.integers(0, n, 256 * 256)
            at[:n] = np.arange(n)   # each at least once
            a = some[at].reshape(256, 256, 4)
            for off in ("0", "1"):
                with patch.dict(os.environ, {"UAVMAP_NO_FAST": off}):
                    png, want = city.png_of(Image.fromarray(a, "RGBA")), kind if fast.lib() else 6
                self.assertEqual(png[25], want, n)   # 3: a list of colours, 6: RGBA
                self.assertTrue(np.array_equal(np.asarray(Image.open(io.BytesIO(png)).convert("RGBA")), a), n)

    def test_no_city_square_where_nothing_is(self):
        self.pack()
        empty = drawn = 0
        for z in (13, 15, 17):
            for x, y in {next(city.tiles_covering((lon, lat, lon, lat), (z,)))[1:]
                         for lon, lat in (ll(self.rnd.uniform(-3000, 3600), self.rnd.uniform(-3000, 3700)) for _ in range(80))}:
                got = np.asarray(Image.open(io.BytesIO(city.tile_png.__wrapped__(self.c, z, x, y))).convert("RGBA")).any()
                if self.c.nothing_in(*city.tile_bounds(z, x, y)):
                    self.assertFalse(got, (z, x, y)); empty += 1
                drawn += bool(got)
        self.assertGreater(empty, 20)
        self.assertGreater(drawn, 2)

    def test_the_same_route_lines(self):
        if not fast.lib():
            self.skipTest(f"no library for this computer ({fast.note()})")
        self.pack()
        found = 0
        for n in range(60):
            a, b = ({"lat": la, "lon": lo} for lo, la in (ll(self.rnd.uniform(-100, 700), self.rnd.uniform(-100, 760)) for _ in "ab"))
            if n % 5 == 0:
                b = {"lat": a["lat"], "lon": b["lon"]}
            new = sorted(self.c.line_profile(a, b))
            with patch.dict(os.environ, {"UAVMAP_NO_FAST": "1"}):
                old = sorted(self.plain.line_profile(a, b))
            self.assertEqual(len(new), len(old))
            for x, y in zip(new, old):
                self.assertTrue(np.allclose(x, y, atol=1e-6), (x, y))
            found += len(new)
        self.assertGreater(found, 300)


if __name__ == "__main__":
    unittest.main()
