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
CELL_DEG = 0.0025   # coverage grid, about 230 x 280 m
TEJIDO_URL = ("https://cdn.buenosaires.gob.ar/datosabiertos/datasets/secretaria-de-desarrollo-urbano/"
              "tejido-urbano/tejido.zip")
TEJIDO = "Tejido Urbano, Gobierno de la Ciudad de Buenos Aires (CC-BY-2.5-AR)"
FLOOR_M = 3.0
# field names, lower case, best first
HEIGHT_FIELDS = ["altura", "height", "building_height", "bldg_height", "height_m", "alt_m", "hgt", "h"]
FLOOR_FIELDS = ["num_floors", "building:levels", "building_levels", "levels", "floors", "storeys",
                "pisos", "cant_pisos", "n_pisos", "num_pisos"]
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


def pick_fields(names):
    """(height field, floors field) among the names, each or None."""
    low = {n.lower(): n for n in names}
    h = next((low[f] for f in HEIGHT_FIELDS if f in low), None)
    fl = next((low[f] for f in FLOOR_FIELDS if f in low), None)
    return h, fl


def height_of(props, hf, ff):
    h = number(props.get(hf)) if hf else None
    if h is not None and h > 0:
        return h
    n = number(props.get(ff)) if ff else None
    return n * FLOOR_M if n is not None and n > 0 else None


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


# ---------------------------------------------------------------- readers
def read_geojson_features(path):
    """Features of a GeoJSON file, or of a GeoJSON-lines file."""
    with open(path, "rb") as f:
        head = f.read(2048).lstrip()
    if head.startswith(b"{") and b'"FeatureCollection"' not in head and b"\n{" in head:
        with open(path, encoding="utf-8") as f:   # GeoJSON lines
            for line in f:
                line = line.strip().lstrip("\x1e")
                if line:
                    yield json.loads(line)
        return
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    crs = json.dumps(doc.get("crs") or {})
    if crs != "{}" and not re.search(r"4326|CRS84|WGS ?84", crs, re.I):
        raise ImportError_(f"{Path(path).name} is not in GPS coordinates ({crs[:80]}). "
                           "Save it as GeoJSON in WGS84 (EPSG:4326), e.g. in QGIS, and try again.")
    yield from doc.get("features", []) if doc.get("type") == "FeatureCollection" else [doc]


def geojson_buildings(path):
    """(height or None, rings) per building, and the field names used."""
    feats = read_geojson_features(path)
    head = [ft for _, ft in zip(range(1000), feats)]   # fields can differ between features
    if not head:
        raise ImportError_(f"{Path(path).name} has no features")
    keys = {k for ft in head for k in (ft.get("properties") or {})}
    hf, ff = pick_fields(keys)
    def gen():
        for ft in _chain(head, feats):
            g = ft.get("geometry") or {}
            props = ft.get("properties") or {}
            if g.get("type") == "Polygon":
                polys = [g.get("coordinates") or []]
            elif g.get("type") == "MultiPolygon":
                polys = g.get("coordinates") or []
            else:
                yield None, None
                continue
            rings = [[(p[0], p[1]) for p in ring] for poly in polys for ring in poly[:1] if ring]
            yield height_of(props, hf, ff), rings
    return gen(), hf, ff


def _chain(head, rest):
    yield from head
    yield from rest


def shapefile_buildings(path):
    import shapefile   # pyshp
    prj = Path(path).with_suffix(".prj")
    if prj.exists():
        text = prj.read_text(errors="replace")
        if text.lstrip().upper().startswith("PROJCS") or "WGS" not in text.upper():
            raise ImportError_(f"{Path(path).name} is not in GPS coordinates (WGS84). "
                               "Save it in EPSG:4326, e.g. in QGIS (Export > Save Features As), and try again.")
    src = shapefile.Reader(str(Path(path).with_suffix("")))
    names = [f[0] for f in src.fields[1:]]
    hf, ff = pick_fields(names)
    def gen():
        for rec, shp in zip(src.iterRecords(), src.iterShapes()):
            if shp.shapeType not in (5, 15, 25) or not shp.points:
                yield None, None
                continue
            props = dict(zip(names, rec))
            parts = list(shp.parts) + [len(shp.points)]
            rings = [shp.points[a:b] for a, b in zip(parts, parts[1:]) if b - a >= 3]
            yield height_of(props, hf, ff), [[(x, y) for x, y, *_ in r] for r in rings]
    return gen(), hf, ff


def open_buildings(path, tmp):
    """Reader for any supported file; a .zip is unpacked into tmp first."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".zip":
        with zipfile.ZipFile(p) as z:
            names = [n for n in z.namelist() if not n.startswith("__MACOSX")]
            shp = [n for n in names if n.lower().endswith(".shp")]
            gj = [n for n in names if n.lower().endswith((".geojson", ".json", ".geojsonl", ".geojsonseq"))]
            if shp:
                pick = max(shp, key=lambda n: z.getinfo(n).file_size)   # the biggest layer
                stem = pick[:-4]
                for n in names:
                    if n.lower().startswith(stem.lower() + "."):
                        z.extract(n, tmp)
                return open_buildings(Path(tmp) / pick, tmp)
            if gj:
                pick = max(gj, key=lambda n: z.getinfo(n).file_size)
                z.extract(pick, tmp)
                return open_buildings(Path(tmp) / pick, tmp)
        raise ImportError_(f"{p.name} holds no shapefile (.shp) or GeoJSON")
    if ext == ".shp":
        if not p.with_suffix(".dbf").exists():
            raise ImportError_(f"{p.name}: its .dbf file must be in the same folder (or send all of them in a .zip)")
        return shapefile_buildings(p)
    if ext in (".geojson", ".json", ".geojsonl", ".geojsonseq"):
        return geojson_buildings(p)
    raise ImportError_(f"{p.name}: use a .zip, .shp, .geojson or .geojsonl file")


# ---------------------------------------------------------------- build
def build(path, source=None, progress=print, finish=True):
    """Read `path`, write OUT. Returns a summary dict. progress(text) gets status lines.
    finish=False leaves the result in OUT + ".part": the running app swaps it in itself
    (it must first close the old file, which Windows cannot replace while it is open)."""
    t0 = time.time()
    path = Path(path)
    tmp = tempfile.mkdtemp(prefix="uavmap-import-")
    try:
        rows, hf, ff = open_buildings(path, tmp)
        if not hf and not ff:
            raise ImportError_(f"{path.name} has no height or floors field (looked for "
                               f"{', '.join(HEIGHT_FIELDS[:4])}, {', '.join(FLOOR_FIELDS[:3])} ...)")
        how = f"height from '{hf}'" + (f", else '{ff}' x {FLOOR_M:g} m" if ff else "") if hf \
            else f"height = '{ff}' x {FLOOR_M:g} m"
        progress(f"Reading {path.name}: {how}")
        if source is None:
            source = TEJIDO if path.name.lower().startswith("tejido") or (hf or "").lower() == "altura" \
                else f"{path.stem} (imported {time.strftime('%Y-%m-%d')})"
        part = OUT.with_name(OUT.name + ".part")
        part.unlink(missing_ok=True)
        db = sqlite3.connect(part)
        db.executescript("""
            CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
            CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
            CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
            CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);""")
        cells, n, no_height, not_polygon = set(), 0, 0, 0
        for h, rings in rows:
            if rings is None or not rings:
                not_polygon += 1
                continue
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
            db.close()
            part.unlink(missing_ok=True)
            raise ImportError_(f"{path.name}: no building has a height (left out {no_height:,})")
        progress(f"Saving {n:,} buildings")
        db.executemany("INSERT INTO cover VALUES (?,?)", sorted(cells))
        db.executemany("INSERT INTO meta VALUES (?,?)", [
            ("source", source), ("file", path.name), ("cell_deg", str(CELL_DEG)),
            ("built", time.strftime("%Y-%m-%d")), ("count", str(n)),
            ("no_height", str(no_height)),
            # new for every build: the same file built twice in a day (other height fields)
            # would otherwise reuse the old map tiles and route checks (city.City.stamp)
            ("build_id", str(time.time_ns()))])
        db.commit()
        db.execute("VACUUM")
        db.close()
        if finish:
            part.replace(OUT)
        share = no_height / (n + no_height)
        summary = {"source": source, "buildings": n, "no_height": no_height, "not_polygon": not_polygon,
                   "seconds": round(time.time() - t0), "mb": round((OUT if finish else part).stat().st_size / 1e6)}
        progress(f"Done: {n:,} buildings, {summary['mb']} MB, in {summary['seconds']} s"
                 + (f". {no_height:,} buildings ({share:.0%}) had no height and were left out" if no_height else ""))
        if share > 0.2:
            progress("Warning: many buildings have no height. Where this data covers the map, Open Buildings "
                     "is not used, so those buildings are not checked. Consider Map shows: Both, "
                     "or Buildings: highest of both.")
        return summary
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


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


def download_ba(progress=print, finish=True):
    url = os.environ.get("UAVMAP_TEJIDO_URL") or TEJIDO_URL   # tests use a local copy
    return build(download(url, progress), TEJIDO, progress, finish)


def job(kind, arg, queue):
    """Runs in its own process for the app (Building data in the page): download or import,
    leaving the result in OUT + ".part". Sends ("line", text), then ("done", summary) or ("error", text)."""
    say = lambda text: queue.put(("line", text))
    try:
        summary = download_ba(say, finish=False) if kind == "download" else build(arg, None, say, finish=False)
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
    a = ap.parse_args()
    try:
        if a.download_ba:
            download_ba()
        elif a.file:
            build(a.file, a.source)
        else:
            ap.print_help()
            sys.exit(2)
    except ImportError_ as e:
        sys.exit(f"Not imported: {e}")
