#!/usr/bin/env python3
"""Make the local building data (city_buildings.sqlite) from a building file.

  python3 build_city.py --download-ba            Buenos Aires "Tejido Urbano", downloaded for you
  python3 build_city.py buildings.zip            any file below; --source "name (licence)" optional

Files it reads: a .zip holding a shapefile or a GeoJSON, a .shp (with its .dbf next to it),
a .geojson / .json, or a .geojsonl / .geojsonseq (one feature per line). Coordinates must be
GPS (WGS84), as GeoJSON always is. The building height is found by itself: a field called
altura, height, building_height ... in metres above ground, else a number of floors
(num_floors, building:levels, pisos ...) times 3 m. Buildings with neither are left out.

The page does the same with Building data > Download Buenos Aires / Import file.

Several datasets (0.5): each one is kept in city_sources/ (one database per dataset, list.json
in priority order) and they are merged into city_buildings.sqlite: in each coverage square the
highest dataset that covers it wins; at the edge of its coverage, lower datasets fill gaps with
buildings that do not overlap its buildings. --add puts a new dataset below the others.

Files are read in C (native/fast.c through fast.py: quick()), or here in Python without that library, or when a
file has something in it that the C code does not read: the same buildings in the same order (slow()).
"""
import argparse
import array
import io
import json
import math
import os
import re
import shutil
import sqlite3
import struct
import sys
import tempfile
import time
import urllib.request
import zipfile
import zlib
from itertools import compress
from pathlib import Path

import numpy as np

import fast
from box_index import by_place, fill_index, read_index
from paths import DATA

OUT = DATA / "city_buildings.sqlite"
SOURCES = DATA / "city_sources"   # one database per dataset; list.json: their order (first = highest)
CELL_DEG = 0.0025   # coverage grid, about 230 x 280 m
TEJIDO_URL = ("https://cdn.buenosaires.gob.ar/datosabiertos/datasets/secretaria-de-desarrollo-urbano/"
              "tejido-urbano/tejido.zip")
TEJIDO = "Tejido Urbano, Gobierno de la Ciudad de Buenos Aires (CC-BY-2.5-AR)"
FLOOR_M = 3.0
SAMPLE = 5000                     # features read to list the fields
SOME = 50_000                     # buildings at a time
TEXT = 1 << 23                    # bytes of a GeoJSON file at a time
MAX_UNZIPPED = 8 * 1024 ** 3      # bytes inside a .zip
GEOJSON = (".geojson", ".json", ".geojsonl", ".geojsonseq", ".geojsons", ".ndjson", ".jsonl")
# field names, lower case, best first
HEIGHT_FIELDS = ["altura", "height", "height_m", "building_height", "altura_m", "alto", "alt", "h", "hgt",
                 "bldg_height", "max_height", "ht", "alt_m"]
FLOOR_FIELDS = ["num_floors", "building:levels", "building_levels", "levels", "floors", "pisos", "cant_pisos",
                "n_pisos", "num_pisos", "storeys", "stories", "nivel", "niveles"]
# geographic datums that match WGS84 within centimetres to a metre (a .prj naming one is fine)
GOOD_DATUMS = ("wgs_1984", "wgs 84", "wgs84", "sirgas", "posgar_2007", "posgar 2007", "posgar_07",
               "etrs", "nad_1983", "nad83", "gda2020", "gda_2020", "gda94", "gda_1994", "itrf", "grs_1980")
NUMBER = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


class ImportError_(ValueError):
    """A file the importer cannot use, with a message for the person."""


def number(v):
    """12, 12.5, "12", "12,5", "21 m" -> float; anything else -> None."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    m = NUMBER.search(str(v))
    return float(m.group().replace(",", ".")) if m else None


def guess(names, wanted):
    low = {n.lower(): n for n in names}
    return next((low[f] for f in wanted if f in low), None)


def height_of(props, hf, ff, per_floor=FLOOR_M):
    h = number(props.get(hf)) if hf else None
    if h is not None and h > 0:
        return h
    n = number(props.get(ff)) if ff else None
    return n * per_floor if n is not None and n > 0 else None


def pack(rings):
    """Polygon rings [[(lon, lat), ...], ...] as int32 (degrees * 1e7), zlib-compressed."""
    starts, n = [], 0
    for r in rings:
        starts.append(n)
        n += len(r)
    a = array.array("i", [len(rings)] + starts)
    for r in rings:
        for x, y in r:
            a.append(round(x * 1e7))
            a.append(round(y * 1e7))
    return zlib.compress(a.tobytes(), 6)


# ---------------------------------------------------------------- readers: (properties, rings)
def geojson_kind(path):
    """How a GeoJSON file is laid out: ("lines", where they start, {}), ("list", where the first feature of the
    collection starts, what the file says before it) or ("whole", 0, {}): anything else."""
    with open(path, "rb") as f:
        head = f.read(1 << 20)
    mark = 3 if head.startswith(b"\xef\xbb\xbf") else 0   # some programs put one in front
    text, said = head.decode("latin-1"), {}   # one character per byte: what is not ASCII is not looked at
    read, blank = json.JSONDecoder().raw_decode, re.compile(r"[ \t\r\n]*")
    at = blank.match(text, mark).end()
    try:
        while text[at] in "{,":
            key, at = read(text, blank.match(text, at + 1).end())
            at = blank.match(text, at).end()
            if text[at] != ":":
                break
            at = blank.match(text, at + 1).end()
            if key == "features" and text[at] == "[":
                return "list", at + 1, said
            said[key], at = read(text, at)
            at = blank.match(text, at).end()
    except (ValueError, IndexError):
        pass
    if text[mark:].lstrip("\x1e \t\r\n").startswith("{") and re.search(r"\n\x1e?\{", text):
        return "lines", mark, {}
    return "whole", 0, {}


def after_list(path, said, rest):
    """The end of a feature collection, behind its features, with what it said before them (said)."""
    said = {**said, **json.loads("{" + rest.strip().removeprefix(","))}
    crs = json.dumps(said.get("crs") or {})
    if crs != "{}" and not re.search(r"4326|CRS84|WGS ?84", crs, re.I):
        raise ImportError_(f"{Path(path).name} is not in GPS coordinates ({crs[:80]}). "
                           "Save it as GeoJSON in WGS84 (EPSG:4326), e.g. in QGIS, and try again.")
    return said


def geojson_objects(path):
    """The features of a GeoJSON file, one after the other: a collection is not read into memory whole.
    Accents in another encoding than UTF-8 do not matter: only the numbers count here."""
    kind, at, said = geojson_kind(path)
    if kind == "lines":
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                line = line.strip().lstrip("\x1e")
                if line:
                    yield json.loads(line)
        return
    if kind == "whole":
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            doc = json.load(f)
        after_list(path, doc, "}")
        yield from doc.get("features", []) if doc.get("type") == "FeatureCollection" else [doc]
        return
    if said.get("crs"):
        after_list(path, said, "}")
    read, between = json.JSONDecoder().raw_decode, re.compile(r"[ \t\r\n,]*")
    with open(path, "rb") as f:
        f.seek(at)
        lines = io.TextIOWrapper(f, encoding="utf-8", errors="replace")
        text, at, size = lines.read(1 << 20), 0, 1 << 20
        while True:
            at = between.match(text, at).end()
            if text[at:at + 1] == "]":
                after_list(path, said, text[at + 1:] + lines.read())
                return
            try:
                ft, at = read(text, at)
            except ValueError:   # the text ends in the middle of it, or it is broken
                more = lines.read(size)
                if not more:
                    raise
                text, at, size = text[at:] + more, 0, 2 * size
                continue
            yield ft


def outer_rings(ft):
    """(properties, rings) of one GeoJSON feature; rings is None for anything that is not a polygon."""
    g = ft.get("geometry") or {}
    props = ft.get("properties") or {}
    if g.get("type") == "Polygon":
        polys = [g.get("coordinates") or []]
    elif g.get("type") == "MultiPolygon":
        polys = g.get("coordinates") or []
    else:
        return props, None
    return props, [[(p[0], p[1]) for p in ring] for poly in polys for ring in poly[:1] if len(ring) >= 3]


def geojson_features(path):
    return map(outer_rings, geojson_objects(path))


def shapefile_reader(path):
    """pyshp's reader of a shapefile in GPS coordinates."""
    import shapefile   # pyshp
    prj = next((p for p in Path(path).parent.glob(Path(path).stem + ".*") if p.suffix.lower() == ".prj"), None)
    if prj is not None:
        text = prj.read_text(errors="replace")
        low = text.lower()
        if text.lstrip().upper().startswith(("PROJCS", "PROJCRS")) or not any(d in low for d in GOOD_DATUMS):
            name = re.search(r'(?:GEOGCS|GEOGCRS|PROJCS|PROJCRS)\s*\[\s*"([^"]*)"', text)
            raise ImportError_(f"{Path(path).name} is not in GPS coordinates ({name.group(1) if name else 'its .prj'}). "
                               "Save it in EPSG:4326, e.g. in QGIS (Export > Save Features As), and try again.")
    # names with accents in another encoding: only the numbers count here
    return shapefile.Reader(str(Path(path).with_suffix("")), encodingErrors="replace")


def shapefile_features(path):
    with shapefile_reader(path) as src:
        names = [f[0] for f in src.fields[1:]]
        records = src.iterRecords()
        rec = next(records, None)
        for k, shp in enumerate(src.iterShapes()):
            if rec is None or rec.oid != k:   # a deleted record: pyshp leaves it out, but not its shape
                continue
            props = dict(zip(names, rec))
            rec = next(records, None)
            if shp.shapeType not in (5, 15, 25) or not shp.points:
                yield props, None
                continue
            parts = list(shp.parts) + [len(shp.points)]
            yield props, [[(p[0], p[1]) for p in shp.points[a:b]] for a, b in zip(parts, parts[1:]) if b - a >= 3]


def prepare(path, workdir):
    """The data file to read: path itself, or the biggest data file inside a .zip (unpacked
    into workdir). Raises ImportError_ for files it cannot use."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".zip":
        with zipfile.ZipFile(p) as z:
            infos = [i for i in z.infolist() if not i.is_dir() and "__MACOSX" not in i.filename]
            if sum(i.file_size for i in infos) > MAX_UNZIPPED:
                raise ImportError_(f"{p.name} unpacks to more than {MAX_UNZIPPED / 1e9:.0f} GB")
            shp = [i for i in infos if i.filename.lower().endswith(".shp")]
            gj = [i for i in infos if i.filename.lower().endswith(GEOJSON)]
            pick = max(shp or gj, key=lambda i: i.file_size, default=None)
            inner = [i for i in infos if i.filename.lower().endswith(".zip")]
            if pick is None and inner:   # a .zip inside the .zip
                big = max(inner, key=lambda i: i.file_size)
                z.extract(big, workdir)
                return prepare(Path(workdir) / big.filename, Path(workdir) / (big.filename + ".d"))
            if pick is None:
                raise ImportError_(f"{p.name} holds no shapefile (.shp) or GeoJSON")
            stem = pick.filename.rsplit(".", 1)[0].lower()
            for i in infos:   # the layer and its .dbf, .shx, .prj ...
                if i is pick or (pick in shp and i.filename.lower().rsplit(".", 1)[0] == stem):
                    z.extract(i, workdir)   # extract() keeps names inside workdir
            return prepare(Path(workdir) / pick.filename, workdir)
    if ext == ".shp":
        if not any(q.suffix.lower() == ".dbf" for q in p.parent.glob(p.stem + ".*")):
            raise ImportError_(f"{p.name}: its .dbf file must be in the same folder (or send all of them in a .zip)")
        return p
    if ext in GEOJSON:
        return p
    raise ImportError_(f"{p.name}: use a .zip, .shp, .geojson or .geojsonl file")


def features(path):
    return shapefile_features(path) if Path(path).suffix.lower() == ".shp" else geojson_features(path)


def inspect(path, workdir):
    """What a file holds, for the page to confirm before importing: the number fields, with how
    many buildings have them and an example, and the best guess for height and floors."""
    data = prepare(path, workdir)
    seen = polys = 0
    counts, samples, xs = {}, {}, []
    for props, rings in features(data):
        if seen >= SAMPLE:
            break
        seen += 1
        if rings:
            polys += 1
            xs.append(rings[0][0])
        for k, v in props.items():
            counts.setdefault(k, 0)
            if number(v) is not None:
                counts[k] += 1
                samples.setdefault(k, v)
    if not seen:
        raise ImportError_(f"{Path(path).name} has no buildings in it")
    if not polys:
        raise ImportError_(f"{Path(path).name} has no building outlines (polygons): points or lines can't be used")
    if any(abs(x) > 180 or abs(y) > 90 for x, y in xs):
        raise ImportError_(f"{Path(path).name} is in metres (a projected system), not GPS coordinates. "
                           "Save it in WGS84 (EPSG:4326), e.g. in QGIS, and try again.")
    fields = [{"name": k, "filled": round(100 * c / seen), "sample": str(samples[k])[:20]}
              for k, c in counts.items() if c]
    if not fields:
        raise ImportError_(f"{Path(path).name} has no field with numbers (heights or floors)")
    names = [f["name"] for f in fields]
    h, fl = guess(names, HEIGHT_FIELDS), guess(names, FLOOR_FIELDS)
    if not h and not fl:   # unknown names: the fullest number field, as height
        h = max(fields, key=lambda f: f["filled"])["name"]
    tejido = Path(path).name.lower().startswith("tejido") or (h or "").lower() == "altura"
    return {"file": Path(path).name, "sampled": seen, "fields": fields, "height": h,
            "floors": fl if fl != h else None, "per_floor": FLOOR_M,
            "source": TEJIDO if tejido else f"{Path(path).stem.replace('_', ' ')} (imported {time.strftime('%Y-%m-%d')})"}


# ---------------------------------------------------------------- build
class NotQuick(Exception):
    """Something in this file is not for the C code."""


def not_degrees(name, x, y):
    return ImportError_(f"{name} is not in GPS coordinates (found {x:.0f}, {y:.0f}). "
                        "Save it in WGS84 (EPSG:4326) and try again.")


def ready(name, props, rings, height, floors, per_floor):
    """One feature for the database, in Python: (height, box, coverage squares, what table b keeps); or the word
    for what is missing."""
    if not rings:
        return "polygon"
    h = height_of(props, height, floors, per_floor)
    if h is None:
        return "height"
    xs = [x for r in rings for x, _ in r]
    ys = [y for r in rings for _, y in r]
    box = min(xs), max(xs), min(ys), max(ys)
    if not (-180 <= box[0] <= box[1] <= 180 and -90 <= box[2] <= box[3] <= 90):
        raise not_degrees(name, box[0], box[2])
    return float(h), box, [math.floor(v / CELL_DEG) for v in box], pack(rings)


def slow(data, name, height, floors, per_floor):
    """The buildings of a file, SOME at a time, in Python: (heights, boxes, coverage squares, what table b keeps,
    how many had no height, how many are not polygons)."""
    rows, missing = [], []
    for props, rings in features(data):
        row = ready(name, props, rings, height, floors, per_floor)
        (missing if isinstance(row, str) else rows).append(row)
        if len(rows) >= SOME:
            yield (*zip(*rows), missing.count("height"), missing.count("polygon"))
            rows, missing = [], []
    yield (*(zip(*rows) if rows else [()] * 4), missing.count("height"), missing.count("polygon"))


def quick(L, data, name, height, floors, per_floor):
    """The same in C. NotQuick: start again with slow()."""
    return (quick_shapefile if data.suffix.lower() == ".shp" else quick_geojson)(L, data, name, height, floors, per_floor)


def in_c(L, name, h, rings, ring, xy):
    got = fast.buildings(L, rings, ring, xy, CELL_DEG)
    if isinstance(got, int):
        first = int(rings[:got].sum())
        at = int(ring[:first].sum())
        raise not_degrees(name, *xy[at:at + int(ring[first:first + rings[got]].sum())].min(0))
    return (h, *got)


def quick_geojson(L, data, name, height, floors, per_floor):
    kind, at, said = geojson_kind(data)
    if kind == "whole":
        raise NotQuick("not a list of features")
    if "\ufffd" in f"{height}{floors}":   # the page's name of a field with accents that are not UTF-8
        raise NotQuick("field names in another encoding")
    if said.get("crs"):
        after_list(data, said, "}")
    listed = kind == "list"
    with open(data, "rb") as f:
        f.seek(at)
        text, last, ended = b"", False, False
        while not ended:
            more = f.read(TEXT)
            text, last = text + more, len(more) < TEXT
            while not ended:
                got = fast.geojson(L, text, listed, last, height, floors, per_floor, SOME)
                if got is None:
                    raise NotQuick("not as GeoJSON should be")
                kind = got["kind"]
                good, asked = kind == 1, np.flatnonzero(kind == 3).tolist()
                part = in_c(L, name, got["h"][good], got["rings"][good], got["ring"], got["xy"])
                no_height, not_polygon = int((kind == 2).sum()), int((kind == 0).sum())
                if asked:   # for Python: numbers of 20 digits, lists as properties...
                    rows = [ready(name, *outer_rings(json.loads(text[a:b].decode("utf-8", "replace"))), height, floors, per_floor) for a, b in got["at"][asked].tolist()]
                    no_height, not_polygon = no_height + rows.count("height"), not_polygon + rows.count("polygon")
                    rows = dict(zip(np.flatnonzero(good).tolist(), zip(*part))) | {i: r for i, r in zip(asked, rows) if not isinstance(r, str)}
                    part = zip(*(rows[i] for i in sorted(rows))) if rows else [()] * 4
                yield (*part, no_height, not_polygon)
                text, ended = text[got["used"]:], got["ended"]
                if len(kind) < SOME:
                    break
            if last:
                break
        if listed:
            after_list(data, said, (text + f.read()).decode("utf-8", "replace"))


def shapes_of(L, file, kind):
    """The rings per record of a .shp file; None: not one the C code can read."""
    at, rings = 100, []
    while at < len(file):
        got = fast.shp(L, file, kind, at, SOME)
        if got is None:
            return None
        at = got[0]
        rings.append(got[1])
    return np.concatenate(rings) if rings else None


def quick_shapefile(L, data, name, height, floors, per_floor):
    table = next((p for p in data.parent.glob(data.stem + ".*") if p.suffix.lower() == ".dbf"), None)
    with shapefile_reader(data) as src:
        try:
            file = np.memmap(data, np.uint8, "r")
            head = np.fromfile(table, np.uint8, 12).tobytes()
            n, start, width = struct.unpack("<LHH", head[4:12])
            table = np.memmap(table, np.uint8, "r", offset=start, shape=(n, width))
        except (OSError, ValueError, TypeError, struct.error) as e:   # empty, cut off, no room to map it (32-bit Windows)
            raise NotQuick(str(e))
        kind = int(file[32:36].view("<i4")[0]) if len(file) > 100 else -1
        fields, sizes = [f[0] for f in src.fields[1:]], [int(f[2]) for f in src.fields[1:]]
        index = next((p for p in data.parent.glob(data.stem + ".*") if p.suffix.lower() == ".shx"), None)
        polygons = shapes_of(L, file, kind)
        if polygons is None or len(polygons) != n or sum(sizes) + 1 != width or (index and (index.stat().st_size - 100) // 8 != n):
            raise NotQuick("shapes and table do not go together")

        def numbers(field):
            """The field as number() reads it, 0 = none."""
            if not field or field not in fields:
                return np.zeros(n)
            k = len(fields) - 1 - fields[::-1].index(field)
            v, how = fast.column(L, table, 1 + sum(sizes[:k]), sizes[k], src.fields[k + 1][1] in "NF" and not src.fields[k + 1][3],
                                 src.fields[k + 1][1] not in "NF")
            if src.fields[k + 1][1] not in "NFC":
                how[:] = 2
            known, at = {}, 1 + sum(sizes[:k])
            for i in np.flatnonzero((how == 2) & here).tolist():   # not a plain number: as pyshp reads it, each text once
                raw = table[i, at:at + sizes[k]].tobytes()
                if raw not in known:
                    known[raw] = number(src.record(i)[k]) or 0
                v[i] = known[raw]
            return v

        here = table[:, 0] != ord("*")                             # not deleted
        h, more = numbers(height), numbers(floors)
        h = np.where(h > 0, h, np.where(more > 0, more * per_floor, 0))
        use = here & (polygons > 0) & (h > 0)
        at, k = 100, 0
        while k < n:
            some = min(SOME, n - k)
            got = fast.shp(L, file, kind, at, some, use[k:k + some])
            if got is None:
                raise NotQuick("one very large outline")
            at, rings, ring, xy = got
            part = slice(k, k + len(rings))
            k += len(rings)
            mine = use[part]
            yield (*in_c(L, name, h[part][mine], rings[mine], ring, xy),
                   int((here[part] & (polygons[part] > 0) & ~(h[part] > 0)).sum()), int((here[part] & (polygons[part] == 0)).sum()))


class Buildings:
    """A new building database, filled in the order of the ids: table by table, so no page of the file moves later."""
    def __init__(self, db):
        self.db, self.n, self.boxes, self.cells = db, 0, [], set()
        db.executescript("""
            PRAGMA journal_mode = OFF;   -- a new file: thrown away if anything stops it
            PRAGMA synchronous = OFF;    -- on the disk before it is used: finish()
            CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
            CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
            CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
            CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);""")

    def add(self, h, box, cell, geom):
        """More of them: heights, boxes and coverage squares (min and max lon, min and max lat), table b's outlines."""
        n = len(geom)
        if not n:
            return
        h = np.asarray(h, float).tolist()
        self.db.executemany("INSERT INTO b VALUES (?,?,?)", zip(range(self.n + 1, self.n + n + 1), h, geom))
        self.boxes.append(np.asarray(box, float))
        self.n += n
        for x0, x1, y0, y1 in np.unique(np.asarray(cell, np.int64), axis=0).tolist():
            self.cells.update((cx, cy) for cx in range(x0, x1 + 1) for cy in range(y0, y1 + 1))

    def finish(self, meta):
        box = np.concatenate(self.boxes)
        fill_index(self.db, box, by_place(box[:, 0] + box[:, 1], box[:, 2] + box[:, 3]))
        self.db.executemany("INSERT INTO cover VALUES (?,?)", sorted(self.cells))
        self.db.executemany("INSERT INTO meta VALUES (?,?)", meta)
        self.db.commit()
        file = self.db.execute("PRAGMA database_list").fetchone()[2]
        self.db.close()
        with open(file, "rb+") as f:
            os.fsync(f.fileno())


def build(path, source=None, progress=print, finish=True, height=None, floors=None, per_floor=FLOOR_M,
          mode="replace"):
    """Read `path`, write OUT. Returns a summary dict. progress(text) gets status lines.
    height / floors: the fields to use (None: found by itself, as inspect() guesses).
    finish=False leaves the result in OUT + ".part": the running app swaps it in itself
    (it must first close the old file, which Windows cannot replace while it is open).
    mode: "replace" = this dataset only; "add" = below the datasets you have (merged)."""
    t0 = time.time()
    path = Path(path)
    tmp = tempfile.mkdtemp(prefix="uavmap-import-")
    part, db, done = OUT.with_name(OUT.name + ".part"), None, False
    try:
        if height is None and floors is None:
            guessed = inspect(path, tmp)
            height, floors = guessed["height"], guessed["floors"]
            source = source or guessed["source"]
        if not height and not floors:
            raise ImportError_("Choose a height or a floors field")
        data = prepare(path, tmp)
        how = (f"height from '{height}'" + (f", else '{floors}' x {per_floor:g} m" if floors else "")) if height \
            else f"height = '{floors}' x {per_floor:g} m"
        progress(f"Reading {path.name}: {how}")
        source = source or f"{path.stem} (imported {time.strftime('%Y-%m-%d')})"
        part.unlink(missing_ok=True)
        L = fast.lib()
        for read in ([lambda: quick(L, data, path.name, height, floors, per_floor)] if L else []) \
                + [lambda: slow(data, path.name, height, floors, per_floor)]:
            if db is not None:
                db.close()
            part.unlink(missing_ok=True)
            db = sqlite3.connect(part)
            new, no_height, not_polygon, told = Buildings(db), 0, 0, 0
            try:
                for h, box, cell, geom, flat, other in read():
                    new.add(h, box, cell, geom)
                    no_height, not_polygon = no_height + flat, not_polygon + other
                    if new.n // 100000 > told:
                        told = new.n // 100000
                        progress(f"{new.n:,} buildings read ({time.time() - t0:.0f} s)")
                break
            except NotQuick as e:
                progress(f"Reading it in Python ({e}): this takes longer")
        n = new.n
        if not n:
            raise ImportError_(f"{path.name}: no building has a height (left out {no_height:,})")
        progress(f"Saving {n:,} buildings")
        new.finish([
            ("source", source), ("file", path.name), ("cell_deg", str(CELL_DEG)),
            ("built", time.strftime("%Y-%m-%d")), ("count", str(n)), ("no_height", str(no_height)),
            ("fields", json.dumps({"height": height, "floors": floors, "per_floor": per_floor})),
            # new for every build: the same file built twice in a day (other height fields)
            # would otherwise reuse the old map tiles and route checks (city.City.stamp)
            ("build_id", str(time.time_ns()))])
        merged = register(part, mode, progress)
        if finish:
            part.replace(OUT)
        share = no_height / (n + no_height)
        summary = {"source": source, "buildings": n, "no_height": no_height, "not_polygon": not_polygon,
                   "seconds": round(time.time() - t0), "mb": round((OUT if finish else part).stat().st_size / 1e6)}
        if merged:
            summary["merged"] = merged
        progress(f"Done: {n:,} buildings, {summary['mb']} MB, in {summary['seconds']} s"
                 + (f". {no_height:,} buildings ({share:.0%}) had no height and were left out" if no_height else ""))
        if share > 0.2:
            progress("Warning: many buildings have no height. Where this data covers the map, Open Buildings "
                     "is not used, so those buildings are not checked. Consider Map shows: Both, "
                     "or Buildings: highest of both.")
        done = True
        return summary
    finally:
        if db is not None:
            db.close()   # Windows cannot remove an open file
        if not done:   # hundreds of MB that nobody would use
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- several datasets
def _list_file():
    return SOURCES / "list.json"


def source_list():
    """The datasets, highest priority first: [{id, source, buildings, built, file}]."""
    try:
        items = json.loads(_list_file().read_text())
    except (OSError, ValueError):
        return []
    return [e for e in items if (SOURCES / e["file"]).exists()]


def save_list(items):
    SOURCES.mkdir(parents=True, exist_ok=True)
    tmp = _list_file().with_name("list.json.tmp")
    tmp.write_text(json.dumps(items, indent=1))
    tmp.replace(_list_file())
    keep = {e["file"] for e in items}
    for f in SOURCES.glob("*.sqlite"):   # datasets no longer in the list
        if f.name not in keep:
            f.unlink(missing_ok=True)


def _entry(db_path, ident):
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    m = dict(db.execute("SELECT k, v FROM meta"))
    n = m.get("count") or m.get("buildings") or db.execute("SELECT count(*) FROM b").fetchone()[0]
    db.close()
    return {"id": ident, "source": m.get("source") or "building data", "buildings": int(n),
            "built": m.get("built"), "file": f"{ident}.sqlite"}


def _keep(db_path):
    """Copy one built dataset into city_sources/ and return its list entry."""
    ident = f"d{time.time_ns():x}"
    SOURCES.mkdir(parents=True, exist_ok=True)
    tmp = SOURCES / f"{ident}.sqlite.part"
    shutil.copyfile(db_path, tmp)
    tmp.replace(SOURCES / f"{ident}.sqlite")
    return _entry(SOURCES / f"{ident}.sqlite", ident)


def adopt_current():
    """Data built before 0.5 (no list yet): it becomes the first dataset of the list."""
    items = source_list()
    if not items and OUT.exists():
        try:
            items = [_keep(OUT)]
            db = sqlite3.connect(f"file:{OUT}?mode=ro", uri=True)
            m = dict(db.execute("SELECT k, v FROM meta"))
            db.close()
            if m.get("sources"):   # a merged file: its parts are not kept, it stays one dataset
                items[0]["source"] = m.get("source") or items[0]["source"]
            save_list(items)
        except (OSError, sqlite3.Error) as e:
            print("Building data: the current data could not be kept as a dataset:", e)
    return items


def register(part, mode, progress=print):
    """After a dataset was built into part: keep it in the list; for "add", merge all into part."""
    if mode == "add":
        items = adopt_current() + [_keep(part)]
        save_list(items)
        if len(items) > 1:
            return merge(items, progress, part)
        return None
    old = source_list()
    items = [_keep(part)]
    save_list(items)
    for e in old:   # replaced: their copies go (the data itself stays one step back, .bak)
        (SOURCES / e["file"]).unlink(missing_ok=True)
    _write_sources_meta(part, items)
    return None


def _write_sources_meta(db_path, items):
    db = sqlite3.connect(db_path)
    db.execute("INSERT OR REPLACE INTO meta VALUES ('sources', ?)",
               (json.dumps([{"id": e["id"], "source": e["source"]} for e in items]),))
    db.commit()
    db.close()


def _rings_of(blob):
    a = array.array("i")
    a.frombytes(zlib.decompress(blob))
    nparts = a[0]
    starts = list(a[1:1 + nparts])
    xy = a[1 + nparts:]
    npts = len(xy) // 2
    out = []
    for s0, e0 in zip(starts, starts[1:] + [npts]):
        r = [(xy[2 * i] / 1e7, xy[2 * i + 1] / 1e7) for i in range(s0, e0)]
        if len(r) >= 3:
            out.append(r)
    return out


def _poly(blob):
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    parts = [Polygon(r).buffer(0) for r in _rings_of(blob)]
    return parts[0] if len(parts) == 1 else unary_union(parts)


def _cells(x0, x1, y0, y1):
    return [(cx, cy) for cx in range(math.floor(x0 / CELL_DEG), math.floor(x1 / CELL_DEG) + 1)
            for cy in range(math.floor(y0 / CELL_DEG), math.floor(y1 / CELL_DEG) + 1)]


def squares(box):
    """The coverage squares boxes touch, as _cells(): (first and last column, first and last row) per box."""
    return np.floor(np.asarray(box, float) / CELL_DEG).astype(np.int64)


class Squares:
    """A set of coverage squares, asked for many boxes at once."""
    def __init__(self, cells=(), keys=None):
        self.keys = np.unique(self.key(*np.array(list(cells), np.int64).reshape(-1, 2).T) if keys is None else keys)

    @staticmethod
    def key(cx, cy):
        return (cx << 20) + cy

    @staticmethod
    def each(cell):
        """Every square of every box: (whose, key)."""
        w, h = cell[:, 1] - cell[:, 0] + 1, cell[:, 3] - cell[:, 2] + 1
        many = (w * h).astype(np.intp)
        whose = np.repeat(np.arange(len(cell)), many)
        k = np.arange(len(whose)) - np.repeat(np.cumsum(many) - many, many)
        return whose, Squares.key(cell[whose, 0] + k // h[whose], cell[whose, 2] + k % h[whose])

    def touched(self, cell):
        """Per box: does it touch any of them, and only them?"""
        whose, key = self.each(cell)
        hit = np.isin(key, self.keys)
        count = np.bincount(whose[hit], minlength=len(cell))
        return count > 0, count == np.bincount(whose, minlength=len(cell))


def _overlaps(db, box, blobs, cell, top_box):
    """Which of these buildings (their boxes, outlines and squares) overlap a building that is in db already (the ids
    1, 2, ... with the boxes top_box)."""
    import shapely
    out = np.zeros(len(box), bool)
    here = np.flatnonzero(Squares(keys=Squares.each(cell)[1]).touched(squares(top_box))[0])   # they share a square
    if not len(here):
        return out
    b = top_box[here]
    tree = shapely.STRtree(shapely.box(b[:, 0], b[:, 2], b[:, 1], b[:, 3]))
    mine, other = tree.query(shapely.box(box[:, 0], box[:, 2], box[:, 1], box[:, 3]))   # boxes that touch
    if not len(mine):
        return out
    known, both = np.unique(here[other], return_inverse=True)
    theirs = np.empty(len(known), object)
    for k, i in enumerate((known + 1).tolist()):
        theirs[k] = _poly(db.execute("SELECT geom FROM b WHERE id = ?", (i,)).fetchone()[0])
    ours = np.empty(len(box), object)
    for k in np.unique(mine).tolist():
        ours[k] = _poly(blobs[k])
    out[mine[shapely.area(shapely.intersection(ours[mine], theirs[both])) > 0]] = True
    return out


def merge(items, progress=print, out=None):
    """Merge the datasets (highest priority first) into out (default OUT + ".part").
    In a coverage square where a higher dataset covers the square and all 8 around it, only
    the higher one is used. At the edge of its coverage, a lower dataset's building is kept
    when it does not overlap any building of the higher ones (it fills a gap)."""
    t0 = time.time()
    out = Path(out or OUT.with_name(OUT.name + ".part"))
    tmp = out.with_name(out.name + ".merge")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    new, higher, lines = Buildings(db), set(), []
    for k, e in enumerate(items):
        src = sqlite3.connect(f"file:{SOURCES / e['file']}?mode=ro", uri=True)
        ids, box = read_index(src)
        box = box.astype(float)
        cell = squares(box)
        keep = np.ones(len(ids), bool)
        if k:
            full = Squares(c for c in higher if all((c[0] + i, c[1] + j) in higher for i in (-1, 0, 1) for j in (-1, 0, 1)))
            keep = ~full.touched(cell)[1]
            edge = np.flatnonzero(keep & Squares(higher).touched(cell)[0])
            if len(edge) and new.n:
                blobs = [src.execute("SELECT geom FROM b WHERE id = ?", (i,)).fetchone()[0] for i in ids[edge].tolist()]
                keep[edge] = ~_overlaps(db, box[edge], blobs, cell[edge], np.concatenate(new.boxes))
        rows, kept = src.execute("SELECT id, h, geom FROM b ORDER BY id"), new.n
        while some := rows.fetchmany(SOME):
            i, h, geom = zip(*some)
            at = np.searchsorted(ids, i)
            ok = keep[at].tolist()
            at = at[ok]
            new.add(list(compress(h, ok)), box[at], cell[at], list(compress(geom, ok)))
        kept = new.n - kept
        dropped = len(ids) - kept
        higher |= set(src.execute("SELECT cx, cy FROM cover"))
        src.close()
        line = f"{e['source']}: {kept:,} buildings" + (f" ({dropped:,} left out: a higher dataset covers them)" if dropped else "")
        lines.append(line)
        progress(line)
    n = new.n
    new.finish([
        ("source", " + ".join(e["source"] for e in items)), ("file", " + ".join(e["source"] for e in items)),
        ("cell_deg", str(CELL_DEG)), ("built", time.strftime("%Y-%m-%d")), ("count", str(n)),
        ("sources", json.dumps([{"id": e["id"], "source": e["source"]} for e in items])),
        ("build_id", str(time.time_ns()))])
    tmp.replace(out)
    progress(f"Merged {len(items)} datasets: {n:,} buildings in {time.time() - t0:.0f} s")
    return {"datasets": len(items), "buildings": n, "lines": lines}


def rebuild(order, progress=print, finish=False):
    """New order of the datasets (ids, highest first; missing ids are removed). Returns a
    summary, or None when no dataset is left (the app then removes the data)."""
    items = {e["id"]: e for e in adopt_current()}
    new = [items[i] for i in order if i in items]
    for i, e in items.items():   # removed datasets: their files go
        if i not in order:
            (SOURCES / e["file"]).unlink(missing_ok=True)
    save_list(new)
    if not new:
        return None
    part = OUT.with_name(OUT.name + ".part")
    if len(new) == 1:
        shutil.copyfile(SOURCES / new[0]["file"], part)
        _write_sources_meta(part, new)
        db = sqlite3.connect(part)
        db.execute("INSERT OR REPLACE INTO meta VALUES ('build_id', ?)", (str(time.time_ns()),))
        db.commit()
        db.close()
        summary = {"datasets": 1, "buildings": new[0]["buildings"], "source": new[0]["source"]}
    else:
        summary = merge(new, progress, part)
    if finish:
        part.replace(OUT)
    return summary


def list_from_data(db_path):
    """After Restore: the list as it was when that data was made (if it says)."""
    try:
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        m = dict(db.execute("SELECT k, v FROM meta"))
        db.close()
        ids = [x["id"] for x in json.loads(m.get("sources") or "[]")]
    except (sqlite3.Error, ValueError, KeyError):
        return
    have = {e["id"]: e for e in source_list()}
    if ids and all(i in have for i in ids):
        save_list([have[i] for i in ids])
    else:   # its datasets are gone: it becomes one dataset of its own
        save_list([])
        adopt_current()


def download(url=TEJIDO_URL, progress=print):
    """Download to the data folder (kept, so a rebuild needs no second download)."""
    dest = DATA / "downloads" / url.rsplit("/", 1)[-1]
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    progress(f"Downloading {url.rsplit('/', 1)[-1]} from {url.split('/')[2]}")
    req = urllib.request.Request(url, headers={"User-Agent": "uavmap"})
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got, last = 0, 0.0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if time.time() - last > 1:
                last = time.time()
                progress(f"Downloading: {got / 1e6:.0f} MB" + (f" of {total / 1e6:.0f} MB" if total else ""))
    part.replace(dest)
    return dest


def download_ba(progress=print, finish=True, mode="replace"):
    url = os.environ.get("UAVMAP_TEJIDO_URL") or TEJIDO_URL   # tests use a local copy
    return build(download(url, progress), TEJIDO, progress, finish, mode=mode)


def job(kind, arg, queue):
    """Runs in its own process for the app (Building data in the page): download or import,
    leaving the result in OUT + ".part". Sends ("line", text), then ("done", summary) or ("error", text)."""
    import city
    city.end_with_app()
    say = lambda text: queue.put(("line", text))
    try:
        if kind == "download":
            summary = download_ba(say, finish=False, mode=(arg or {}).get("mode", "replace"))
        elif kind == "order":   # arg: {"order": [ids]} new order; ids left out are removed
            summary = rebuild(arg["order"], say)
            if summary is None:
                queue.put(("empty", None))
                return
        else:   # arg: {"path", "height", "floors", "per_floor", "source", "mode"} confirmed in the page
            summary = build(arg["path"], arg.get("source"), say, False, arg.get("height"), arg.get("floors"),
                            float(arg.get("per_floor") or FLOOR_M), mode=arg.get("mode") or "replace")
        queue.put(("done", summary))
    except ImportError_ as e:
        queue.put(("error", str(e)))
    except Exception as e:   # network, disk, a broken file
        queue.put(("error", f"{type(e).__name__}: {e}"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", help="building file (.zip, .shp, .geojson, .geojsonl)")
    ap.add_argument("--download-ba", action="store_true", help="download and build Buenos Aires Tejido Urbano")
    ap.add_argument("--source", help="data name and licence, shown in the app")
    ap.add_argument("--height", help="field with the height in metres (default: found by itself)")
    ap.add_argument("--floors", help="field with the number of floors, used where there is no height")
    ap.add_argument("--per-floor", type=float, default=FLOOR_M, help="metres per floor (default 3)")
    ap.add_argument("--add", action="store_true",
                    help="keep the datasets you have and add this one below them (merged by priority)")
    ap.add_argument("--list", action="store_true", help="list the datasets, highest priority first")
    a = ap.parse_args()
    try:
        if a.list:
            for i, e in enumerate(adopt_current(), 1):
                print(f"{i}. {e['source']} ({e['buildings']:,} buildings, {e['built']}) id {e['id']}")
        elif a.download_ba:
            download_ba(mode="add" if a.add else "replace")
        elif a.file:
            build(a.file, a.source, height=a.height, floors=a.floors, per_floor=a.per_floor,
                  mode="add" if a.add else "replace")
        else:
            ap.print_help()
            sys.exit(2)
    except ImportError_ as e:
        sys.exit(f"Not imported: {e}")
