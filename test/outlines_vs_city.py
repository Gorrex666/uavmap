#!/usr/bin/env python3
"""Open Buildings of a downloaded area against the city data, where both are on this computer:
the 4 m squares, and the building outlines (outlines.py) if the area has them.

  python3 test/outlines_vs_city.py [AREA_ID] [--pieces 80]

Run by hand. It reads some pieces of 1 km², every 2 m, and writes nothing. Heights in metres,
against the city data (its own heights on its own ground file)."""
import libpath  # noqa: F401  (lib/ on the path)
import argparse
import math
import sys
import zlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import areas  # noqa: E402
import city  # noqa: E402
import outlines  # noqa: E402

STEP_M = 2.0


def heights(c, w, s, e, n, shape):
    """The highest roof of a building file every STEP_M over a box, 0 = none."""
    img = Image.new("F", (shape[1], shape[0]), 0)
    draw = ImageDraw.Draw(img)
    kx, ky = shape[1] / (e - w), shape[0] / (n - s)
    for _, h, blob in sorted(c.rows(w, s, e, n), key=lambda r: r[1]):
        for ring in city.rings(blob):
            if len(ring) >= 3:
                draw.polygon([((x - w) * kx - .5, (n - y) * ky - .5) for x, y in ring], fill=float(h))
    return np.asarray(img)


def line(name, d):
    print(f"  {name:34s}{d.mean():+8.1f}{np.abs(d).mean():9.1f}{(d < -5).mean() * 100:12.1f} %{(d < -10).mean() * 100:12.1f} %"
          f"{(d > 10).mean() * 100:12.1f} %")


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("area", nargs="?")
    a.add_argument("--pieces", type=int, default=80)
    a = a.parse_args()
    metas = [m for m in areas.metas() if a.area in (None, m["id"])]
    if not metas or not city.PATH.exists() or not city.ground_path("fabdem").exists():
        sys.exit("needs a downloaded area, the city data and its ground file")
    m = metas[0]
    c, area = city.City(), areas.load(m["id"])
    c.ground = city.Ground.load(city.ground_path("fabdem"))
    shapes = city.City(outlines.path(m["id"])) if m.get("outlines") else None
    cells = sorted(p for p in c.cover if c.coverage((p[0] + .5) * c.cell, (p[1] + .5) * c.cell) == 2)
    rnd, got, used = np.random.default_rng(1), [], 0
    for k in rnd.permutation(len(cells)):
        w, s = (cells[k][0] - 1.5) * c.cell, (cells[k][1] - 1.5) * c.cell
        e, n = w + .011, s + .009
        shape = int((n - s) * areas.KY / STEP_M), int((e - w) * areas.KX * math.cos(math.radians(s)) / STEP_M)
        lat, lon = np.meshgrid(n - (np.arange(shape[0]) + .5) * (n - s) / shape[0], w + (np.arange(shape[1]) + .5) * (e - w) / shape[1], indexing="ij")
        lat, lon = lat.ravel(), lon.ravel()
        ob = area.ob_at(lon, lat)
        in_city = c.coverage_many(lon, lat) == 2
        if not np.isfinite(ob).all() or in_city.mean() < .8:
            continue
        real = heights(c, w, s, e, n, shape).ravel()
        ground = city.ground_many(c, lon, lat)
        out = heights(shapes, w, s, e, n, shape).ravel() if shapes else np.zeros(len(real))
        got.append(np.stack((real, real + ground, ob, out))[:, in_city])
        used += 1
        if used >= a.pieces:
            break
    if not got:
        sys.exit("the area and the city data do not overlap")
    real, top, ob, out = np.concatenate(got, axis=1)
    print(f'"{m["name"]}": {used} pieces of 1 km², {m.get("outlines") or "no"} outlines')
    print(f"  {'':34s}{'average':>8s}{'off by':>9s}{'> 5 m low':>14s}{'> 10 m low':>14s}{'> 10 m high':>14s}")
    roof = real > 0
    for text, k in (("all roofs", roof), ("roofs 20 m and taller", real >= 20)):
        line(f"squares, {text}", (ob - top)[k])
        if shapes:
            both = k & (out > 0)
            line("  the same roofs, where outlined", (ob - top)[both])
            line("  outlines there", (out - top)[both])
    if shapes:
        print(f"  roofs with an outline: {(out[roof] > 0).mean() * 100:.0f} %; 20 m and taller: {(out[real >= 20] > 0).mean() * 100:.0f} %; "
              f"outlines with no roof under them: {(real[out > 0] <= 0).mean() * 100:.0f} %")


if __name__ == "__main__":
    main()
