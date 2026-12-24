"""The heavy loops in C (native/fast.c), loaded with ctypes. Optional: without the library the
same work is done in numpy (rays.py, analysis.py), with the same results, about 20x slower.

The library lies ready in native/ for 64-bit Linux; the Windows installers bring their own, built
by GitHub (.github/workflows/release.yml). Another system, or after a change of fast.c:
    python3 fast.py build      (needs a C compiler)
    python3 fast.py            says which one is used (exit code 1: none)
UAVMAP_NO_FAST=1 in the environment switches it off.
"""
import ctypes
import hashlib
import math
import os
import platform
import struct
import subprocess
import sys
import threading
from ctypes import POINTER, Structure, c_char_p, c_double, c_int, c_int32, c_int64, c_void_p
from pathlib import Path

import numpy as np

from paths import APP, WINDOWS

NATIVE = APP / "native"
SOURCE = NATIVE / "fast.c"
SAVED = {"lib": None, "note": None}
_lock = threading.Lock()


def source_id():
    """Which fast.c a library was built from (line ends do not count: git changes them on Windows)."""
    return hashlib.sha256(SOURCE.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]


def library():
    """The library's file for this computer."""
    bits = struct.calcsize("P") * 8
    if WINDOWS:
        return NATIVE / f"fast-windows-{bits}bit.dll"
    machine = {"amd64": "x86_64"}.get(platform.machine().lower(), platform.machine().lower())
    return NATIVE / f"fast-{sys.platform}-{machine}-{bits}bit.so"


class CityC(Structure):
    _fields_ = [(k, c_void_p) for k in ("xy", "last", "h", "box", "bstart", "rank", "odd", "cell_start", "cell_b")] \
        + [("cx", c_double), ("cy", c_double)] \
        + [(k, c_int32) for k in ("i_min", "j_min", "ni", "nj", "n", "max_vertices")]


class RaysC(Structure):
    _fields_ = [("n", c_int32)] \
        + [(k, c_void_p) for k in ("ux", "uy", "D", "dlon", "dlat", "first")] \
        + [(k, c_double) for k in ("lon0", "lat0", "kx", "ky", "w", "bm", "suspect")] \
        + [("all_city", c_int32), ("gin", c_void_p), ("obin", c_void_p), ("grid", c_void_p)] \
        + [(k, c_double) for k in ("glon0", "glat1", "gstep")] \
        + [("rows", c_int32), ("cols", c_int32), ("cov", c_void_p), ("cov_cell", c_double),
           ("cov_x0", c_int64), ("cov_y0", c_int64), ("cov_rows", c_int32), ("cov_cols", c_int32),
           ("has_city", c_int32), ("city", CityC),
           ("height", c_void_p * 3), ("own", c_void_p), ("tallest", c_void_p), ("total", c_int64 * 3),
           ("wide", c_int32)]


class AreaC(Structure):
    _fields_ = [("ob", c_void_p), ("g", c_void_p)] \
        + [(k, c_double) for k in ("lon0", "lat1", "dlon", "dlat", "glon0", "glat1", "gstep")] \
        + [(k, c_int32) for k in ("rows", "cols", "grows", "gcols", "wide", "nodata", "base")]


def _open(path):
    lib = ctypes.CDLL(str(path))
    P, D, I, L = c_void_p, c_double, c_int32, c_int64
    for name, args, res in (
            ("uf_source", [], c_char_p),
            ("uf_size", [I], I),
            ("uf_rays", [POINTER(RaysC)], c_int),
            ("uf_full_city", [I, P, P, P, D, D, P, D, L, L, I, I, P], None),
            ("uf_highs", [P, I, I, P, P, P], None),
            ("uf_reach", [I, P, P, P, D, D, P, I, I, D, D, D, P, P], None),
            ("uf_select", [I, P, P, P, P, P, P, D, D, D, D, P], I),
            ("uf_strips", [I, P, P, P, D, D, D, D, POINTER(CityC), P, P, P, P], c_int),
            ("uf_near", [D, D, D, D, D, D, D, POINTER(CityC), P], I),
            ("uf_roof_grid", [POINTER(CityC), D, D, D, D, D, D, D, D, D, D, I, I, P, P], None),
            ("uf_line_cuts", [D, D, D, D, D, D, D, POINTER(CityC), P, P, P], I),
            ("uf_outline_rows", [P, L, D, D, D, D, P, P, P, P], None),
            ("uf_outline_make", [POINTER(AreaC), D, D, D, D, D, I, P, P, P, P, P, P, P], L),
            ("uf_rings", [POINTER(CityC), I, P, P, P, P], I),
            ("uf_fill", [P, I, I, I, P, P, P, P], c_int),
            ("uf_colours", [P, I, I, P, P], I),
            ("uf_geojson", [P, L, I, I, c_char_p, I, c_char_p, I, D, I, P, P, P, P, P, P, P], I),
            ("uf_shp", [P, L, I, P, I, P, L, P, P, P, P], I),
            ("uf_column", [P, I, I, I, I, I, P, P], None),
            ("uf_buildings", [I, P, P, P, D, P, P, P, P], L),
            ("uf_area_route", [POINTER(AreaC), I, P, P, D, D, D, I, P, P, I, P, P, P, P, P], c_int),
            ("uf_area_rays", [POINTER(AreaC), I, P, P, P, P, D, D, D, D, D, P, I, D, P, P], c_int)):
        f = getattr(lib, name)
        f.argtypes, f.restype = args, res
    for k, struct_ in enumerate((CityC, RaysC, AreaC)):   # the same layout here and there, or a call would crash
        if lib.uf_size(k) != ctypes.sizeof(struct_):
            raise OSError(f"{struct_.__name__} differs between fast.py and {path.name}")
    return lib


def lib():
    """The loaded library, or None: numpy is used."""
    if os.environ.get("UAVMAP_NO_FAST") == "1":
        return None
    with _lock:
        if SAVED["note"] is None:
            path = library()
            try:
                if not path.is_file():
                    raise OSError(f"{path.name} is not there")
                got = _open(path)
                made = got.uf_source().decode()
                if not SOURCE.is_file() or made != source_id():   # never run one built from another fast.c
                    raise OSError(f"{path.name} is not from this fast.c")
                SAVED.update(lib=got, note="C")
            except (OSError, AttributeError) as e:
                SAVED.update(lib=None, note=str(e)[:200])
        return SAVED["lib"]


def note():
    """Which library is used, or why none is."""
    if os.environ.get("UAVMAP_NO_FAST") == "1":
        return "switched off (UAVMAP_NO_FAST)"
    return library().name if lib() else SAVED["note"]


def build(out=None):
    """Compile native/fast.c for this computer. Only instructions every processor of its kind has."""
    out = Path(out or library())
    if WINDOWS:   # Microsoft's compiler, found by setuptools (GitHub's Windows computers have it)
        from setuptools._distutils.ccompiler import new_compiler
        import tempfile
        cc = new_compiler(compiler="msvc")
        with tempfile.TemporaryDirectory() as tmp:
            objs = cc.compile([str(SOURCE)], output_dir=tmp, macros=[("SOURCE_ID", source_id())],
                              extra_preargs=["/O2", "/fp:precise"])
            cc.link_shared_object(objs, str(out))
    else:
        for cc in (os.environ.get("CC"), "cc", "gcc", "clang"):
            if not cc:
                continue
            cmd = [cc, "-std=c99", "-O2", "-fPIC", "-shared", "-fvisibility=hidden", "-ffp-contract=off",
                   "-DSOURCE_ID=" + source_id(), "-o", str(out) + ".tmp", str(SOURCE), "-s"]
            try:
                subprocess.run(cmd, check=True)
            except FileNotFoundError:
                continue
            os.replace(str(out) + ".tmp", out)
            break
        else:
            raise SystemExit("No C compiler found (Linux Mint: sudo apt-get install gcc libc6-dev).")
    _open(out)
    print(f"built {out} ({out.stat().st_size // 1024} KB)")
    return out


# ------------------------------------------------------------------------- the calls
def ptr(a):
    return a.ctypes.data


def city_c(e):
    """The C view of rays.Edges e (its arrays, not a copy: keep e alive)."""
    g = e.tight()
    c = CityC(ptr(e.xy), ptr(e.last), ptr(e.h), ptr(e.box), ptr(e.bstart), ptr(e.rank), ptr(e.odd), ptr(g.start), ptr(g.b), e.cx, e.cy,
              g.i_min, g.j_min, g.ni, g.nj, e.n, e.max_vertices)
    c.keep = (e, g)
    return c


def rays(L, h0, kx, ky, half_w, bm, lon, lat, D, steps, suspect, city=None, all_city=False, ground=None,
         given=None, cover=None):
    """Profiles of a batch of rays from h0 to (lon, lat), D metres away, steps per ray (analysis.bins_of).
    city: the buildings (city_c()); ground: the city's ground grid (whole rays inside the city), or
    given = (ground, obstacle) per step, all rays in a row; cover: City.cover_grid().
    Returns (own, [city, ob, max], tallest) as los_profiles.Block holds them."""
    n, total = len(D), int(steps.sum())
    dlon, dlat = lon - h0["lon"], lat - h0["lat"]
    Dm = np.maximum(D, 1e-9)
    first = np.concatenate(([0], np.cumsum(steps, dtype=np.int64)))
    keep = [np.ascontiguousarray(a, float) for a in (dlon * kx / Dm, dlat * ky / Dm, D, dlon, dlat)]
    q = RaysC()
    q.n = n
    q.ux, q.uy, q.D, q.dlon, q.dlat = map(ptr, keep)
    q.first = ptr(first)
    q.lon0, q.lat0, q.kx, q.ky, q.w, q.bm, q.suspect, q.all_city = h0["lon"], h0["lat"], kx, ky, half_w, bm, suspect, all_city
    if given is not None:
        given = [np.ascontiguousarray(a, float) for a in given]
        q.gin, q.obin = map(ptr, given)
    else:
        grid = ground.grid32()
        q.grid, q.glon0, q.glat1, q.gstep = ptr(grid), ground.lon0, ground.lat1, ground.step
        q.rows, q.cols = grid.shape
    if cover is not None:
        cells, x0, y0, size = cover
        q.cov, q.cov_x0, q.cov_y0, q.cov_cell = ptr(cells), int(x0), int(y0), size
        q.cov_rows, q.cov_cols = cells.shape
    if city is not None:
        q.has_city, q.city = 1, city
    own, tallest = np.empty(n, np.uint8), np.empty(n)
    q.own, q.tallest = ptr(own), ptr(tallest)
    for kind in (np.int16, np.int32):
        h = [np.empty(total, kind) for _ in range(3)]
        for t in range(3):
            q.height[t] = ptr(h[t])
        q.wide = kind is np.int32
        answer = L.uf_rays(ctypes.byref(q))
        if answer == 1:
            raise MemoryError("not enough memory for the line of sight")
        if answer == 0:   # else: a height over 3,276.7 m, again with 4 bytes
            break
    return own, [a if m == total else a[:m].copy() for a, m in zip(h, q.total)], tallest


def highs(L, h, steps):
    """The highest of every 16 steps of rays in a row (2 or 4 byte heights), and per ray: a step has no terrain data."""
    h, steps = np.ascontiguousarray(h), np.ascontiguousarray(steps, np.int32)
    out, gap = np.empty(int(((steps + 15) // 16).sum()), h.dtype), np.empty(len(steps), np.uint8)
    L.uf_highs(ptr(h), h.itemsize == 4, len(steps), ptr(steps), ptr(out), ptr(gap))
    return out, gap


def full_city(L, h0, lon, lat, D, cover):
    """Per ray: all of it inside full city coverage (analysis.ray_full_city)."""
    cells, x0, y0, size = cover
    dlon, dlat, D = (np.ascontiguousarray(a, float) for a in (lon - h0["lon"], lat - h0["lat"], D))
    out = np.empty(len(D), np.uint8)
    L.uf_full_city(len(D), ptr(dlon), ptr(dlat), ptr(D), h0["lon"], h0["lat"], ptr(cells), size, int(x0), int(y0),
                   *cells.shape, ptr(out))
    return out.astype(bool)


def reach(L, grid, xy, A, B, lam):
    """analysis.danger_reach()"""
    roof, x0, y0, cell = grid
    x, y, B, roof = (np.ascontiguousarray(a, float) for a in (xy[:, 0], xy[:, 1], B, roof))
    D, out = np.hypot(x, y), np.empty(len(x))
    L.uf_reach(len(x), ptr(x), ptr(y), ptr(B), A, lam, ptr(roof), *roof.shape, x0, y0, cell, ptr(D), ptr(out))
    return out


def select(L, th, reach_, D, slope, d, must, gl, gv, smax, wide):
    """The adaptive choice of rays in analysis.make_rays()."""
    a = [np.ascontiguousarray(v, float) for v in (th, reach_, D, slope, d)]
    must = np.ascontiguousarray(must, np.uint8)
    out = np.empty(2 * len(d) + 1, np.int32)
    n = L.uf_select(len(d), *map(ptr, a), ptr(must), gl, gv, smax, wide, ptr(out))
    return out[:n]


def strips(L, e, pts, first, half_w, ky, suspect):
    """City.strip_max() for many strips, pts (lon, lat) in a row, strip i from first[i] to first[i + 1]:
    (tallest, suspect, unsure: too close to the edge of the strip to tell, for strip_max_many())."""
    n = len(first) - 1
    kx = 111320 * np.cos(np.radians(pts[first[:-1], 1]))
    out = [np.empty(n) for _ in range(4)]
    c = city_c(e)
    sure = half_w * math.cos(math.pi / 64) - 0.002   # shapely's circle is a polygon with 64 corners
    if L.uf_strips(n, ptr(pts), ptr(first), ptr(kx), ky, sure, half_w + 0.02, suspect, ctypes.byref(c), *map(ptr, out)):
        raise MemoryError("not enough memory for the route check")
    best, big, maybe, maybe_big = out
    return best, big, (maybe > best) | (maybe_big > big)


def near(L, e, a, b, dist):
    """Database ids of the buildings within dist metres of the straight line from a to b."""
    c, out = city_c(e), np.empty(e.n + 1, np.int32)
    kx = 111320 * math.cos(math.radians(a["lat"]))
    n = L.uf_near(a["lon"], a["lat"], b["lon"], b["lat"], kx, 110574.0, dist, ctypes.byref(c), ptr(out))
    if n < 0:
        raise MemoryError("not enough memory for the route check")
    return e.ids[out[:n]].tolist()


def roof_grid(L, e, loc, w, x0, y0, x1, y1, cell, ground, top):
    """The buildings' part of analysis.roof_grid(): top (at first the ground) becomes the tallest roof per cell."""
    ground, top = np.ascontiguousarray(ground, float), np.ascontiguousarray(top, float)
    L.uf_roof_grid(ctypes.byref(city_c(e)), loc.lon0, loc.lat0, loc.kx, loc.ky, w, x0, y0, x1, y1, cell, *top.shape,
                   ptr(ground), ptr(top))
    return top


def line_cuts(L, e, a, b, half_w):
    """City.line_profile() for the plain cases: [(from, to, height)] rows, and the database ids of the
    buildings left for shapely (the line crosses them in several pieces, or ends there)."""
    out, ask, asked = np.empty((e.n + 1, 3)), np.empty(e.n + 1, np.int32), c_int32()
    c = city_c(e)
    n = L.uf_line_cuts(a["lon"], a["lat"], b["lon"], b["lat"], 111320 * math.cos(math.radians(a["lat"])), 110574.0, half_w,
                       ctypes.byref(c), ptr(out), ptr(ask), ctypes.addressof(asked))
    if n < 0:
        raise MemoryError("not enough memory for the route check")
    return out[:n].copy(), e.ids[ask[:asked.value]].tolist()


def rings(L, e, b):
    """The outlines of the buildings b of rays.Edges e, as city.Packed.outlines() gives them."""
    b = np.ascontiguousarray(b, np.int32)
    points = int((e.bstart[b + 1] - e.bstart[b]).sum())
    most = points // 3 + len(b) + 1
    xy, end, owner = np.empty((points + most, 2), np.int32), np.empty(most, np.int32), np.empty(most, np.int32)
    n = L.uf_rings(ctypes.byref(city_c(e)), len(b), ptr(b), ptr(xy), ptr(end), ptr(owner))
    end = end[:n]
    return xy[:end[-1] if n else 0], np.concatenate(([0], end[:-1])).astype(np.int32)[:n], end, owner[:n]


def fill(L, canvas, xy, start, end, colours):
    """Fill rings in canvas (rows, columns, 4 bytes) as Pillow's polygon() does: ring k = the points start[k] to
    end[k] of xy (whole pixels), colours[k] its 4 bytes as one number."""
    xy, start, end = (np.ascontiguousarray(v, np.int32) for v in (xy, start, end))
    colours = np.ascontiguousarray(colours, np.uint32)
    if L.uf_fill(ptr(canvas), canvas.shape[1], canvas.shape[0], len(start), ptr(start), ptr(end), ptr(xy), ptr(colours)):
        raise MemoryError("not enough memory for the map")


def colours(L, picture):
    """picture (rows, columns, 4 bytes) with a list of its colours: (the rows of a PNG, a 0 and a byte per pixel each;
    the colours, 4 bytes each), or None: more than 256."""
    h, w = picture.shape[:2]
    out, found = np.empty((h, w + 1), np.uint8), np.empty((256, 4), np.uint8)
    n = L.uf_colours(ptr(picture), w, h, ptr(out), ptr(found))
    return (out, found[:n]) if n else None


def area_c(area, nodata):
    """The C view of an areas.Area (keep it alive)."""
    ob, g = np.ascontiguousarray(area.ob), np.ascontiguousarray(area.g, np.float32)
    if ob.dtype not in (np.int16, np.int32):
        ob = ob.astype(np.int32)
    a = AreaC(ptr(ob), ptr(g), area.lon0, area.lat1, area.dlon, area.dlat, area.glon0, area.glat1, area.gstep,
              *ob.shape, *g.shape, ob.itemsize == 4, nodata, area.base)
    a.keep = (ob, g)
    return a


def area_route(L, area, strip, first, kx, ky, sample, wide, line, nodata):
    """areas.route() for samples in one area, strip (lon, lat) points in a row, sample i from first[i] to
    first[i + 1]; wide, line: the circles, (2, n) offsets in degrees. ((obstacle, ground, line), clipped);
    -1e300 where nothing was read."""
    n = len(first) - 1
    strip, wide, line = (np.ascontiguousarray(v, float) for v in (strip, wide, line))
    first = np.ascontiguousarray(first, np.int32)
    out = [np.empty(n) for _ in range(3)]
    a = area_c(area, nodata)
    clipped = L.uf_area_route(ctypes.byref(a), n, ptr(strip), ptr(first), kx, ky, sample, wide.shape[1], ptr(wide[0]), ptr(wide[1]),
                              line.shape[1], ptr(line[0]), ptr(line[1]), *map(ptr, out))
    return out, bool(clipped)


def outline_rows(L, text, box):
    """outlines.read_rows(): ((rings per outline, points per ring, points), lines read, lines that were not readable)."""
    data = np.frombuffer(text, np.uint8)
    xy, count = np.empty((len(data) // 4 + 2, 2), np.int32), np.zeros(5, np.int64)
    ring, rings = np.empty(len(data) // 8 + 2, np.int32), np.empty(len(data) // 8 + 2, np.int32)
    L.uf_outline_rows(ptr(data), len(data), *box, ptr(xy), ptr(ring), ptr(rings), ptr(count))
    lines, n, nr, points, bad = count.tolist()
    return (rings[:n], ring[:nr], xy[:points]), lines, bad


def outline_make(L, area, shapes, box, part, nodata):
    """outlines.make(): (heights, boxes, sizes, bytes) of all the shapes; size 0: left out. None: a clipped height."""
    rings, ring, xy = (np.ascontiguousarray(v, np.int32) for v in shapes)
    n, a = len(rings), area_c(area, nodata)
    height, size, boxes = np.empty(n, np.int32), np.empty(n, np.int32), np.empty((n, 4), np.int32)
    out = np.empty(32 * n + 4 * len(ring) + 9 * len(xy) + 1, np.uint8)
    used = L.uf_outline_make(ctypes.byref(a), *box, part, n, ptr(rings), ptr(ring), ptr(xy), ptr(height), ptr(boxes), ptr(size), ptr(out))
    if used == -1:
        raise MemoryError("not enough memory for the building outlines")
    return None if used == -2 else (height, boxes, size, out[:used].tobytes())


# --- building files (build_city.py)
def geojson(L, text, listed, last, height, floors, per_floor, most):
    """Features at the start of text (bytes), as many as are whole: see uf_geojson. None: not readable, else
    {"used", "ended", "at", "kind", "h", "rings", "ring", "xy"}."""
    data = np.frombuffer(text, np.uint8)
    most = min(most, len(data) // 2 + 1)
    count, at, kind = np.zeros(4, np.int64), np.empty((most, 2), np.int64), np.empty(most, np.uint8)
    h, rings_, ring = np.empty(most), np.empty(most, np.int32), np.empty(len(data) // 16 + 1, np.int32)
    xy = np.empty((len(data) // 5 + 1, 2))
    names = [(k, len(k)) if k is not None else (None, -1) for k in (v and v.encode() for v in (height, floors))]
    n = L.uf_geojson(ptr(data), len(data), listed, last, *names[0], *names[1], per_floor, most, *map(ptr, (count, at, kind, h, rings_, ring, xy)))
    if n < 0:
        return None
    used, points, nr, ended = count.tolist()
    return {"used": used, "ended": bool(ended), "at": at[:n], "kind": kind[:n], "h": h[:n], "rings": rings_[:n],
            "ring": ring[:nr], "xy": xy[:points]}


def shp(L, file, kind, at, most, use=None):
    """The next records of a .shp file (an array of its bytes) from byte `at` on: (byte after them, rings per
    record, points per ring, points); use: the records whose points are wanted (None: none). None: damaged."""
    count, pos, rings_ = np.zeros(2, np.int64), np.array([at], np.int64), np.empty(most, np.int32)
    ring = xy = keep = None
    room = 0
    if use is not None:   # no more than about 60 MB at a time
        room = int(min(4_000_000, (len(file) - at) // 16 + 1))
        keep = np.ascontiguousarray(use, np.uint8)
        ring, xy = np.empty(room // 3 + 1, np.int32), np.empty((room, 2))
    n = L.uf_shp(ptr(file), len(file), kind, ptr(pos), most, ptr(keep) if keep is not None else None, room, ptr(rings_),
                 ptr(ring) if ring is not None else None, ptr(xy) if xy is not None else None, ptr(count))
    if n < 0 or (n == 0 and at < len(file)):   # an outline of more points than there is room for: not in C
        return None
    points, nr = count.tolist()
    return int(pos[0]), rings_[:n], ring[:nr] if ring is not None else None, xy[:points] if xy is not None else None


def column(L, table, at, width, whole, words):
    """A column of a .dbf file (table: records x bytes): (numbers, kind: 0 empty, 1 a number, 2 pyshp has to read it)."""
    v, kind = np.empty(len(table)), np.empty(len(table), np.uint8)
    L.uf_column(ptr(table) + at, len(table), table.shape[1], width, whole, words, ptr(v), ptr(kind))
    return v, kind


def buildings(L, rings_, ring, xy, square):
    """Buildings (rings per building, points per ring, points in degrees) made ready for the database:
    (boxes, coverage squares, what table b keeps of each). A number instead: that building is not in degrees."""
    n = len(rings_)
    rings_, ring = np.ascontiguousarray(rings_, np.int32), np.ascontiguousarray(ring, np.int32)
    xy = np.ascontiguousarray(xy, float)
    box, cell, size = np.empty((n, 4)), np.empty((n, 4), np.int32), np.empty(n, np.int32)
    out = np.empty(32 * n + 4 * len(ring) + 9 * len(xy) + 1, np.uint8)
    used = L.uf_buildings(n, ptr(rings_), ptr(ring), ptr(xy), square, ptr(box), ptr(cell), ptr(size), ptr(out))
    if used == -1:
        raise MemoryError("not enough memory for the buildings")
    if used < 0:
        return int(-2 - used)
    data, end = out[:used].tobytes(), np.cumsum(size, dtype=np.int64).tolist()
    return box, cell, [data[a:b] for a, b in zip([0] + end[:-1], end)]


def area_rays(L, area, h0, kx, ky, lon, lat, D, steps, bm, offs, sample, nodata):
    """areas.los_bins(): (obstacle, ground) per step, nan where nothing was read."""
    a = area_c(area, nodata)
    Dm = np.maximum(D, 1e-9)
    ux, uy, D, offs = (np.ascontiguousarray(v, float) for v in (
        (lon - h0["lon"]) * kx / Dm, (lat - h0["lat"]) * ky / Dm, D, offs))
    first = np.concatenate(([0], np.cumsum(steps, dtype=np.int64)))
    got = np.empty(first[-1]), np.empty(first[-1])
    clipped = L.uf_area_rays(ctypes.byref(a), len(D), ptr(ux), ptr(uy), ptr(D), ptr(first), h0["lon"], h0["lat"], kx, ky,
                             bm, ptr(offs), len(offs), sample, ptr(got[0]), ptr(got[1]))
    if clipped == 2:
        raise MemoryError("not enough memory for the line of sight")
    return got, bool(clipped)


if __name__ == "__main__":
    if sys.argv[1:2] == ["build"]:
        build(*sys.argv[2:3])
    else:
        print("Fast line of sight:", note() if lib() else f"no, {note()}: numpy is used (same results, slower)")
        sys.exit(0 if lib() else 1)
