"""Building outlines of downloaded areas (outlines.py): each building once, its height from the pixels
inside it, the same roof on the map and at the mouse, and nothing changed in the checks."""
import libpath  # noqa: F401  (lib/ on the path)
import io
import json
import math
import sqlite3
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    from PIL import Image
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy, pillow and shapely needed")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_areas  # noqa: E402

import analysis  # noqa: E402
import areas  # noqa: E402
import city  # noqa: E402
import outlines  # noqa: E402
import route_file  # noqa: E402

BOX = (-58.46, -34.60, -58.43, -34.58)   # 2.7 x 2.2 km
KX = areas.KX * math.cos(math.radians(-34.59))
LON0, LAT0 = -58.455 + 10 / KX, -34.595 + 10 / areas.KY   # the first building of the made-up city data


def square(lon, lat, side_m, kind="Polygon"):
    """A GeoJSON feature: a square with its middle at lon, lat."""
    x, y = side_m / 2 / KX, side_m / 2 / areas.KY
    ring = [[lon - x, lat - y], [lon + x, lat - y], [lon + x, lat + y], [lon - x, lat + y], [lon - x, lat - y]]
    return {"type": "Feature", "properties": {"confidence": 0.9},
            "geometry": {"type": kind, "coordinates": [ring] if kind == "Polygon" else [[ring]]}}


def middle(f):
    c = f["geometry"]["coordinates"]
    while isinstance(c[0][0], list):
        c = c[0]
    return (min(p[0] for p in c) + max(p[0] for p in c)) / 2, (min(p[1] for p in c) + max(p[1] for p in c)) / 2


class Server:
    """Google's outlines: the features touching a box, at most LIMIT, in the order it has them."""
    def __init__(self, features):
        self.f, self.asked = features, []
        self.box = [(min(p[0] for p in r), min(p[1] for p in r), max(p[0] for p in r), max(p[1] for p in r))
                    for r in ([p for ring in outlines.rings(f["geometry"]) for p in ring] for f in features)]

    def __call__(self, box):
        self.asked.append(box)
        w, s, e, n = box
        return [f for f, b in zip(self.f, self.box) if b[0] <= e and b[2] >= w and b[1] <= n and b[3] >= s][:outlines.LIMIT]


EVERYWHERE = (-180, -90, 180, 90)


def fetched(server, area, boxes=None, workers=1):
    """What Earth Engine's way makes of a box: [(square, Made)]."""
    boxes = boxes or outlines.squares(BOX)
    across = len({b[0] for b in boxes})
    return list(outlines.fetch_all(server, list(enumerate(boxes)), across, lambda box, shapes: outlines.make(area, shapes, box), workers))


def roofs(area, features):
    """The roof of each feature in metres, nan without one."""
    got = [outlines.make(area, outlines.shapes_of([f]), EVERYWHERE) for f in features]
    return np.array([m.height[0] / 10 if len(m.size) else np.nan for m in got])


def made(tops, features):
    """Features with roofs given by hand."""
    n, shapes = len(features), outlines.shapes_of(features)
    flat = areas.Area({"bbox": BOX, "ob_grid": (-180, 90, 90, 90), "g_grid": (0, 0, 1)}, np.zeros((2, 4), np.int16), np.zeros((1, 1), np.float32))
    return outlines.make(flat, shapes, EVERYWHERE)._replace(height=np.round(np.array(tops) * 10).astype(np.int32)) if n else None


class OutlineTest(test_areas.AreaTest):   # its setUp(): a data folder of its own
    for _name in [n for n in dir(test_areas.AreaTest) if n.startswith("test_")]:
        locals()[_name] = None   # its tests run in their own file
    del _name

    def setUp(self):
        super().setUp()
        for p in (patch.dict(outlines._open, clear=True), patch.object(outlines, "warm")):   # warm: a thread of its own
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: [outlines.forget(a) for a in list(outlines._open)])   # Windows: closed before the folder goes

    def area(self, paint=(), base=10.0, bbox=BOX):
        """A saved area, `base` m everywhere, with paint = [(lon, lat, side m, height m)] on it."""
        lon0, lat1, dlon, dlat, w, h = areas.ob_grid(bbox)
        ob = np.full((h, w), round(base * 10), np.int16)
        lon, lat = lon0 + (np.arange(w) + .5) * dlon, lat1 - (np.arange(h) + .5) * dlat
        for x, y, side, top in paint:
            ob[np.ix_(np.abs(lat - y) * areas.KY <= side / 2, np.abs(lon - x) * KX <= side / 2)] = round(top * 10)
        glon0, glat1, gstep, gw, gh = areas.g_grid(bbox)
        return areas.save(bbox, "test", ob, np.full((gh, gw), 4.0, np.float32), (lon0, lat1, dlon, dlat),
                          (glon0, glat1, gstep), "fabdem")

    def put(self, aid, features):
        with outlines.Store(aid) as new:
            new.add(outlines.make(areas.load(aid), outlines.shapes_of(features), EVERYWHERE), 0)
            return new.finish()

    # ------------------------------------------------------------ which buildings
    def test_every_building_once_also_where_many_stand_and_on_the_lines(self):
        rnd = np.random.default_rng(4)
        w, s, e, n = BOX
        far = np.column_stack((rnd.uniform(w, e, 3000), rnd.uniform(s, n, 3000)))
        near = np.column_stack((rnd.uniform(w, w + .004, 4000), rnd.uniform(s, s + .004, 4000)))   # a crowded corner
        boxes = outlines.squares(BOX)
        lines = np.array([(b[2], (b[1] + b[3]) / 2) for b in boxes] + [((b[0] + b[2]) / 2, b[3]) for b in boxes])
        server = Server([square(x, y, 8) for x, y in np.concatenate((far, near, lines))])
        area = areas.load(self.area(bbox=(w - .01, s - .01, e + .01, n + .01)))
        for workers in (1, 8):
            del server.asked[:]
            with patch.object(outlines, "LIMIT", 500):
                got = fetched(server, area, boxes, workers)
            self.assertEqual(sorted(i for i, _ in got), list(range(len(boxes))))
            got = [m for _, m in got]
            mids = [(a + b, c + d) for m in got for a, b, c, d in m.box.tolist()]   # twice the middle, 1e-7 degrees
            all_ = np.array([middle(f) for f in server.f])
            inside = (all_[:, 0] >= w) & (all_[:, 0] < e - 1e-6) & (all_[:, 1] >= s) & (all_[:, 1] < n - 1e-6)
            self.assertEqual(len(mids), len(set(mids)))                 # none twice
            found = {(round(x / 20), round(y / 20)) for x, y in mids}                # 1e-6 degrees, give or take one
            missing = [(x, y) for x, y in np.round(all_[inside] * 1e6).astype(int).tolist()
                       if not any((x + i, y + j) in found for i in (-1, 0, 1) for j in (-1, 0, 1))]
            self.assertEqual(missing, [])
            self.assertLessEqual(abs(len(mids) - inside.sum()), len(lines))   # else only the box's own edge
            self.assertGreater(len(server.asked), len(boxes))           # the crowded squares were cut

    def test_full_squares_all_around_are_cut_before_asking(self):
        rnd = np.random.default_rng(5)
        w, s, e, n = BOX
        server, area = Server([square(x, y, 8) for x, y in zip(rnd.uniform(w, e, 3000), rnd.uniform(s, n, 3000))]), areas.load(self.area())
        with patch.object(outlines, "LIMIT", 300):
            got = sum(len(m.size) for _, m in fetched(server, area))
        self.assertGreater(got, 2980)
        self.assertLess(len(server.asked), 5 * len(outlines.squares(BOX)))   # each whole, then in four

    def test_an_error_or_stop_ends_all_requests(self):
        calls = []

        def ask(box):
            calls.append(box)
            time.sleep(0.02)
            if len(calls) > 2:
                raise areas.Stopped()
            return []
        with self.assertRaises(areas.Stopped):
            fetched(ask, areas.load(self.area()), outlines.squares((-58.5, -34.7, -58.3, -34.5)), workers=4)
        self.assertLess(len(calls), 12)

    def test_what_is_on_its_way_at_a_stop_is_kept(self):
        """The others' answers come after the one that failed: they are not asked for again."""
        boxes, said = outlines.squares((-58.5, -34.7, -58.3, -34.5)), []

        def ask(box):
            if box == boxes[1]:
                raise areas.Stopped()
            time.sleep(0.1)
            said.append(box)
            return []
        got, area = [], areas.load(self.area())
        with self.assertRaises(areas.Stopped):
            for i, _ in outlines.fetch_all(ask, list(enumerate(boxes)), 16, lambda box, shapes: outlines.make(area, shapes, box), 5):
                got.append(boxes[i])
        self.assertEqual(len(got), 4)
        self.assertEqual(sorted(got), sorted(said))

    def test_squares_cover_the_box_without_gaps(self):
        b = outlines.squares(BOX)
        self.assertEqual((min(x[0] for x in b), min(x[1] for x in b), max(x[2] for x in b), max(x[3] for x in b)), BOX)
        self.assertEqual(len(b), len({x[0] for x in b}) * len({x[1] for x in b}))
        self.assertEqual({x[0] for x in b} - {x[2] for x in b}, {BOX[0]})   # each square starts where another ends
        self.assertEqual(areas.estimate(BOX)["outline_requests"], len(b))

    def test_shapes_of_every_kind(self):
        ring = [[0, 0], [1, 0], [1, 1], [0, 0]]
        hole = [[.4, .4], [.6, .4], [.6, .6], [.4, .4]]
        self.assertEqual(len(outlines.rings({"type": "Polygon", "coordinates": [ring, hole]})), 1)   # no holes
        self.assertEqual(len(outlines.rings({"type": "MultiPolygon", "coordinates": [[ring], [ring]]})), 2)
        self.assertEqual(len(outlines.rings({"type": "GeometryCollection", "geometries": [
            {"type": "Point", "coordinates": [0, 0]}, {"type": "Polygon", "coordinates": [ring]}]})), 1)
        for nothing in (None, {}, {"type": "Point", "coordinates": [0, 0]}, {"type": "Polygon", "coordinates": []},
                        {"type": "Polygon", "coordinates": [[[0, 0], [1, 1]]]}):
            self.assertEqual(outlines.rings(nothing), [])

    # ------------------------------------------------------------ heights
    def test_height_comes_from_inside_the_outline(self):
        a, b, c = (-58.450, -34.590), (-58.4495, -34.590), (-58.44, -34.585)
        aid = self.area([(*a, 40, 30.0), (*b, 40, 60.0), (*c, 60, 45.0)])
        small = square(*c, 2.5)                                     # smaller than a pixel, inside a big one
        got = roofs(areas.load(aid), [square(*a, 40), square(*b, 40), square(*c, 60, "MultiPolygon"), small,
                                      square(-58.455, -34.595, 20), square(-58.30, -34.59, 20)])
        np.testing.assert_allclose(got[:5], [30, 60, 45, 45, 10])   # the 60 m tower next door does not count in a
        self.assertTrue(np.isnan(got[5]))                           # outside the area: no height, not 0

    def test_one_high_pixel_is_not_the_roof(self):
        at = (-58.45, -34.59)
        aid = self.area([(*at, 40, 20.0), (-58.45 + 16 / KX, -34.59, 4, 90.0)])
        self.assertEqual(roofs(areas.load(aid), [square(*at, 40)])[0], 20)

    # ------------------------------------------------------------ map and mouse
    def test_map_colour_and_label_are_the_same_roof(self):
        a, b = (-58.450, -34.590), (-58.4494, -34.590)
        aid = self.area([(*a, 30, 30.0), (*b, 30, 75.0)])
        self.assertIsNone(outlines.stamp())
        self.assertEqual(self.put(aid, [square(*a, 30), square(*b, 30)]), 2)
        self.assertEqual(areas.metas()[0]["outlines"], 2)
        self.assertIsNotNone(outlines.stamp())
        z, n = 18, 2 ** 18
        for (lon, lat), top in ((a, 30), (b, 75)):
            s = math.sin(math.radians(lat))
            px, py = (lon + 180) / 360 * n * 256, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n * 256
            img = Image.open(io.BytesIO(outlines.tile(z, int(px // 256), int(py // 256)))).convert("RGBA")
            seen = img.getpixel((int(px % 256), int(py % 256)))
            self.assertTrue(all(abs(x - y) <= 1 for x, y in zip(seen[:3], city.colour(top))), (seen, city.colour(top)))
            got = analysis.ob_at(lon, lat, ee_ok=False, near=0.5)
            self.assertEqual((got["roof"], got["ground"]), (top, 4.0))
            self.assertNotIn("roof", analysis.ob_at(lon, lat, ee_ok=False))   # the map does not show outlines
        self.assertNotIn("roof", analysis.ob_at(-58.455, -34.595, ee_ok=False, near=0.5))   # no outline: the pixels, as before
        empty = Image.open(io.BytesIO(outlines.tile(18, 0, 0)))
        self.assertEqual(empty.getextrema()[3], (0, 0))

    def test_two_areas_the_newest_on_top(self):
        at = (-58.45, -34.59)
        old = self.area([(*at, 30, 30.0)])
        time.sleep(0.01)
        new = self.area([(*at, 30, 80.0)])
        for aid in (old, new):
            self.put(aid, [square(*at, 30)])
        self.assertEqual(outlines.roof_at(*at), 80)
        before = outlines.stamp()
        areas.remove(new)
        self.assertFalse(outlines.path(new).exists())
        self.assertEqual(outlines.roof_at(*at), 30)
        self.assertNotEqual(outlines.stamp(), before)

    # ------------------------------------------------------------ under the city data
    def town(self, name="city.sqlite", spots=None):
        """City data: 10 m buildings every 50 m over 6 x 4 coverage squares (the 2 x 2 in the middle are full
        ones, the ring around them its edge), or at `spots` [(lon, lat)]."""
        import build_city
        if spots is None:
            spots = [(LON0 + i * 50 / KX, LAT0 + j * 50 / areas.KY) for i in range(29) for j in range(22)]
        f = Path(self.tmp.name) / name
        db = sqlite3.connect(f)
        db.executescript("""
            CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
            CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
            CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
            CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);""")
        cells = set()
        for n, (lon, lat) in enumerate(spots, 1):
            ring = square(lon, lat, 10)["geometry"]["coordinates"][0]
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            db.execute("INSERT INTO idx VALUES (?,?,?,?,?)", (n, min(xs), max(xs), min(ys), max(ys)))
            db.execute("INSERT INTO b VALUES (?,?,?)", (n, 50.0, build_city.pack([[tuple(p) for p in ring]])))
            cells.update(build_city._cells(min(xs), max(xs), min(ys), max(ys)))
        db.executemany("INSERT INTO cover VALUES (?,?)", sorted(cells))
        db.executemany("INSERT INTO meta VALUES (?,?)", [("source", "test"), ("cell_deg", str(build_city.CELL_DEG)),
                                                        ("built", name), ("count", str(len(spots)))])
        db.commit()
        db.close()
        c = city.City(f)
        self.addCleanup(c.close)
        return c

    def shown(self, lon, lat, under):
        """Is an outline drawn at this point (zoom 18, and zoom 13: kept in the area's file)?"""
        out = []
        for z in (18, 13):
            n, s = 2 ** z, math.sin(math.radians(lat))
            px, py = (lon + 180) / 360 * n * 256, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n * 256
            img = Image.open(io.BytesIO(outlines.tile(z, int(px // 256), int(py // 256), under))).convert("RGBA")
            out.append(img.getpixel((int(px % 256), int(py % 256)))[3] > 0)
        return out

    def test_outlines_and_city_data_never_overlap_also_at_its_edge(self):
        town = self.town()
        cells = town.cover_grid()
        on_city = (LON0 + 2 / KX, LAT0 + 50 / areas.KY)              # edge square, 2 m beside a city building
        gap = (LON0 + 25 / KX, LAT0 + 125 / areas.KY)                 # edge square, between them
        middle = (LON0 + 275 / KX, LAT0 + 525 / areas.KY)             # a full square, between them
        outside = (LON0 - 300 / KX, LAT0 + 100 / areas.KY)            # no city data
        across = (LON0 - 5 / KX, LAT0 + 150 / areas.KY)               # half over the last city building
        grid, x0, y0, cell = cells
        def cover(lon, lat):
            return grid[math.floor(lat / cell) - y0, math.floor(lon / cell) - x0]
        self.assertEqual([cover(*p) for p in (on_city, gap, middle, outside)], [1, 1, 2, 0])
        spots = [on_city, gap, middle, outside, across]
        aid = self.area([(*p, 16, 20.0) for p in spots])
        self.assertEqual(self.put(aid, [square(*p, 8) for p in spots]), 5)
        expect = {on_city: False, gap: True, middle: False, outside: True, across: False}
        for p, seen in expect.items():
            at = p if p is not across else (p[0] - 3 / KX, p[1])   # its part outside the city building
            self.assertEqual(self.shown(*at, town), [seen, seen], p)
            self.assertEqual(self.shown(*at, None), [True, True], p)       # the city layer switched off: all of them
            self.assertEqual(outlines.roof_at(*at, 0.5, town) is not None, seen, p)
            self.assertEqual(outlines.roof_at(*at, 0.5), 20, p)
            got = analysis.ob_at(*at, ee_ok=False, near=0.5, under=town)
            self.assertEqual("roof" in got, seen, p)
        m = areas.metas()[0]
        self.assertEqual(len(outlines.under_city(m, town).ids), 3)
        # no city building under any outline left in (and in a full square none is left in): as build_city.merge()
        local = city.Local(-34.59, -58.45)
        keep = outlines._city(aid).buildings(*BOX[:2], *BOX[2:], local)
        hidden = set(outlines.under_city(m, town).ids.tolist())
        theirs = [p for p, _ in town.buildings(*BOX[:2], *BOX[2:], local).values()]
        for i, (poly, _) in keep.items():
            if any(poly.intersection(t).area > 0 for t in theirs):
                self.assertIn(i, hidden)

    def test_hidden_ones_by_their_number(self):
        ids = np.array([2, 3, 7, 40])
        for ask in (np.arange(1, 60), np.array([], int), np.array([40, 41, 10 ** 6]), [7]):
            self.assertEqual(outlines.Hidden(ids, "x").has(ask).tolist(), np.isin(np.asarray(ask, int), ids).tolist())
        self.assertEqual(outlines.Hidden(ids[:0], "x").has([1, 2]).tolist(), [False, False])

    def test_a_square_nobody_wants_any_more_is_not_drawn(self):
        aid = self.area([(LON0, LAT0, 40, 30.0)])
        self.put(aid, [square(LON0, LAT0, 20)])
        (z, x, y), = city.tiles_covering((LON0, LAT0, LON0, LAT0), (17,))
        with patch.object(outlines, "_area_tile", side_effect=AssertionError("drawn")):
            self.assertIsNone(outlines.tile(z, x, y, gone=lambda: True))
            self.assertEqual(outlines.tile(z, x + 500, y), outlines._empty())   # no area there
        self.assertTrue(np.asarray(Image.open(io.BytesIO(outlines.tile(z, x, y))).convert("RGBA")).any())
        self.assertGreater(outlines.USED[0], time.monotonic() - 5)   # warm() waits

    def test_other_city_data_other_kept_squares(self):
        at = (LON0 + 2 / KX, LAT0 + 50 / areas.KY)
        aid = self.area([(*at, 16, 20.0)])
        self.put(aid, [square(*at, 8)])
        first = self.town()
        self.assertEqual(self.shown(*at, first), [False, False])
        self.assertEqual(self.shown(*at, None), [True, True])
        moved = self.town("other.sqlite", [(at[0] + 200 / KX, at[1])])   # the building is not here any more
        self.assertIsNone(outlines.under_city(areas.metas()[0], moved))
        self.assertEqual(self.shown(*at, moved), [True, True])
        again = self.town("again.sqlite")   # new data: its own kept squares, those of the first go
        self.assertEqual(self.shown(*at, again), [False, False])
        tables = {t for t, in outlines._city(aid).conn().execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertEqual({t for t in tables if t.startswith(outlines.LOW)},
                         {outlines.LOW, outlines._low_table(outlines.under_city(areas.metas()[0], again))})

    def test_three_areas_on_one_map_square_under_the_city_data(self):
        at = (LON0 + 25 / KX, LAT0 + 125 / areas.KY)   # between two city buildings: stays
        for top in (20.0, 40.0, 60.0):
            self.put(self.area([(*at, 16, top)]), [square(*at, 8)])
            time.sleep(0.01)
        self.assertEqual(self.shown(*at, self.town()), [True, True])

    # ------------------------------------------------------------ the checks stay as they are
    def test_route_and_rays_do_not_change(self):
        at = (-58.45, -34.59)
        aid = self.area([(*at, 30, 30.0), (-58.4497, -34.59, 4, 90.0)])
        pts = route_file.Points(*(np.array([v]) for v in (0, 0.0, 0.0, at[1], at[0])))
        h0 = {"lat": -34.585, "lon": -58.445}

        def check():
            return ([v.tolist() for v in areas.route(pts, [0], 20, 1, "fabdem")],
                    [v.tolist() for v in areas.los_bins(areas.load(aid), h0, np.array([at[0]]), np.array([at[1]]), np.array([700.0]), 5, 15)])
        before = json.dumps(check())
        self.put(aid, [square(*at, 30)])
        self.assertEqual(json.dumps(check()), before)
        self.assertEqual(analysis.ob_at(*at, ee_ok=False, near=.5)["asl"], 30)

    # ------------------------------------------------------------ download
    def run_job(self, server, **more):
        """areas._run() for an area that is already here, with a made-up Earth Engine."""
        aid = more.pop("aid", None) or self.area([(-58.45, -34.59, 30, 30.0)])

        def download(area_id, progress=None, stopped=lambda: False, ee_ok=True):
            with outlines.Store(area_id) as new:
                for k, m in fetched(server, areas.load(area_id)):
                    new.add(m, k)
                    progress(k + 1, 4)
                return new.finish()
        with patch.object(outlines, "download", more.pop("download", download)):
            areas.start_outlines(aid)
            for _ in range(500):
                if areas.job()["state"] != "running":
                    break
                time.sleep(0.01)
        return aid, areas.job()

    def test_outlines_for_an_area_you_already_have(self):
        aid, j = self.run_job(Server([square(-58.45, -34.59, 30)]))
        self.assertEqual((j["state"], j["note"], j["what"]), ("done", "1 building outlines.", "outlines"))
        self.assertEqual(outlines.roof_at(-58.45, -34.59), 30)
        with self.assertRaisesRegex(ValueError, "unknown area"):
            areas.start_outlines("../../x")
        with self.assertRaisesRegex(ValueError, "unknown area"):
            areas.start_outlines("0" * 12)

    def test_a_failed_or_stopped_download_keeps_the_area(self):
        def broken(*a, **k):
            raise OSError("no internet")
        aid, j = self.run_job(None, download=broken)
        self.assertEqual((j["state"], j["error"]), ("done", None))
        self.assertIn("no internet", j["note"])

        def stop(*a, **k):
            raise areas.Stopped()
        aid, j = self.run_job(None, download=stop, aid=aid)
        self.assertIn("Stopped", j["note"])
        self.assertEqual([m["id"] for m in areas.metas()], [aid])
        self.assertNotIn("outlines", areas.metas()[0])              # the page still offers them
        self.assertIsNone(outlines.stamp())

    def test_an_error_half_way_leaves_the_old_outlines(self):
        aid = self.area([(-58.45, -34.59, 30, 30.0)])
        self.put(aid, [square(-58.45, -34.59, 30)])
        with self.assertRaises(OSError), outlines.Store(aid) as new:
            new.add(made([50.0], [square(-58.44, -34.59, 30)]), 0)
            raise OSError("cut off")
        self.assertEqual(outlines.roof_at(-58.45, -34.59), 30)
        self.assertIsNone(outlines.roof_at(-58.44, -34.59))

    def test_outside_googles_coverage(self):
        aid = self.area()
        self.assertEqual(self.put(aid, []), 0)
        self.assertEqual(areas.metas()[0]["outlines"], 0)
        self.assertFalse(outlines.path(aid).exists())
        self.assertIsNone(outlines.stamp())
        self.assertIsNone(outlines.roof_at(-58.45, -34.59))

    def test_an_area_is_not_removed_while_its_outlines_come_in(self):
        aid = self.area()
        go, seen = threading.Event(), []

        def slow(*a, **k):
            go.wait(5)
            return 0
        with patch.object(outlines, "download", slow):
            areas.start_outlines(aid)
            for f, arg in ((areas.remove, aid), (areas.start_outlines, aid)):
                try:
                    f(arg)
                except ValueError as e:
                    seen.append(str(e))
            go.set()
            for _ in range(500):
                if areas.job()["state"] != "running":
                    break
                time.sleep(0.01)
        self.assertEqual(len(seen), 2)
        areas.remove(aid)

    # ------------------------------------------------------------ the real Earth Engine library, no internet
    def test_what_is_sent_to_earth_engine(self):
        """The requests as Google's own library builds them (it comes with the list of functions its
        server knows): right table, box and limit; the answers as GeoJSON."""
        try:
            import ee
            from ee import apitestcase
            apitestcase.GetAlgorithms()
        except (ImportError, OSError):
            self.skipTest("the Earth Engine library without its test files")
        api = apitestcase.ApiTestCase()
        api.setUp()
        self.addCleanup(api.tearDown)
        server = Server([square(-58.45, -34.59, 30), square(-58.44, -34.585, 30)])
        sent = []

        def compute(obj):
            graph = json.loads(ee.serializer.toJSON(obj, for_cloud_api=True))
            values = graph["values"]

            def value(v):
                if isinstance(v, dict):
                    if "valueReference" in v:
                        return value(values[v["valueReference"]])
                    if "constantValue" in v:
                        return v["constantValue"]
                    if "arrayValue" in v:
                        return [value(x) for x in v["arrayValue"]["values"]]
                    if "functionInvocationValue" in v:
                        f = v["functionInvocationValue"]
                        return (f["functionName"], {k: value(x) for k, x in f["arguments"].items()})
                    if "functionDefinitionValue" in v:
                        return ("function", {})
                return v
            top = value(values[graph["result"]])
            count = top[0] == "Collection.size"
            name, limit = top[1]["collection"] if count else top
            self.assertEqual(name, "Collection.limit")
            text = json.dumps(limit)
            self.assertIn(outlines.ASSET, text)
            self.assertIn("Filter.intersects", text)
            box = limit["collection"][1]["filter"][1]["rightValue"]
            while not (isinstance(box, list) and len(box) == 4 or isinstance(box, tuple) and "coordinates" in box[1]):
                box = box[1].get("geometry") or box[1].get("object") or next(iter(box[1].values()))
            xy = np.array(box if isinstance(box, list) else box[1]["coordinates"]).reshape(-1, 2)
            got = server((*xy.min(0), *xy.max(0)))[:limit["limit"]]
            sent.append((count, limit["limit"]))
            return len(got) if count else {"type": "FeatureCollection", "features": got}
        ee.data.computeValue = compute
        p = patch.object(outlines, "from_files", lambda *a: None)   # Earth Engine is faster
        p.start()
        self.addCleanup(p.stop)
        aid, steps = self.area([(-58.45, -34.59, 30, 30.0)]), []
        self.assertEqual(outlines.download(aid, progress=lambda *a: steps.append(a)), 2)
        squares = len(outlines.squares(BOX))
        self.assertEqual(sorted(sent), [(False, outlines.LIMIT)] * squares + [(True, 1)])
        self.assertEqual((steps[0], steps[-2:]), ((0, squares), [(squares, squares), (0, 0, "save")]))
        self.assertEqual(outlines.roof_at(-58.45, -34.59), 30)
        with self.assertRaises(areas.Stopped):
            outlines.download(aid, stopped=lambda: True)
        # stopped half way (or the app was closed): the next time only the rest is asked for
        areas.remove(aid)
        aid, sent[:], steps[:] = self.area([(-58.45, -34.59, 30, 30.0)]), [], []
        with self.assertRaises(areas.Stopped), patch.object(analysis.EE_TABLE_LIMIT, "top", lambda: 2):   # two at a time
            outlines.download(aid, stopped=lambda: len(sent) > 3)
        had = len(sent) - 1
        self.assertTrue(0 < had < squares, had)
        self.assertTrue(outlines.unfinished(aid).is_file())
        areas.tidy()                                                # the app starts again: it is kept
        self.assertEqual(outlines.download(aid, progress=lambda *a: steps.append(a)), 2)
        self.assertEqual(len(sent), squares + 2)                    # no square a second time (2: are there any at all?)
        self.assertGreater(steps[1][0], 0)
        self.assertEqual(steps[-2], (squares, squares))
        self.assertEqual((outlines.roof_at(-58.45, -34.59), areas.metas()[0]["outlines"]), (30, 2))
        self.assertFalse(outlines.unfinished(aid).exists())

    def test_an_unfinished_file_that_cannot_be_used_is_made_again(self):
        aid, tmp = self.area([(-58.45, -34.59, 30, 30.0)]), None
        tmp = outlines.unfinished(aid)
        one = made([30.0], [square(-58.45, -34.59, 30)])
        for spoil in (lambda: tmp.write_bytes(b"not a database"), lambda: tmp.write_bytes(tmp.read_bytes()[:6000]),
                      lambda: patch.object(outlines.Store, "MADE_BY", "another way").start()):
            self.addCleanup(patch.stopall)
            with outlines.Store(aid) as new:
                new.add(one, 0)
            with outlines.Store(aid) as again:
                self.assertEqual((again.done, again.count), ({0}, 1))
            spoil()
            with outlines.Store(aid) as again:
                self.assertEqual((again.done, again.count), (set(), 0))
            tmp.unlink()

    def test_cut_off_downloads_are_tidied_up(self):
        aid = self.area()
        mine, other, half = outlines.unfinished(aid), areas.DIR / ("f" * 12 + ".outlines.tmp"), areas.DIR / (aid + ".tmp.npz")
        for f in (mine, other, half):
            f.write_bytes(b"x")
        areas.tidy()
        self.assertEqual([f.exists() for f in (mine, other, half)], [True, False, False])
        areas.remove(aid)
        self.assertFalse(mine.exists())


if __name__ == "__main__":
    unittest.main()
