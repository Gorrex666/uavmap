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
"""
import argparse
import array
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.request
import zipfile
import zlib
from pathlib import Path

from paths import DATA

OUT = DATA / "city_buildings.sqlite"
SOURCES = DATA / "city_sources"   # one database per dataset; list.json: their order (first = highest)
CELL_DEG = 0.0025   # coverage grid, about 230 x 280 m
TEJIDO_URL = ("https://cdn.buenosaires.gob.ar/datosabiertos/datasets/secretaria-de-desarrollo-urbano/"
              "tejido-urbano/tejido.zip")
TEJIDO = "Tejido Urbano, Gobierno de la Ciudad de Buenos Aires (CC-BY-2.5-AR)"
FLOOR_M = 3.0
SAMPLE = 5000                     # features read to list the fields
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
def geojson_features(path):
    """(properties, rings) per feature; rings is None for anything that is not a polygon."""
    with open(path, "rb") as f:
        head = f.read(2048).lstrip()
    if head.startswith(b"{") and b'"FeatureCollection"' not in head and b"\n{" in head:
        def feats():   # GeoJSON lines
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip().lstrip("\x1e")
                    if line:
                        yield json.loads(line)
    else:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        crs = json.dumps(doc.get("crs") or {})
        if crs != "{}" and not re.search(r"4326|CRS84|WGS ?84", crs, re.I):
            raise ImportError_(f"{Path(path).name} is not in GPS coordinates ({crs[:80]}). "
                               "Save it as GeoJSON in WGS84 (EPSG:4326), e.g. in QGIS, and try again.")
        def feats():
            yield from doc.get("features", []) if doc.get("type") == "FeatureCollection" else [doc]
    for ft in feats():
        g = ft.get("geometry") or {}
        props = ft.get("properties") or {}
        if g.get("type") == "Polygon":
            polys = [g.get("coordinates") or []]
        elif g.get("type") == "MultiPolygon":
            polys = g.get("coordinates") or []
        else:
            yield props, None
            continue
        yield props, [[(p[0], p[1]) for p in ring] for poly in polys for ring in poly[:1] if len(ring) >= 3]


def shapefile_features(path):
    import shapefile   # pyshp
    prj = next((p for p in Path(path).parent.glob(Path(path).stem + ".*") if p.suffix.lower() == ".prj"), None)
    if prj is not None:
        text = prj.read_text(errors="replace")
        low = text.lower()
        if text.lstrip().upper().startswith(("PROJCS", "PROJCRS")) or not any(d in low for d in GOOD_DATUMS):
            name = re.search(r'(?:GEOGCS|GEOGCRS|PROJCS|PROJCRS)\s*\[\s*"([^"]*)"', text)
            raise ImportError_(f"{Path(path).name} is not in GPS coordinates ({name.group(1) if name else 'its .prj'}). "
                               "Save it in EPSG:4326, e.g. in QGIS (Export > Save Features As), and try again.")
    src = shapefile.Reader(str(Path(path).with_suffix("")))
    names = [f[0] for f in src.fields[1:]]
    for rec, shp in zip(src.iterRecords(), src.iterShapes()):
        props = dict(zip(names, rec))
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
        db = sqlite3.connect(part)
        db.executescript("""
            CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
            CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
            CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
            CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);""")
        cells, n, no_height, not_polygon = set(), 0, 0, 0
        for props, rings in features(data):
            if not rings:
                not_polygon += 1
                continue
            h = height_of(props, height, floors, per_floor)
            if h is None:
                no_height += 1
                continue
            xs = [x for r in rings for x, _ in r]
            ys = [y for r in rings for _, y in r]
            x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
            if not (-180 <= x0 <= x1 <= 180 and -90 <= y0 <= y1 <= 90):
                raise ImportError_(f"{path.name} is not in GPS coordinates (found {x0:.0f}, {y0:.0f}). "
                                   "Save it in WGS84 (EPSG:4326) and try again.")
            n += 1
            db.execute("INSERT INTO idx VALUES (?,?,?,?,?)", (n, x0, x1, y0, y1))
            db.execute("INSERT INTO b VALUES (?,?,?)", (n, float(h), pack(rings)))
            for cx in range(math.floor(x0 / CELL_DEG), math.floor(x1 / CELL_DEG) + 1):
                for cy in range(math.floor(y0 / CELL_DEG), math.floor(y1 / CELL_DEG) + 1):
                    cells.add((cx, cy))
            if n % 100000 == 0:
                progress(f"{n:,} buildings read ({time.time() - t0:.0f} s)")
        if not n:
            raise ImportError_(f"{path.name}: no building has a height (left out {no_height:,})")
        progress(f"Saving {n:,} buildings")
        db.executemany("INSERT INTO cover VALUES (?,?)", sorted(cells))
        db.executemany("INSERT INTO meta VALUES (?,?)", [
            ("source", source), ("file", path.name), ("cell_deg", str(CELL_DEG)),
            ("built", time.strftime("%Y-%m-%d")), ("count", str(n)), ("no_height", str(no_height)),
            ("fields", json.dumps({"height": height, "floors": floors, "per_floor": per_floor})),
            # new for every build: the same file built twice in a day (other height fields)
            # would otherwise reuse the old map tiles and route checks (city.City.stamp)
            ("build_id", str(time.time_ns()))])
        db.commit()
        db.execute("VACUUM")
        db.close()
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
    db.executescript("""
        CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
        CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
        CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);""")
    higher, full, cells, n = set(), set(), set(), 0
    lines = []
    for k, e in enumerate(items):
        src = sqlite3.connect(f"file:{SOURCES / e['file']}?mode=ro", uri=True)
        top, kept, dropped = n, 0, 0
        for _, h, geom, x0, x1, y0, y1 in src.execute(
                "SELECT b.id, b.h, b.geom, i.minx, i.maxx, i.miny, i.maxy FROM b JOIN idx i ON i.id = b.id"):
            cs = _cells(x0, x1, y0, y1)
            if k and all(c in full for c in cs):
                dropped += 1
                continue
            if k and any(c in higher for c in cs):
                near = db.execute("SELECT b.geom FROM idx JOIN b ON b.id = idx.id WHERE idx.id <= ? AND "
                                  "maxx >= ? AND minx <= ? AND maxy >= ? AND miny <= ?",
                                  (top, x0, x1, y0, y1)).fetchall()
                if near:
                    p = _poly(geom)
                    if any(p.intersection(_poly(g)).area > 0 for (g,) in near):
                        dropped += 1
                        continue
            n += 1
            kept += 1
            db.execute("INSERT INTO idx VALUES (?,?,?,?,?)", (n, x0, x1, y0, y1))
            db.execute("INSERT INTO b VALUES (?,?,?)", (n, h, geom))
            cells.update(cs)
        higher |= set(src.execute("SELECT cx, cy FROM cover"))
        src.close()
        full = {c for c in higher if all((c[0] + i, c[1] + j) in higher for i in (-1, 0, 1) for j in (-1, 0, 1))}
        line = f"{e['source']}: {kept:,} buildings" + (f" ({dropped:,} left out: a higher dataset covers them)" if dropped else "")
        lines.append(line)
        progress(line)
    db.executemany("INSERT INTO cover VALUES (?,?)", sorted(cells))
    db.executemany("INSERT INTO meta VALUES (?,?)", [
        ("source", " + ".join(e["source"] for e in items)), ("file", " + ".join(e["source"] for e in items)),
        ("cell_deg", str(CELL_DEG)), ("built", time.strftime("%Y-%m-%d")), ("count", str(n)),
        ("sources", json.dumps([{"id": e["id"], "source": e["source"]} for e in items])),
        ("build_id", str(time.time_ns()))])
    db.commit()
    db.execute("VACUUM")
    db.close()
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
