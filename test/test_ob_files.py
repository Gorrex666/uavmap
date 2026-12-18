"""Building outlines from Google's files (ob_files.py, outlines.py): the right files, every piece once, the same
buildings as from Earth Engine, and what happens when the connection, the file or the person stops. A small
server here plays Google: no internet."""
import libpath  # noqa: F401  (lib/ on the path)
import contextlib
import gzip
import http.server
import io
import math
import os
import random
import re
import sqlite3
import sys
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    from PIL import Image, ImageDraw
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy, pillow and shapely needed")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_outlines  # noqa: E402
from test_outlines import BOX, EVERYWHERE, Server, middle, square  # noqa: E402

import analysis  # noqa: E402
import areas  # noqa: E402
import ob_files  # noqa: E402
import outlines  # noqa: E402

CELLS = (   # lon, lat and the level 6 cell that Google's S2 library gives; every side of the cube
    (-58.4, -34.6, "95bd"), (-57.95, -34.92, "95a3"), (-46.63, -23.55, "94cf"), (36.817, -1.286, "182f"),
    (-0.1969, 5.556, "0fdf"), (90.41, 23.81, "3755"), (106.82, -6.2, "2e69"), (178.44, -18.14, "6e1b"),
    (-171.77, -13.83, "71a5"), (10, 89, "4555"), (100, -88, "affd"), (-99.13, 19.43, "85d1"))


def no_library():
    return patch.dict(os.environ, {"UAVMAP_NO_FAST": "1"})


def line(f):
    """A feature as a line of Google's files."""
    c, (x, y) = f["geometry"]["coordinates"], middle(f)

    def ring(r):
        return "(" + ", ".join(f"{a!r} {b!r}" for a, b in r) + ")"
    part = "(" + ", ".join(ring(r) for r in c) + ")" if f["geometry"]["type"] == "Polygon" else \
        "(" + ", ".join("(" + ", ".join(ring(r) for r in p) + ")" for p in c) + ")"
    return f'{y:.8f},{x:.8f},90.1234,0.8123,"{f["geometry"]["type"].upper()}{part}",48Q3CJ2M+2X\n'.encode()


class Google(http.server.BaseHTTPRequestHandler):
    """files: {cell: bytes}. trouble(number of this request) may return "cut" (half of it, then nothing) or a status."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        s = self.server
        name, (first, last) = re.search(r"/(\w+)_buildings", self.path)[1], map(int, re.findall(r"\d+", self.headers["Range"]))
        with s.lock:
            s.asked.append((name, first, last))
            trouble = s.trouble(len(s.asked))
        if name not in s.files or isinstance(trouble, int):
            self.send_response(trouble if isinstance(trouble, int) else 404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = s.files[name]
        part = data[first:last + 1]
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {first}-{first + len(part) - 1}/{len(data)}")
        self.send_header("ETag", f'"{zlib.crc32(data):x}"')
        self.send_header("Content-Length", str(len(part)))
        self.end_headers()
        if s.slow_s and last > first:
            time.sleep(s.slow_s)
        if trouble == "cut":
            self.wfile.write(part[:len(part) // 2])
            self.close_connection = True
            self.connection.close()
            return
        with contextlib.suppress(OSError):
            self.wfile.write(part)


class Files(test_outlines.OutlineTest):
    for _name in [n for n in dir(test_outlines.OutlineTest) if n.startswith("test_")]:
        locals()[_name] = None   # they run in their own file
    del _name

    def setUp(self):
        super().setUp()
        s = self.google = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Google)
        s.daemon_threads, s.lock, s.files, s.asked, s.trouble, s.slow_s = True, threading.Lock(), {}, [], lambda n: None, 0
        threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        for p in (patch.object(ob_files, "URL", f"http://127.0.0.1:{s.server_port}/{{}}_buildings.csv.gz"),
                  patch.object(ob_files, "PIECE", 20_000), patch.object(ob_files, "PARALLEL", 2), patch.object(ob_files, "WAITS", (0.01, 0.01)),
                  patch.object(ob_files, "FIRST_WAITS", (0.01,)), patch.object(ob_files, "FREE_GB", 0),
                  patch.object(analysis, "TIMING", areas.DIR.parent / "timing.json"),
                  patch.dict(os.environ, {"no_proxy": "127.0.0.1", "NO_PROXY": "127.0.0.1"}),
                  contextlib.redirect_stdout(io.StringIO())):
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)

    def city(self, n=3000, seed=3):
        """Buildings in and around BOX, some of two parts or with a courtyard."""
        rnd, out = random.Random(seed), []
        for i in range(n):
            x, y = rnd.uniform(BOX[0] - .01, BOX[2] + .01), rnd.uniform(BOX[1] - .01, BOX[3] + .01)
            f = square(x, y, rnd.uniform(4, 30))
            ring = f["geometry"]["coordinates"][0]
            if i % 10 == 0:
                f["geometry"]["coordinates"].append([[x, y], [x + 1e-6, y], [x, y + 1e-6], [x, y]])
            elif i % 10 == 1:
                f["geometry"] = {"type": "MultiPolygon", "coordinates": [[ring], [[[a + 5e-4, b] for a, b in ring]]]}
            out.append(f)
        return out

    def place(self, seed=5):
        """A saved area with heights that differ everywhere."""
        aid = self.area()
        with np.load(areas.DIR / f"{aid}.npz") as z:
            ob, g = np.random.default_rng(seed).integers(50, 900, z["ob"].shape).astype(np.int16), z["g"]
        ob[:40, :60] = areas.NODATA
        np.savez(areas.DIR / f"{aid}.npz", ob=ob, g=g)
        areas._cache.clear()
        return aid

    def fill(self, features, members=3):
        """The file that holds BOX: several .gz one after the other, as they may come."""
        lines = [line(f) for f in features]
        k = -(-len(lines) // members)
        self.google.files["95bd"] = b"".join(gzip.compress(b"".join(lines[i:i + k])) for i in range(0, len(lines), k))

    def rows(self, aid):
        db = sqlite3.connect(outlines.path(aid))
        try:
            self.assertEqual(db.execute("SELECT rtreecheck('idx')").fetchone(), ("ok",))
            self.assertEqual(db.execute("SELECT count(*) FROM idx JOIN b USING(id)").fetchone(), db.execute("SELECT count(*) FROM b").fetchone())
            return sorted((h, zlib.decompress(g)) for h, g in db.execute("SELECT h, geom FROM b"))
        finally:
            db.close()

    # ------------------------------------------------------------ which files
    def test_cells_are_googles(self):
        self.assertEqual(ob_files.cells([c[0] for c in CELLS], [c[1] for c in CELLS]), [c[2] for c in CELLS])

    def test_every_building_of_a_box_is_in_one_of_its_files(self):
        rnd = np.random.default_rng(1)
        for w, s in ((-58.63, -34.75), (-58.9, -34.5), (-58.3, -34.9), (36.7, -1.4), (179.6, -17)):
            box = (w, s, w + .35, s + .27)
            self.assertLessEqual(set(ob_files.cells(rnd.uniform(w, w + .35, 4000), rnd.uniform(s, s + .27, 4000))), set(ob_files.tokens(box)))
        self.assertEqual(ob_files.tokens(BOX), ["95bd"])

    # ------------------------------------------------------------ reading
    def test_lines_are_read_the_same_with_and_without_the_library(self):
        good = [line(f) for f in self.city(400)]
        odd = [b'0.00001,5.1e-05,9,0.7,"POLYGON((5.1e-05 1E-5, 6.2e-05 1e-5, +0.00006 2e-05, 5.1e-05 1E-5))",X\n',
               b'-34.59,-58.45,9,0.7,"MULTIPOLYGON (((-58.45 -34.59, -58.44 -34.59, -58.44 -34.58), (-58.449 -34.589, -58.448 -34.589, -58.448 -34.588)), ((-58.4 -34.5, -58.3 -34.5, -58.3 -34.4)))",X\n',
               b"\n", b"\r\n",
               b"latitude,longitude,area_in_meters,confidence,geometry,full_plus_code\n",      # not readable from here on
               b'-34.59,-58.45,9,0.7,"POLYGON((-58.45 -34.59, -58.44",X\n', b'-34.59,-58.45,9,0.7,"POINT(-58.45 -34.59)",X\n',
               b'-34.59,-58.45,9,0.7,"POLYGON((-58.45 -34.59, -58.44 -34.59))",X\n', b"-34.59\n", b"-34.59,-58.45\n",
               b'-34.59,-58.45,9,0.7,"POLYGON((-58.45 -134.59, -58.44 -34.59, -58.44 -34.58))",X\n']
        text = b"".join(good[:200] + odd + good[200:]) + b'-34.59,-58.45,9,0.7,"POLYGON((-58.45 -34.59, -58.44 -34.59, -58.44 -34.58))",X'   # no line end
        for box in (EVERYWHERE, BOX):
            got = outlines.read_rows(text, box)
            with no_library():
                ref = outlines.read_rows(text, box)
            for a, b in zip(got[0], ref[0]):
                np.testing.assert_array_equal(a, b)
            self.assertEqual(got[1:], ref[1:])
            self.assertEqual(got[1:], (410, 7))
            self.assertEqual(len(got[0].rings), 403 if box == EVERYWHERE else sum(
                BOX[0] <= x <= BOX[2] and BOX[1] <= y <= BOX[3] for x, y in (tuple(round(v, 8) for v in middle(f)) for f in self.city(400))) + 2)

    def test_the_same_shapes_as_from_earth_engine(self):
        f = self.city(300)
        for a, b in zip(outlines.read_rows(b"".join(map(line, f)), EVERYWHERE)[0], outlines.shapes_of(f)):
            np.testing.assert_array_equal(a, b)

    # ------------------------------------------------------------ roofs: library, numpy, Pillow
    def test_roofs_are_the_same_with_and_without_the_library(self):
        area, rnd, f = areas.load(self.place()), random.Random(8), self.city(1500)
        for _ in range(400):   # odd shapes: crossing themselves, flat, a single spot, over the area's edge
            x, y = rnd.uniform(BOX[0] - 1e-4, BOX[2]), rnd.uniform(BOX[1], BOX[3] + 1e-4)
            r = [[x + rnd.uniform(-2, 2) * 1e-4, y + rnd.uniform(-2, 2) * 1e-4 * rnd.choice((0, 1))] for _ in range(rnd.randint(3, 12))]
            f.append({"geometry": {"type": "Polygon", "coordinates": [r + r[:rnd.randint(0, 1)]]}})
        turn = np.linspace(0, 2 * math.pi, 9000)   # longer than one block of a zlib stream
        f.append({"geometry": {"type": "Polygon", "coordinates": [np.column_stack((-58.445 + .004 * np.cos(turn), -34.59 + .003 * np.sin(turn))).tolist()]}})
        shapes = outlines.shapes_of(f)
        wide = areas.Area({**area.meta, "ob_grid": [area.lon0, area.lat1, area.dlon, area.dlat], "g_grid": [area.glon0, area.glat1, area.gstep]},
                          area.ob.astype(np.int32) * 40, area.g)
        wide.ob[area.ob == areas.NODATA] = areas.NODATA
        for place in (area, wide):
            got = outlines.make(place, shapes, BOX)
            with no_library():
                ref = outlines.make(place, shapes, BOX)
            self.assertTrue(800 < len(got.size) < len(f))
            np.testing.assert_array_equal(got.height, ref.height)
            np.testing.assert_array_equal(got.box, ref.box)
            self.assertEqual(*([zlib.decompress(m.geom[e - n:e]) for n, e in zip(m.size.tolist(), np.cumsum(m.size).tolist())]
                               for m in (got, ref)))
            self.assertGreater(got.size.max(), 70_000)

    def test_a_clipped_height_of_an_old_area_is_refused(self):
        aid = self.area([(-58.45, -34.59, 30, 30.0)])
        area = areas.load(aid)
        area.ob = np.where(area.ob == 300, 32767, area.ob).astype(np.int16)
        shapes = outlines.shapes_of([square(-58.45, -34.59, 20)])
        for how in (contextlib.nullcontext, no_library):
            with how(), self.assertRaisesRegex(ValueError, "clipped"):
                outlines.make(area, shapes, EVERYWHERE)

    def test_the_points_inside_are_those_pillow_paints(self):
        rnd, differ, seen = random.Random(2), 0, 0
        for _ in range(300):
            m, s = rnd.uniform(0, 3), rnd.uniform(3, 14)
            a = np.sort([rnd.uniform(0, 2 * math.pi) for _ in range(rnd.randint(3, 8))])
            v = np.column_stack((20 + s * np.cos(a + m), 20 + s * np.sin(a + m))).astype(int)
            img = Image.new("1", (40, 40))
            ImageDraw.Draw(img).polygon(v.ravel().tolist(), fill=1)
            _, col, row = outlines.covered(v.astype(np.int64), np.array([len(v)]), np.array([0]), np.array([0]))
            mine = np.zeros((40, 40), bool)
            mine[row, col] = True
            differ, seen = differ + int((mine != np.asarray(img)).sum()), seen + int(mine.sum())
        self.assertLess(differ, seen / 100)

    # ------------------------------------------------------------ the file that is made
    def test_the_index_finds_what_a_look_at_every_box_finds(self):
        rnd = np.random.default_rng(6)
        for n in (1, 2, 51, 52, 2601, 2602, 6000):
            x, y = rnd.integers(-584600000, -584300000, n), rnd.integers(-346000000, -345800000, n)
            box = np.column_stack((x, x + rnd.integers(0, 4000, n), y, y + rnd.integers(0, 4000, n))).astype(np.int32)
            box = box[outlines.by_place(box[:, 0] + 0.0, box[:, 2] + 0.0)]
            db = sqlite3.connect(":memory:")
            db.execute("CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy)")
            outlines.fill_index(db, box)
            self.assertEqual(db.execute("SELECT rtreecheck('idx')").fetchone(), ("ok",), n)
            self.assertEqual(db.execute("SELECT count(*) FROM idx").fetchone(), (n,))
            for _ in range(20):
                a, b = rnd.uniform(-58.46, -58.43), rnd.uniform(-34.6, -34.58)
                q = a + .002, a, b + .002, b
                got = {i for i, in db.execute("SELECT id FROM idx WHERE minx <= ? AND maxx >= ? AND miny <= ? AND maxy >= ?", q)}
                d = box / 1e7
                want = set((np.flatnonzero((d[:, 0] <= q[0]) & (d[:, 1] >= q[1]) & (d[:, 2] <= q[2]) & (d[:, 3] >= q[3])) + 1).tolist())
                self.assertLessEqual(want, got)                  # 4-byte numbers: a box may be 0.4 m larger, never smaller
                self.assertLess(len(got) - len(want), 10)
            db.close()

    # ------------------------------------------------------------ the whole way
    def download(self, aid, **more):
        steps = []
        return outlines.download(aid, progress=lambda *a: steps.append(a), **more), steps

    def no_earth_engine(self):
        return patch.object(outlines, "from_earth_engine", side_effect=AssertionError("Earth Engine was asked"))

    def test_the_same_outlines_from_the_files_as_from_earth_engine(self):
        aid, f = self.place(), self.city()
        self.fill(f)
        server, area = Server(f), areas.load(aid)
        with outlines.Store(aid) as new:
            for k, made in test_outlines.fetched(server, area, workers=4):
                new.add(made, k)
            count = new.finish()
        want = self.rows(aid)
        for how in (contextlib.nullcontext, no_library):
            outlines.remove(aid)
            with how(), self.no_earth_engine(), patch.object(outlines, "SQUARE_S", 100):
                n, steps = self.download(aid)
            self.assertEqual((n, self.rows(aid)), (count, want))
        self.assertGreater(count, 800)
        self.assertEqual((steps[0][2], steps[-1]), ("MB", (0, 0, "save")))
        pieces = [a for a in self.google.asked if a[2] > 0]
        self.assertEqual(len(pieces), len(set(pieces)))             # each once, and the second time from the disk
        self.assertFalse(outlines.unfinished(aid).exists())
        self.assertEqual([p.name for p in areas.DIR.glob("*.tmp*")], [])

    def test_no_file_there_is_not_believed_alone(self):
        aid = self.place()                                          # no buildings there, or Google moved its files
        with patch.object(outlines, "SQUARE_S", 100), patch.object(outlines, "from_earth_engine", return_value=0) as ee:
            self.assertEqual(self.download(aid)[0], 0)              # Earth Engine says which
            self.assertEqual(ee.call_count, 1)
            with self.assertRaisesRegex(ValueError, "no file"):
                self.download(aid, ee_ok=False)
        self.assertNotIn("outlines", areas.metas()[0])

    def test_squares_from_earth_engine_survive_a_try_with_the_files(self):
        aid, f = self.place(), self.city(1500)
        self.fill(f)
        self.google.slow_s = 0.05
        with outlines.Store(aid) as new:                            # a download from Earth Engine that was stopped
            new.add(outlines.make(areas.load(aid), outlines.shapes_of(f[:50]), BOX), 2)
        with patch.object(outlines, "SQUARE_S", 100), patch.object(outlines, "from_earth_engine", return_value=7), \
                patch.object(ob_files.Files, "speed", lambda self: 1.0):
            self.assertEqual(self.download(aid)[0], 7)              # the files came too slowly
        with outlines.Store(aid) as again:
            self.assertEqual(again.done, {2})
        with self.no_earth_engine(), patch.object(outlines, "SQUARE_S", 100):
            self.assertGreater(self.download(aid)[0], 400)
        self.assertEqual([p.name for p in areas.DIR.glob("*.tmp*")], [])

    # ------------------------------------------------------------ while the heights come in
    def test_the_files_come_while_the_heights_do(self):
        self.fill(self.city())
        whole = math.ceil(len(self.google.files["95bd"]) / 20_000)

        def heights(area_id, progress=None):                        # areas.download(): Earth Engine, minutes
            for _ in range(500):
                if len(ob_files.File("95bd").done) == whole:
                    break
                time.sleep(0.01)
            made = self.place()                                     # under the name the job has
            for end in (".npz", ".json"):
                (areas.DIR / (made + end)).rename(areas.DIR / (area_id + end))
            note = areas.DIR / f"{area_id}.json"
            note.write_text(note.read_text().replace(made, area_id))
            areas.unlink(areas.unfinished_file(area_id))
        with self.no_earth_engine(), patch.object(outlines, "SQUARE_S", 100), patch.object(areas, "download", heights):
            areas.start(BOX, "new")
            self.wait()
        self.assertRegex(areas.job()["note"], r"^[1-9][\d,]+ building outlines")
        pieces = [a for a in self.google.asked if a[2] > 0]
        self.assertEqual((len(pieces), len(set(pieces))), (whole, whole))   # each once

    def test_heights_that_fail_stop_the_files_too(self):
        self.fill(self.city())
        self.google.slow_s = 0.1
        before = threading.active_count()
        for error, state in ((areas.Stopped(), "idle"), (OSError("no internet"), "error")):
            with patch.object(outlines, "SQUARE_S", 100), patch.object(areas, "download", side_effect=error):
                areas.start(BOX, "new")
                self.wait()
            self.assertEqual(areas.job()["state"], state)
        for _ in range(300):
            if threading.active_count() <= before:
                break
            time.sleep(0.01)
        self.assertLessEqual(threading.active_count(), before)
        self.assertEqual(areas.metas(), [])

    def test_a_small_area_does_not_bring_the_files(self):
        self.fill(self.city())
        with patch.object(outlines, "SQUARE_S", 1e-9), outlines.ahead(BOX):
            time.sleep(0.3)
        self.assertEqual([a for a in self.google.asked if a[2] > 0], [])

    def wait(self):
        for _ in range(1500):
            if areas.job()["state"] != "running":
                return
            time.sleep(0.01)
        self.fail("still running")

    def test_a_bad_connection_is_tried_again(self):
        aid, f = self.place(), self.city(1500)
        self.fill(f)
        self.google.trouble = lambda n: {2: "cut", 3: 503, 5: "cut"}.get(n)
        with self.no_earth_engine(), patch.object(outlines, "SQUARE_S", 100):
            n, steps = self.download(aid)
        self.assertGreater(n, 400)
        mb = [s for s in steps if s[2:] == ("MB",)]
        self.assertEqual(mb[-1][0], mb[-1][1])

    def test_stop_and_go_on(self):
        aid, f = self.place(), self.city()
        self.fill(f)
        self.google.slow_s = 0.2
        whole = len(self.google.files["95bd"])

        def stop():                                                 # the 4th piece is asked for: two or more are here
            return len([a for a in self.google.asked if a[2] > 0]) > 3
        with self.no_earth_engine(), patch.object(outlines, "SQUARE_S", 100):
            with self.assertRaises(areas.Stopped):
                self.download(aid, stopped=stop)
            self.assertNotIn("outlines", areas.metas()[0])
            had = len(ob_files.File("95bd").done)
            self.assertTrue(0 < had < math.ceil(whole / 20_000), had)
            areas.tidy()                                            # the app starts again
            del self.google.asked[:]
            n, _ = self.download(aid)
        self.assertEqual(len([a for a in self.google.asked if a[2] > 0]), math.ceil(whole / 20_000) - had)
        self.assertGreater(n, 800)

    def test_a_damaged_file_is_not_used_again(self):
        aid = self.place()
        self.fill(self.city(1500))
        with patch.object(outlines, "SQUARE_S", 100), patch.object(outlines, "from_earth_engine", return_value=7) as ee:
            self.download(aid)
            file = ob_files.folder() / "95bd.csv.gz"
            data = bytearray(file.read_bytes())
            data[len(data) // 2:len(data) // 2 + 50] = bytes(50)
            file.write_bytes(data)
            self.assertEqual(self.download(aid)[0], 7)              # this time Earth Engine...
            self.assertFalse(file.exists())
            ee.side_effect = AssertionError
            self.assertGreater(self.download(aid)[0], 400)          # ...and the next time a new copy

    def test_another_kind_of_file_is_not_believed(self):
        aid = self.place()
        self.google.files["95bd"] = gzip.compress(b"<html>Sorry, we moved</html>\n" * 500)
        with patch.object(outlines, "SQUARE_S", 100):
            with patch.object(outlines, "from_earth_engine", return_value=7):
                self.assertEqual(self.download(aid)[0], 7)
            with self.no_earth_engine(), self.assertRaisesRegex(ValueError, "not as expected"):
                self.download(aid, ee_ok=False)                     # no Earth Engine either: said as it is
        self.assertNotIn("outlines", areas.metas()[0])

    def test_the_faster_way_is_taken(self):
        aid = self.place()
        self.fill(self.city(1500))
        self.google.slow_s = 0.05
        with patch.object(outlines, "from_earth_engine", return_value=7) as ee:
            with patch.object(outlines, "SQUARE_S", 1e-9):          # a small area: not even begun
                self.assertEqual(self.download(aid)[0], 7)
                self.assertEqual([a for a in self.google.asked if a[2] > 0], [])
                self.assertFalse(ob_files.folder().exists())
                self.assertGreater(self.download(aid, ee_ok=False)[0], 400)   # Earth Engine does not work: the files anyway
            ob_files.File("95bd").remove()
            with patch.object(outlines, "SQUARE_S", 100), patch.object(ob_files.Files, "speed", lambda self: 1.0):   # 1 byte a second
                self.assertEqual(self.download(aid)[0], 7)
                self.assertEqual(list(ob_files.folder().iterdir()), [])
            self.assertEqual(ee.call_count, 2)

    def test_files_go_after_a_week_or_when_the_disk_is_full(self):
        aid = self.place()
        self.fill(self.city(300))
        with self.no_earth_engine(), patch.object(outlines, "SQUARE_S", 100):
            self.download(aid)
            kept = sorted(p.name for p in ob_files.folder().iterdir())
            self.assertEqual(kept, ["95bd.csv.gz", "95bd.json"])
            areas.tidy()
            self.assertEqual(sorted(p.name for p in ob_files.folder().iterdir()), kept)
            for p in ob_files.folder().iterdir():
                os.utime(p, (time.time() - 8 * 86400,) * 2)
            areas.tidy()
            self.assertEqual(list(ob_files.folder().iterdir()), [])
            with patch.object(ob_files, "FREE_GB", 1e9):
                self.download(aid)
            self.assertEqual(list(ob_files.folder().iterdir()), [])

    def test_seconds_to_go(self):
        p = areas.Pace()
        self.assertIsNone(p.left(0, 600, "MB", 100))
        self.assertIsNone(p.left(5, 600, "MB", 101))                # too early to tell
        self.assertEqual(p.left(50, 600, "MB", 105), 55)
        self.assertEqual(p.left(50, 600, "MB", 200), None)          # nothing came for a while
        self.assertIsNone(p.left(3, 10, "part", 201))               # something else is counted now


if __name__ == "__main__":
    unittest.main()
