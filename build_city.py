#!/usr/bin/env python3
"""Convert a building shapefile into the compact local index the app uses.

  python3 build_city.py /path/to/tejido.shp
  python3 build_city.py /path/to/buildings.shp --source "Overture Maps buildings (ODbL)"

The shapefile needs WGS84 (GPS) coordinates and an 'altura' field: building
height in metres above ground. Buenos Aires "Tejido Urbano" has both; for other
sources see docs/BUILDING_DATA.md. --source is the name shown in the app.

Writes city_buildings.sqlite next to this script. Run once (takes minutes).
Needs: pip install pyshp
"""
import argparse
import array
import math
import sqlite3
import sys
import time
import zlib
from pathlib import Path

import shapefile

OUT = Path(__file__).resolve().parent / "city_buildings.sqlite"
CELL_DEG = 0.0025   # coverage grid, about 230 x 280 m


def pack(shape):
    """Polygon rings as int32 (degrees * 1e7), zlib-compressed."""
    a = array.array("i", [len(shape.parts)] + list(shape.parts))
    for x, y in shape.points:
        a.append(round(x * 1e7))
        a.append(round(y * 1e7))
    return zlib.compress(a.tobytes(), 6)


TEJIDO = "Tejido Urbano, Gobierno de la Ciudad de Buenos Aires (CC-BY-2.5-AR)"


def main(path, source=TEJIDO):
    src = shapefile.Reader(str(Path(path).with_suffix("")))
    prj = Path(path).with_suffix(".prj")
    if prj.exists() and "WGS_1984" not in prj.read_text():
        sys.exit("Expected WGS84 (GPS) coordinates; this file uses another system.")
    fields = [f[0] for f in src.fields[1:]]
    if "altura" not in fields:
        sys.exit("No 'altura' field (height in metres above ground). "
                 "For data other than Tejido Urbano see docs/BUILDING_DATA.md.")
    tmp = OUT.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript("""
        CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
        CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
        CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
        CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);""")
    cells, n, skipped, t0 = set(), 0, 0, time.time()
    for rec, shp in zip(src.iterRecords(fields=["altura"]), src.iterShapes()):
        h = rec[0]
        if shp.shapeType not in (5, 15, 25) or not shp.points or h is None or h <= 0:
            skipped += 1
            continue
        x0, y0, x1, y1 = shp.bbox
        n += 1
        db.execute("INSERT INTO idx VALUES (?,?,?,?,?)", (n, x0, x1, y0, y1))
        db.execute("INSERT INTO b VALUES (?,?,?)", (n, float(h), pack(shp)))
        for cx in range(math.floor(x0 / CELL_DEG), math.floor(x1 / CELL_DEG) + 1):
            for cy in range(math.floor(y0 / CELL_DEG), math.floor(y1 / CELL_DEG) + 1):
                cells.add((cx, cy))
        if n % 200000 == 0:
            print(f"{n} buildings, {time.time() - t0:.0f} s")
    db.executemany("INSERT INTO cover VALUES (?,?)", sorted(cells))
    db.executemany("INSERT INTO meta VALUES (?,?)", [
        ("source", source),
        ("file", Path(path).name), ("cell_deg", str(CELL_DEG)),
        ("built", time.strftime("%Y-%m-%d"))])
    db.commit()
    db.execute("VACUUM")
    db.close()
    tmp.replace(OUT)
    print(f"done: {n} buildings, {skipped} skipped, {len(cells)} coverage cells, "
          f"{OUT.stat().st_size / 1e6:.0f} MB in {time.time() - t0:.0f} s -> {OUT}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shapefile", help="building outlines (.shp) with an 'altura' field")
    ap.add_argument("--source", default=TEJIDO,
                    help="data name and licence, shown in the app (default: Tejido Urbano)")
    a = ap.parse_args()
    main(a.shapefile, a.source)
