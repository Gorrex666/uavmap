"""Building files read in C (build_city.quick()) give the buildings that Python gives (slow()): the same heights,
boxes, coverage squares and outlines, in the same order; and the database made of them is the one INSERT makes."""
import libpath  # noqa: F401  (lib/ on the path)
import io
import json
import random
import sqlite3
import struct
import tempfile
import unittest
import zlib
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    import shapefile
except ImportError:
    raise unittest.SkipTest("numpy and pyshp needed")

import build_city
import fast


def everything(parts):
    """What a reader gives, in one piece."""
    h, box, cell, geom, flat, other = [], [], [], [], 0, 0
    for a, b, c, d, e, f in parts:
        h += [float(v) for v in a]
        box += [tuple(map(float, v)) for v in b]
        cell += [tuple(map(int, v)) for v in c]
        geom += [zlib.decompress(v) for v in d]
        flat, other = flat + e, other + f
    return h, box, cell, geom, flat, other


HEIGHTS = ["7", "7.5", "0", "-3", "null", "true", '"12"', '"12,5 m"', '"about 9.75m"', '"+4"', '"-4"', '"none"', '"1e3"', '"\\u0031\\u0032"',
           '"12 \\u00b2"', '"ñ 15"', "1.5e1", "2E+1", "[5]", '{"a": 6}', "12345678901234567890", "0.1234567890123456789", '"3.4.5"', '"7."', "1e400"]


class GeoJson(unittest.TestCase):
    def setUp(self):
        if not fast.lib():
            self.skipTest("no fast library")
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d, self.rnd = Path(d.name), random.Random(8)

    def number(self, v):
        r = self.rnd
        return r.choice([f"{v:.7f}", f"{v:.15f}", repr(v), f"{v:.3f}00000", f"{v * 100:.12f}e-2", f"{v:.13e}", f"{v / 10:.16f}E+1", str(int(v)), f"{v:.20f}"]
                        [:9 if r.random() < .1 else 5])

    def ring(self, n=None):
        r = self.rnd
        x, y = r.uniform(-58.6, -58.3), r.uniform(-34.7, -34.5)
        n = r.choice([1, 2, 3, 4, 5, 5, 5, 6, 9, 40]) if n is None else n
        extra = r.choice(["", "", "", ", 12.5", ",3 , 4"])
        return "[" + r.choice([",", ", "]).join(f"[{self.number(x + r.uniform(0, .001))},{self.number(y + r.uniform(0, .001))}{extra}]" for _ in range(n)) + "]"

    def geometry(self):
        r = self.rnd
        kind = r.choice(["Polygon"] * 6 + ["MultiPolygon"] * 3 + ["Point", "LineString", "null", "Collection", "empty"])
        if kind == "null":
            return "null"
        if kind == "Collection":
            return '{"type": "GeometryCollection", "geometries": [{"type": "Point", "coordinates": [1, 2]}]}'
        if kind in ("Point", "LineString"):
            return f'{{"type":"{kind}","coordinates":{"[-58.4,-34.6]" if kind == "Point" else self.ring(3)}}}'
        polygon = lambda: "[" + ",".join(self.ring() for _ in range(r.choice([1, 1, 1, 2, 3]))) + "]"
        where = {"Polygon": polygon, "empty": lambda: r.choice(["[]", "null", "[[]]"]),
                 "MultiPolygon": lambda: "[" + ",".join(polygon() for _ in range(r.choice([0, 1, 1, 2, 3]))) + "]"}[kind]()
        items = [f'"type" : "{"Polygon" if kind == "empty" else kind}"', f'"coordinates": {where}']
        if r.random() < .2:
            items.reverse()
        if r.random() < .1:
            items.insert(r.randrange(3), '"bbox": [1, 2, {"x": "]}"}]')
        return "{" + ",".join(items) + "}"

    def feature(self):
        r = self.rnd
        props = [f'"{name}":{r.choice(["", " "])}{r.choice(HEIGHTS)}' for name in ("alto", "pisos") if r.random() < .85]
        props += [f'"{r.choice(["name", "calle Ñandú", "q", "alt"])}": {r.choice(HEIGHTS)}' for _ in range(r.randrange(3))]
        if r.random() < .03:
            props.append('"al\\u0074o": 33')          # "alto", written another way: the last one counts
        r.shuffle(props)
        items = ['"type":"Feature"', '"properties": ' + ("null" if r.random() < .05 else "{" + r.choice([",", " , "]).join(props) + "}"),
                 '"geometry":' + self.geometry()]
        if r.random() < .3:
            items.insert(r.randrange(4), r.choice(['"id": 12', '"id":"a\\"}b"', '"bbox": [-58.5, -34.6, -58.4, -34.5]', '"x": NaN', '"y": -Infinity']))
        if r.random() < .2:
            r.shuffle(items)
        return "{" + ",".join(items) + "}"

    def check(self, text, pieces=build_city.TEXT, at_once=build_city.SOME, fields=("alto", "pisos"), quick=True):
        file = self.d / "some.geojson"
        file.write_bytes(text if isinstance(text, bytes) else text.encode())
        want = everything(build_city.slow(file, file.name, *fields, 3.1))
        with patch.object(build_city, "TEXT", pieces), patch.object(build_city, "SOME", at_once):
            got = everything(build_city.quick(fast.lib(), file, file.name, *fields, 3.1))
        for name, a, b in zip(("heights", "boxes", "squares", "outlines", "without height", "not polygons"), got, want):
            self.assertEqual(a, b, name)
        return want

    def test_everything_a_file_can_hold(self):
        fts = [self.feature() for _ in range(3000)]
        files = {"lines": "\n".join(fts) + "\n", "lines, a mark, \\r": "\ufeff" + "\r\n".join(fts), "sequence": "".join("\x1e" + f + "\n" for f in fts),
                 "list": '{"type": "FeatureCollection", "name": "ñ", "crs": {"properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},\n"features": [\n'
                         + ",\n".join(fts) + "\n]\n}\n",
                 "list, the rest after it": '\ufeff { "features" : [' + ",".join(fts) + '] , "type":"FeatureCollection", "crs": null}'}
        for name, text in files.items():
            with self.subTest(name):
                want = self.check(text)
                self.assertGreater(len(want[0]), 500)
                self.assertGreater(min(want[4:]), 100)
                self.check(text, 30_000, 7)          # many pieces: features and numbers are cut in the middle
        whole = self.check(files["lines"])
        for name in ("lines", "list"):                   # accents in another encoding: the same buildings
            self.assertEqual(self.check(files[name].encode("latin-1", "replace"))[1:4], whole[1:4])
            with self.assertRaises(build_city.NotQuick):  # the field's name too: in Python
                self.check(files[name].encode("latin-1", "replace"), fields=("calle \ufffdand\ufffd", "q"))
        self.check(files["list"], fields=("alto", None))
        self.check(files["list"], fields=(None, "pisos"))
        self.check(files["lines"], fields=("calle Ñandú", "q"))

    def test_cut_at_every_place(self):
        fts = [self.feature() for _ in range(3)]
        for text in ("\n".join(fts), '{"type":"FeatureCollection","features":[' + ",".join(fts) + "]}"):
            for size in range(1, len(text.encode()) + 2, 3):
                self.check(text, size)

    def test_numbers_as_python_reads_them(self):
        r = self.rnd
        told = [repr(r.uniform(-180, 180)) for _ in range(20000)] + [f"{r.uniform(-90, 90):.{r.randrange(18)}f}" for _ in range(20000)] \
            + [f"{r.uniform(0, 1) * 10 ** -r.randrange(9):.{r.randrange(8, 22)}f}" for _ in range(20000)] \
            + [f"{r.uniform(-9, 9):.{r.randrange(17)}e}".replace("e+00", r.choice(["e+01", "e-05", "E0", "e1"])) for _ in range(20000)] \
            + ["0", "-0", "0.0", "-0.000", "100000000000000000000", "0.5", "9007199254740993", "9007199254740992.5", "4503599627370496.5", "4503599627370497.5"]
        width = max(map(len, told))
        table = np.frombuffer("".join(" " + t.rjust(width) for t in told).encode(), np.uint8).reshape(len(told), -1)
        v, kind = fast.column(fast.lib(), table, 1, width, False, False)
        self.assertGreater((kind == 1).mean(), .8)
        for t, a, k in zip(told, v.tolist(), kind.tolist()):
            if k == 1:
                self.assertEqual(struct.pack("<d", a), struct.pack("<d", float(t)), t)

    def test_broken_or_odd_files_go_to_python(self):
        good = self.ring(5)
        for text in ('{"type":"Feature","properties":{"alto":9},"geometry":{"type":"Polygon","coordinates":[%s]}}' % good,      # one feature
                     '{"type":"FeatureCollection","features":[{"type":"Feature","geometry":nul}]}', '{"type":"FeatureCollection","features":[{"a":1}',
                     '{"a":1}\n{"a":\n', '{"type":"FeatureCollection","features":[{"a":1} {"a":2 "b":3}]}'):
            file = self.d / "odd.geojson"
            file.write_text(text, encoding="utf-8")
            with self.assertRaises((build_city.NotQuick, ValueError), msg=text):
                everything(build_city.quick(fast.lib(), file, "odd", "alto", None, 3))
        for where in ("crs before", "crs after"):
            crs = '"crs":{"properties":{"name":"EPSG:22185"}}'
            file.write_text('{"type":"FeatureCollection",' + (crs + "," if where == "crs before" else "") + '"features":[' + self.feature() + "]"
                            + ("," + crs if where == "crs after" else "") + "}", encoding="utf-8")
            for read in (lambda: build_city.slow(file, "odd", "alto", None, 3), lambda: build_city.quick(fast.lib(), file, "odd", "alto", None, 3)):
                with self.assertRaisesRegex(build_city.ImportError_, "not in GPS coordinates", msg=where):
                    everything(read())

    def test_not_in_degrees(self):
        file = self.d / "metres.geojsonl"
        file.write_text("\n".join('{"properties":{"alto":9},"geometry":{"type":"Polygon","coordinates":[[[%d,%d],[%d,%d],[%d,1]]]}}' % p for p in (
            (-58, -34, -58, -33, -57), (560000, 6170000, 560010, 6170000, 560010))))
        for read in (lambda: build_city.slow(file, "m", "alto", None, 3), lambda: build_city.quick(fast.lib(), file, "m", "alto", None, 3)):
            with self.assertRaisesRegex(build_city.ImportError_, r"found 560000, 1\)"):
                everything(read())

    def test_the_database_is_the_one_insert_makes(self):
        file = self.d / "town.geojsonl"
        file.write_text("\n".join(self.feature() for _ in range(4000)), encoding="utf-8")
        want = everything(build_city.slow(file, file.name, "alto", "pisos", 3.0))
        with redirect_stdout(io.StringIO()), patch.object(build_city, "OUT", self.d / "city_buildings.sqlite"), \
                patch.object(build_city, "SOURCES", self.d / "sources"), patch.object(build_city, "SOME", 300):
            told = build_city.build(file, height="alto", floors="pisos")
        self.assertEqual((told["buildings"], told["no_height"], told["not_polygon"]), (len(want[0]), *want[4:]))
        db, other = sqlite3.connect(self.d / "city_buildings.sqlite"), sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.addCleanup(other.close)
        self.assertEqual(db.execute("SELECT rtreecheck('idx')").fetchone(), ("ok",))
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        self.assertEqual([(h, zlib.decompress(g)) for h, g in db.execute("SELECT h, geom FROM b ORDER BY id")], list(zip(want[0], want[3])))
        other.execute("CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy)")
        other.executemany("INSERT INTO idx VALUES (?,?,?,?,?)", [(i, *b) for i, b in enumerate(want[1], 1)])
        mine, sqlite = (np.array(d.execute("SELECT * FROM idx ORDER BY id").fetchall()) for d in (db, other))
        self.assertEqual(mine[:, 0].tolist(), sqlite[:, 0].tolist())
        for k, box in enumerate(np.array(want[1]).T, 1):
            out = 1 if k % 2 == 0 else -1   # the box holds the building, as tight as 4 bytes allow
            self.assertTrue((out * (mine[:, k] - box) >= 0).all())
            self.assertTrue((out * (np.nextafter(mine[:, k].astype(np.float32), np.float32(-out * np.inf)) - box) < 0).all())
            # older versions of SQLite round them a step or so wider, never the other way
            self.assertTrue((out * (sqlite[:, k] - mine[:, k]) >= 0).all() and np.abs(sqlite[:, k] - mine[:, k]).max() < 2e-5)
        self.assertEqual({tuple(r) for r in db.execute("SELECT cx, cy FROM cover")},
                         {(x, y) for a, b, c, d in want[2] for x in range(a, b + 1) for y in range(c, d + 1)})


class Shapefile(unittest.TestCase):
    def setUp(self):
        if not fast.lib():
            self.skipTest("no fast library")
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d, self.rnd = Path(d.name), random.Random(9)

    def make(self, name="town", kind=shapefile.POLYGON, n=400):
        r, file = self.rnd, self.d / f"{name}.shp"
        w = shapefile.Writer(str(file), shapeType=kind)
        w.field("calle", "C", 20)
        w.field("altura", "N", 12, 3)
        w.field("pisos", "N", 5, 0)
        w.field("texto", "C", 12)
        w.field("cient", "F", 19, 11)
        for i in range(n):
            x, y = r.uniform(-58.6, -58.3), r.uniform(-34.7, -34.5)
            rings = []
            for _ in range(r.choice([1, 1, 1, 2, 3])):
                m = r.choice([3, 4, 5, 12])
                p = [[x + r.uniform(0, 1e-3), y + r.uniform(0, 1e-3)] for _ in range(m)]
                rings.append(p + [p[0]])
            if r.random() < .1:
                w.null()
            elif kind == shapefile.POLYGONZ:
                w.polyz([[[*p, 5.0] for p in q] for q in rings])
            else:
                w.poly(rings)
            w.record(f"calle {i}", r.choice([None, 0, -2, 3, 4.5, round(r.uniform(1, 90), 3)]), r.choice([None, 0, 2, 7]),
                     r.choice(["", "12", "12,5 m", "alto 7", "1e2", "9.25", "-3"]), r.choice([None, r.uniform(1, 200)]))
        w.close()
        return file

    def patch_table(self, file, column, row, text):
        """Another value in the .dbf, as other programs write it."""
        table = file.with_suffix(".dbf")
        data = bytearray(table.read_bytes())
        start, width = struct.unpack("<HH", data[8:12])
        at = {"deleted": (0, 1), "calle": (1, 20), "altura": (21, 12), "pisos": (33, 5), "texto": (38, 12), "cient": (50, 19)}[column]
        data[start + row * width + at[0]:start + row * width + sum(at)] = text.rjust(at[1])
        table.write_bytes(data)

    def check(self, file, *fields):
        want = everything(build_city.slow(file, file.name, *fields, 3.0))
        for some in (build_city.SOME, 7):
            with patch.object(build_city, "SOME", some):
                got = everything(build_city.quick(fast.lib(), file, file.name, *fields, 3.0))
            self.assertEqual(got, want)
        return want

    def test_shapes_and_fields(self):
        for kind in (shapefile.POLYGON, shapefile.POLYGONZ):
            file = self.make(f"town{kind}", kind)
            for row, text in enumerate((b"************", b"  7.5e+00", b"+4.25", b"12 13", b"1_0", b"nan", b"inf", b"12.", b".5", b"8\x00\x00", b"5,5", b"")):
                self.patch_table(file, "altura", row, text)
            for row, text in enumerate((b"*****", b"3.7", b"-2", b"1e1", b"+6", b"0007")):
                self.patch_table(file, "pisos", row, text)
            self.patch_table(file, "cient", 3, b"3.00000000000e+000")
            for fields in (("altura", "pisos"), ("altura", None), (None, "pisos"), ("texto", None), ("cient", "texto"), ("calle", None), ("nothing", "pisos")):
                with self.subTest(kind=kind, fields=fields):
                    self.assertGreater(len(self.check(file, *fields)[0]), 100)

    def test_a_deleted_record_does_not_move_the_heights(self):
        file = self.make()
        before = self.check(file, "altura", "pisos")
        with shapefile.Reader(str(file)) as src:
            row = next(i for i in range(20, 60) if src.shape(i).shapeType and (src.record(i)["altura"] or 0) > 0)
        self.patch_table(file, "deleted", row, b"*")
        after = self.check(file, "altura", "pisos")
        self.assertEqual(len(after[0]), len(before[0]) - 1)
        gone = next(i for i, (a, b) in enumerate(zip(before[3], after[3])) if a != b)
        self.assertEqual(after[0], before[0][:gone] + before[0][gone + 1:])      # every other building keeps its own height
        self.assertEqual(after[3], before[3][:gone] + before[3][gone + 1:])

    def test_text_in_another_encoding(self):
        file = self.make()
        self.patch_table(file, "calle", 5, "Ñandú".encode("latin-1"))             # not UTF-8: only the numbers count
        self.assertGreater(len(self.check(file, "altura", "pisos")[0]), 100)
        self.assertEqual(build_city.inspect(file, self.d)["height"], "altura")

    def test_without_shx_and_damaged(self):
        file = self.make()
        file.with_suffix(".shx").unlink()
        self.check(file, "altura", "pisos")
        whole = file.read_bytes()
        L = fast.lib()
        for name, data in (("cut", whole[:-40]), ("a length", whole[:104] + b"\x7f\xff\xff\xff" + whole[108:]), ("points", None)):
            if data is None:
                at = whole.index(struct.pack("<i", 5), 100) + 40
                data = whole[:at] + struct.pack("<i", 10 ** 9) + whole[at + 4:]
            file.write_bytes(data)
            with self.assertRaises((build_city.NotQuick, shapefile.ShapefileException), msg=name):   # or pyshp says it
                everything(build_city.quick(L, file, file.name, "altura", None, 3.0))


class Merge(unittest.TestCase):
    """merge() for whole arrays against its rule, looked at building by building."""
    def test_the_rule(self):
        import shapely
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        d, r = Path(d.name), random.Random(3)
        told = []
        for name, (x0, x1), n in (("first", (-58.46, -58.44), 900), ("second", (-58.45, -58.425), 1500), ("third", (-58.47, -58.42), 1500)):
            fts = []
            for _ in range(n):
                x, y, a, b = r.uniform(x0, x1), r.uniform(-34.62, -34.6), r.uniform(5e-5, 4e-4), r.uniform(5e-5, 3e-4)
                rings = [[[x, y], [x + a, y], [x + a, y + b], [x, y + b], [x, y]]]
                if r.random() < .1:
                    rings.append([[x + 2 * a, y], [x + 3 * a, y], [x + 3 * a, y + b], [x + 2 * a, y]])
                fts.append({"type": "Feature", "properties": {"h": r.randrange(3, 60)},
                            "geometry": {"type": "MultiPolygon", "coordinates": [[ring] for ring in rings]}})
            (d / f"{name}.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": fts}), encoding="utf-8")
        with redirect_stdout(io.StringIO()), patch.object(build_city, "OUT", d / "city_buildings.sqlite"), \
                patch.object(build_city, "SOURCES", d / "sources"), patch.object(build_city, "SOME", 400):
            for name in ("first", "second", "third"):
                told.append(build_city.build(d / f"{name}.geojson", source=name, height="h", mode="add"))
            files = [d / "sources" / e["file"] for e in build_city.source_list()]
        want, higher = [], set()
        for file in files:
            db, full = sqlite3.connect(file), {c for c in higher if all((c[0] + i, c[1] + j) in higher for i in (-1, 0, 1) for j in (-1, 0, 1))}
            above = [(b, shapely.box(b[0], b[2], b[1], b[3]), build_city._poly(g)) for _, g, b in want]
            for h, g, *b in db.execute("SELECT h, geom, minx, maxx, miny, maxy FROM b JOIN idx USING(id) ORDER BY b.id"):
                cells = set(build_city._cells(*b))
                if cells <= full:
                    continue
                if cells & higher:
                    box, mine = shapely.box(b[0], b[2], b[1], b[3]), build_city._poly(g)
                    if any(box.intersects(other) and mine.intersection(p).area > 0 for _, other, p in above):
                        continue
                want.append((h, g, b))
            higher |= set(db.execute("SELECT cx, cy FROM cover"))
            db.close()
        db = sqlite3.connect(d / "city_buildings.sqlite")
        self.addCleanup(db.close)
        got = [(h, g, b) for h, g, *b in db.execute("SELECT h, geom, minx, maxx, miny, maxy FROM b JOIN idx USING(id) ORDER BY b.id")]
        self.assertEqual(got, want)
        self.assertGreater(len(want), 1500)
        self.assertLess(len(want), 3500)
        self.assertEqual(set(db.execute("SELECT cx, cy FROM cover")), {c for _, _, b in want for c in build_city._cells(*b)})
        self.assertEqual(db.execute("SELECT rtreecheck('idx')").fetchone(), ("ok",))
        self.assertEqual(told[-1]["merged"]["buildings"], len(want))


if __name__ == "__main__":
    unittest.main()
