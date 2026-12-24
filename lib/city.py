"""Local queries on the city building index (see build_city.py).

Heights in the city data are metres above ground. Coverage per ~250 m cell:
  2 = cell and all neighbours have city data      -> city data alone
  1 = cell has data but a neighbour does not      -> edge: highest of city and fallback
  0 = no city data                                -> fallback (Open Buildings)
"""
import array
import math
import io
import os
import sqlite3
import struct
import threading
import weakref
import zlib
from functools import lru_cache
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

import box_index
import fast
from paths import DATA, WINDOWS

PATH = DATA / "city_buildings.sqlite"
GRID_DEG = 0.00025   # ground grid spacing, about 25 m (the source data is 30 m)
SUSPECT_M = 250   # taller than any real building in the city: probably a data error


class Local:
    """Metres east/north of an origin (good enough over tens of km here)."""
    def __init__(self, lat0, lon0):
        self.lat0, self.lon0 = lat0, lon0
        self.kx = 111320 * math.cos(math.radians(lat0))
        self.ky = 110574

    def xy(self, lon, lat):
        return ((lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky)


class _Holder:
    """Holds one thread's connection. When the thread ends, Python drops its thread-local data,
    this goes with it and the connection is closed (weakref.finalize): the web server starts a
    new thread for every request, and their connections used to stay open until the app ran out
    of files (about 1,000 building look-ups with Linux's usual limit)."""
    __slots__ = ("db", "__weakref__")


class _Rows:
    """The answer to a query, read under the connection's lock (see _Conn)."""
    __slots__ = ("cursor", "lock")

    def __init__(self, cursor, lock):
        self.cursor, self.lock = cursor, lock

    def fetchone(self):
        with self.lock:
            return self.cursor.fetchone()

    def fetchall(self):
        with self.lock:
            return self.cursor.fetchall()

    def __iter__(self):
        while True:
            with self.lock:
                some = self.cursor.fetchmany(2000)
            if not some:
                return
            yield from some


class _Conn:
    """One thread's connection. close() comes from another thread (new building data, an area removed) and
    waits until the query that is running is done: closing a file that is being read crashed Python itself
    (0.586). Later queries get sqlite3.ProgrammingError."""
    __slots__ = ("db", "lock")

    def __init__(self, path):
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.lock = threading.Lock()

    def execute(self, sql, args=()):
        with self.lock:
            return _Rows(self.db.execute(sql, args), self.lock)

    def close(self):
        with self.lock:
            self.db.close()


class City:
    def __init__(self, path=PATH):
        self.path = path
        self.local = threading.local()   # one read-only connection per thread: no waiting
        self._conns = {}                 # the open ones, so close() can release the file
        self._conns_lock = threading.Lock()
        self.closed, self._packed = False, None   # see packed()
        meta = dict(self.conn().execute("SELECT k, v FROM meta"))
        self.source = meta["source"]
        # changes when the data is rebuilt: saved tiles and analysed missions are then redone.
        # build_id is new for every build; data built before it existed keeps its old stamp,
        # so missions already checked still open offline ("buildings": the other importer's count)
        self.stamp = f"{meta.get('built')}-{meta.get('count') or meta.get('buildings') or meta.get('file')}"
        if meta.get("build_id"):
            self.stamp += f"-{meta['build_id']}"
        self.cell = float(meta["cell_deg"])
        self.cover = set(self.conn().execute("SELECT cx, cy FROM cover"))
        self._cov = {}   # coverage() answers by cell
        self.bbox = box_index.bounds(self.conn()) or (None,) * 4
        self.ground = None   # Ground grid, so heights can be shown above sea level

    def conn(self):
        h = getattr(self.local, "holder", None)
        if h is None:
            c = _Conn(self.path)
            h = self.local.holder = _Holder()
            h.db = c
            with self._conns_lock:
                if self.closed:   # its file is being replaced or removed: do not open it again
                    c.close()
                    raise sqlite3.ProgrammingError("this building file was closed")
                self._conns[id(h)] = c
            weakref.finalize(h, City._release, self._conns, self._conns_lock, id(h), c)
        return h.db

    @staticmethod
    def _release(conns, lock, key, c):
        """The thread that used this connection has ended (or close() replaced the thread data)."""
        with lock:
            conns.pop(key, None)
        try:
            c.close()
        except sqlite3.Error:
            pass

    def open_connections(self):
        with self._conns_lock:
            return len(self._conns)

    def close(self):
        """Release the file (Windows cannot replace a file that is open)."""
        with self._conns_lock:
            self.closed = True
            conns = list(self._conns.values())
            self._conns.clear()
        for c in conns:
            try:
                c.close()
            except sqlite3.Error:
                pass
        self.local = threading.local()
        self._packed = None   # and the packed outlines' file

    def rows(self, lon0, lat0, lon1, lat1):
        return self.conn().execute(
                "SELECT b.id, b.h, b.geom FROM idx JOIN b USING(id) "
                "WHERE idx.maxx >= ? AND idx.minx <= ? AND idx.maxy >= ? AND idx.miny <= ?",
                (min(lon0, lon1), max(lon0, lon1), min(lat0, lat1), max(lat0, lat1))).fetchall()

    def coverage(self, lon, lat):
        cx, cy = math.floor(lon / self.cell), math.floor(lat / self.cell)
        c = self._cov.get((cx, cy))   # asked thousands of times per line of sight
        if c is None:
            if (cx, cy) not in self.cover:
                c = 0
            else:
                c = 2 if all((cx + i, cy + j) in self.cover for i in (-1, 0, 1) for j in (-1, 0, 1)) else 1
            self._cov[(cx, cy)] = c
        return c

    def cover_grid(self):
        """coverage() of every cell: (grid, first cell x, y, cell size in degrees)."""
        if getattr(self, "_covgrid", None) is None:
            cells = np.array(sorted(self.cover), dtype=np.int64).reshape(-1, 2)
            grid = np.zeros((0, 0), np.int8)
            x0 = y0 = 0
            if len(cells):
                x0, y0 = cells.min(axis=0) - 1
                w, h = cells.max(axis=0) - (x0, y0) + 2
                has = np.zeros((h, w), bool)
                has[cells[:, 1] - y0, cells[:, 0] - x0] = True
                full = has.copy()   # 2: the cell and its 8 neighbours have data
                for i in (-1, 0, 1):
                    for j in (-1, 0, 1):
                        full[1:-1, 1:-1] &= has[1 + j:h - 1 + j, 1 + i:w - 1 + i]
                full[[0, -1], :] = False
                full[:, [0, -1]] = False
                grid = has.astype(np.int8) + full
            self._covgrid = (np.ascontiguousarray(grid), x0, y0, self.cell)
        return self._covgrid

    def nothing_in(self, w, s, e, n):
        """True: no building touches this box (a building's coverage squares are all those its box touches)."""
        grid, x0, y0, cell = self.cover_grid()
        a, b = math.floor(w / cell) - x0, math.floor(s / cell) - y0
        c, d = math.floor(e / cell) - x0, math.floor(n / cell) - y0
        return not grid[max(b, 0):max(d + 1, 0), max(a, 0):max(c + 1, 0)].any()

    def coverage_many(self, lons, lats):
        """coverage() for many points at once (numpy arrays)."""
        grid, x0, y0, _ = self.cover_grid()
        cx = np.floor(np.asarray(lons) / self.cell).astype(np.int64) - x0
        cy = np.floor(np.asarray(lats) / self.cell).astype(np.int64) - y0
        inside = (cx >= 0) & (cy >= 0) & (cx < grid.shape[1]) & (cy < grid.shape[0])
        out = np.zeros(len(cx), np.int8)
        out[inside] = grid[cy[inside], cx[inside]]
        return out

    def boxes(self, lon0, lat0, lon1, lat1):
        """Bounding boxes only (fast): [(minx, maxx, miny, maxy, h)]."""
        return self.conn().execute(
                "SELECT minx, maxx, miny, maxy, b.h FROM idx JOIN b USING(id) "
                "WHERE idx.maxx >= ? AND idx.minx <= ? AND idx.maxy >= ? AND idx.miny <= ? "
                "ORDER BY b.h", (lon0, lon1, lat0, lat1)).fetchall()

    def buildings(self, lon0, lat0, lon1, lat1, local, cache=None):
        """{id: (polygon in local metres, height above ground)} touching a lon/lat box.
        cache: {id: (polygon, h)} already decoded in the same local frame (reused)."""
        hits = self.conn().execute(
            "SELECT id FROM idx WHERE maxx >= ? AND minx <= ? AND maxy >= ? AND miny <= ?",
            (min(lon0, lon1), max(lon0, lon1), min(lat0, lat1), max(lat0, lat1))).fetchall()
        return self.decode([bid for bid, in hits], local, cache)

    def decode(self, hits, local, cache=None):
        """buildings() for the database ids `hits`."""
        db = self.conn()
        out, todo = {}, []
        for bid in hits:
            if cache is not None and bid in cache:
                out[bid] = cache[bid]
            else:
                todo.append(bid)
        edges = packed(self) if todo else None
        if edges:   # nearly all of them: plain outlines, ready in memory
            made, todo = edges.polygons(todo, local)
            out.update(made)
            if cache is not None:
                cache.update(made)
        for k in range(0, len(todo), 2000):   # decode only what is new, in batches
            ids = todo[k:k + 2000]
            q = "SELECT id, h, geom FROM b WHERE id IN (%s)" % ",".join("?" * len(ids))
            single, multi = [], []
            for bid, h, blob in db.execute(q, ids):
                a = np.frombuffer(zlib.decompress(blob), dtype=np.int32)
                nparts = int(a[0])
                xy = a[1 + nparts:].reshape(-1, 2) / 1e7
                xy = np.column_stack(((xy[:, 0] - local.lon0) * local.kx, (xy[:, 1] - local.lat0) * local.ky))
                if nparts == 1:
                    if len(xy) >= 3:
                        single.append((bid, h, xy))
                else:
                    starts = list(a[1:1 + nparts]) + [len(xy)]
                    multi.append((bid, h, [xy[s0:e0] for s0, e0 in zip(starts, starts[1:]) if e0 - s0 >= 3]))
            if single:
                polys = shapely.polygons([shapely.linearrings(xy) for _, _, xy in single])
                bad = ~shapely.is_valid(polys)
                if bad.any():   # repair only the few invalid outlines
                    polys[bad] = shapely.buffer(polys[bad], 0)
                for (bid, h, _), poly in zip(single, polys):
                    out[bid] = (poly, h)
            for bid, h, rings in multi:   # holes are ignored: any part of the footprint counts
                parts = [Polygon(r).buffer(0) for r in rings]
                if parts:
                    out[bid] = (parts[0] if len(parts) == 1 else unary_union(parts), h)
            if cache is not None:
                for bid in ids:
                    if bid in out:
                        cache[bid] = out[bid]
        return out

    def strip_max(self, strip, half_w):
        """Tallest building (m above ground) within half_w metres of a lon/lat polyline.
        Returns (height or 0.0, suspect height or None)."""
        lat0 = strip[0][1]
        local = Local(lat0, strip[0][0])
        line = LineString([local.xy(*c) for c in strip]) if len(strip) > 1 else None
        pad_lon, pad_lat = half_w / local.kx, half_w / local.ky
        lons, lats = [c[0] for c in strip], [c[1] for c in strip]
        found = self.buildings(min(lons) - pad_lon, min(lats) - pad_lat,
                               max(lons) + pad_lon, max(lats) + pad_lat, local)
        area = line.buffer(half_w) if line else LineString([(0, 0), (0, 0.01)]).buffer(half_w)
        best, suspect = 0.0, None
        for poly, h in found.values():
            if poly.intersects(area):
                if h > SUSPECT_M:
                    suspect = max(suspect or 0, h)
                best = max(best, h)
        return best, suspect

    def strip_max_many(self, strips, half_w, piece_m=200):
        """strip_max() for many strips at once (a route check's samples, in order): the same
        heights and suspects. strip_max() read and decoded the buildings again for every 2 m
        sample (the same building up to ~20 times) and tested them one by one: on a long route
        that took minutes. Here consecutive strips are taken in pieces of about piece_m metres:
        the buildings of a piece are read once, in one local frame like strip_max() (a few
        hundred metres: no measurable difference), and all its strips are tested in one go.
        Returns (heights, suspects): lists, 0.0 / None where nothing is found."""
        n = len(strips)
        best, susp = np.zeros(n), np.zeros(n)
        i = 0
        while i < n:
            first = strips[i][0]
            local = Local(first[1], first[0])
            j = i + 1   # the piece: strips whose first point is within piece_m of this one
            while j < n and math.hypot(*local.xy(*strips[j][0])) <= piece_m:
                j += 1
            lons = [c[0] for s in strips[i:j] for c in s]
            lats = [c[1] for s in strips[i:j] for c in s]
            pad_lon, pad_lat = half_w / local.kx, half_w / local.ky
            found = self.buildings(min(lons) - pad_lon, min(lats) - pad_lat,
                                   max(lons) + pad_lon, max(lats) + pad_lat, local)
            if found:
                polys = [p for p, _ in found.values()]
                hs = np.array([h for _, h in found.values()], float)
                lines = []
                for s in strips[i:j]:
                    xy = [local.xy(*c) for c in s]
                    if len(xy) == 1:   # as strip_max(): a 1 cm line at the point
                        xy = [xy[0], (xy[0][0], xy[0][1] + 0.01)]
                    lines.append(LineString(xy))
                # the same buffer as strip_max() (shapely's method default: 16 segments per quarter)
                areas = shapely.buffer(np.array(lines, dtype=object), half_w, quad_segs=16)
                si, bi = shapely.STRtree(polys).query(areas, predicate="intersects")
                np.maximum.at(best, i + si, np.maximum(hs[bi], 0.0))
                big = hs[bi] > SUSPECT_M
                if big.any():
                    np.maximum.at(susp, i + si[big], hs[bi][big])
            i = j
        return ([float(h) for h in best],
                [float(s) if s > 0 else None for s in susp])

    def line_profile(self, a, b, half_w=1.0, chunk_m=150):
        """Buildings within half_w metres of the straight line a -> b (exact footprint cut):
        [(d_from, d_to, height above ground)] in metres from a."""
        local = Local(a["lat"], a["lon"])
        bx, by = local.xy(b["lon"], b["lat"])
        length = math.hypot(bx, by)
        if length < 0.01:
            return []
        ux, uy = bx / length, by / length
        L = fast.lib()
        out = []
        if L:   # the plain cases, nearly all, in C; the others below
            import rays
            rows, ask = fast.line_cuts(L, rays.edges_for(self), a, b, half_w)
            out = list(map(tuple, rows.tolist()))
            found = self.decode(ask, local)
        else:
            n = max(1, math.ceil(length / chunk_m))
            pad_lon, pad_lat = (half_w + 1) / local.kx, (half_w + 1) / local.ky
            found = {}
            for k in range(n):
                f0, f1 = k / n, (k + 1) / n
                lo = [a["lon"] + (b["lon"] - a["lon"]) * f for f in (f0, f1)]
                la = [a["lat"] + (b["lat"] - a["lat"]) * f for f in (f0, f1)]
                found.update(self.buildings(min(lo) - pad_lon, min(la) - pad_lat,
                                            max(lo) + pad_lon, max(la) + pad_lat, local))
        strip = LineString([(0, 0), (bx, by)]).buffer(half_w) if found else None   # round ends: no gap at turns
        for poly, h in found.values():
            part = poly.intersection(strip)
            for g in getattr(part, "geoms", [part]):
                if g.is_empty or not hasattr(g, "exterior"):
                    continue
                ds = [x * ux + y * uy for x, y in g.exterior.coords]
                out.append((max(0.0, min(ds)), min(length, max(ds)), h))
        return sorted(out)

    def area(self, home, lons, lats, half_w):
        """Every building near the rays from home to the given points, decoded once in home's
        frame, with a search tree: (polygons, heights, tree). One database read for all rays,
        not one per 150 m of every ray (most of the time on slow notebooks)."""
        import numpy as np
        import shapely
        local = Local(home["lat"], home["lon"])
        lons, lats = list(lons) + [home["lon"]], list(lats) + [home["lat"]]
        pad_lon, pad_lat = (half_w + 1) / local.kx, (half_w + 1) / local.ky
        found = self.buildings(min(lons) - pad_lon, min(lats) - pad_lat,
                               max(lons) + pad_lon, max(lats) + pad_lat, local)
        polys = np.array([v[0] for v in found.values()], dtype=object)
        hs = np.array([v[1] for v in found.values()], dtype=float)
        return polys, hs, shapely.STRtree(polys)

    def ray_profile(self, home, target, half_w, area=None):
        """Buildings along home -> target: (starts, ends, heights) as arrays, in metres from home
        along the ray and m above ground, plus the suspect height (or None).
        area: from area(), shared by all rays from the same home."""
        import numpy as np
        import shapely
        local = Local(home["lat"], home["lon"])
        tx, ty = local.xy(target["lon"], target["lat"])
        dist = math.hypot(tx, ty)
        none = (np.zeros(0), np.zeros(0), np.zeros(0)), None
        if dist < 1:
            return none
        if area is None:
            area = self.area(home, [target["lon"]], [target["lat"]], half_w)
        polys, hs, tree = area
        # candidates: small boxes along the ray (one box around a long diagonal strip would
        # hold far too many buildings); the rectangle clip below is the exact test
        n = max(1, math.ceil(dist / 40))
        f = np.arange(n + 1) / n
        xs, ys = tx * f, ty * f
        boxes = shapely.box(np.minimum(xs[:-1], xs[1:]) - half_w, np.minimum(ys[:-1], ys[1:]) - half_w,
                            np.maximum(xs[:-1], xs[1:]) + half_w, np.maximum(ys[:-1], ys[1:]) + half_w)
        idx = np.unique(tree.query(boxes)[1])
        if not len(idx):
            return none
        # turn the buildings so the ray lies along x: the strip is then the rectangle
        # 0..dist x -half_w..half_w, and a rectangle clip is much faster than a general cut
        ux, uy = tx / dist, ty / dist
        turned = shapely.transform(polys[idx], lambda xy: np.column_stack(
            (xy[:, 0] * ux + xy[:, 1] * uy, xy[:, 1] * ux - xy[:, 0] * uy)))
        cut = shapely.clip_by_rect(turned, 0.0, -half_w, dist, half_w)
        ok = shapely.area(cut) > 0                     # touching the edge only: not in the way
        box = shapely.bounds(cut[ok])
        h = hs[idx][ok]
        big = h[h > SUSPECT_M]
        return (np.maximum(box[:, 0], 0.0), np.minimum(box[:, 2], dist), h), \
            (float(big.max()) if len(big) else None)


# ------------------------------------------------------------- map overlay
PALETTE = ["000000", "0000FF", "00FFFF", "FFFF00", "FF0000"]   # as the original script
H_MAX = 150
MIN_ZOOM = 13      # drawn from the buildings from here on; further out from these tiles (low_tile())


def colour(h):
    pal = PALETTE
    f = max(0.0, min(1.0, h / H_MAX)) * (len(pal) - 1)
    i = min(int(f), len(pal) - 2)
    t = f - i
    a, b = (tuple(int(p[k:k + 2], 16) for k in (0, 2, 4)) for p in pal[i:i + 2])
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def rings(blob):
    a = array.array("i")
    a.frombytes(zlib.decompress(blob))
    n = a[0]
    starts = list(a[1:1 + n]) + [(len(a) - 1 - n) // 2]
    xy = a[1 + n:]
    return [[(xy[2 * k] / 1e7, xy[2 * k + 1] / 1e7) for k in range(s, e)]
            for s, e in zip(starts, starts[1:])]


def tile_bounds(z, x, y):
    n = 2 ** z
    def lat(t):
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * t / n))))
    return x / n * 360 - 180, lat(y + 1), (x + 1) / n * 360 - 180, lat(y)


class Rows:
    """The buildings whose index box touches a map square, out of the database: h, ids, box (their boxes in the
    index) and geom (the outline of the ones `big` says, the others are not read)."""
    def __init__(self, city, bounds, all_big, dx, dy):
        lon0, lat0, lon1, lat1 = bounds
        rows = city.conn().execute(
            "SELECT b.h, b.id, idx.minx, idx.maxx, idx.miny, idx.maxy, "
            "CASE WHEN ? OR idx.maxx - idx.minx >= ? OR idx.maxy - idx.miny >= ? THEN b.geom END "
            "FROM idx JOIN b USING(id) "
            "WHERE idx.maxx >= ? AND idx.minx <= ? AND idx.maxy >= ? AND idx.miny <= ?",
            (all_big, dx, dy, lon0, lon1, lat0, lat1)).fetchall()
        h, ids, x0, x1, y0, y1, self.geom = zip(*rows) if rows else [()] * 7
        self.h, self.ids, self.box = np.array(h, float), np.array(ids, np.int64), np.array((x0, x1, y0, y1), float)
        self.big = np.fromiter((g is not None for g in self.geom), bool, len(rows))

    def outlines(self, which):
        """(points in 1e-7 degrees, where each ring starts, and ends, whose it is: place in `which`)"""
        raw = [zlib.decompress(self.geom[i]) for i in which.tolist()]
        a = np.frombuffer(b"".join(raw), np.int32)
        size = np.fromiter(map(len, raw), np.intp, len(raw)) // 4
        first = np.cumsum(size) - size
        rings = a[first]
        one = np.flatnonzero(rings == 1)
        start, end, owner = [first[one] + 2], [(first + size)[one]], [one]
        for i in np.flatnonzero(rings > 1).tolist():
            at = first[i] + 1 + rings[i]
            s = at + 2 * a[first[i] + 1:at]
            start.append(s); end.append(np.append(s[1:], first[i] + size[i])); owner.append(np.full(len(s), i))
        start, end, owner = map(np.concatenate, (start, end, owner))
        order = np.lexsort((start, owner))
        # the points are pairs, but a building's header can be odd: every ring is moved to an even place
        start, n = start[order], (end - start)[order]
        to = np.cumsum(n) - n
        return a[np.arange(n.sum()) + np.repeat(start - to, n)].reshape(-1, 2), to // 2, (to + n) // 2, owner[order]


class Packed(Rows):
    """The same from the packed outlines (rays.Edges): nothing to unpack."""
    def __init__(self, edges, bounds, all_big, dx, dy):
        lon0, lat0, lon1, lat1 = bounds
        self.edges, self.at = edges, edges.touching(lon0, lon1, lat0, lat1)
        self.h, self.ids, self.box = edges.h[self.at], edges.ids[self.at], edges.seen[self.at].T.astype(float)
        x0, x1, y0, y1 = self.box
        self.big = np.full(len(self.h), True) if all_big else (x1 - x0 >= dx) | (y1 - y0 >= dy)

    def outlines(self, which):
        e, b = self.edges, self.at[which]
        if L := fast.lib():
            return fast.rings(L, e, b)
        first, n = e.bstart[b].astype(np.intp), (e.bstart[b + 1] - e.bstart[b]).astype(np.intp)
        to = np.cumsum(n)
        v = np.arange(n.sum()) + np.repeat(first - to + n, n)
        end = np.flatnonzero(e.last[v]) + 1
        start = np.concatenate(([0], end[:-1]))[:len(end)]
        owner = np.searchsorted(to, start, "right")
        # each ring with its first point again at the end, as the database has them (Pillow draws it a little
        # differently without)
        v = np.insert(v, end, v[start])
        k = np.arange(len(end))
        return e.xy[v], start + k, end + k + 1, owner


def packed(city):
    """The packed outlines of this data, once the line of sight has made them (rays.edges_for()); or None."""
    e = city._packed
    if e is None and not city.closed:
        try:
            import rays
            e = rays._cache["edges"] if rays._cache["stamp"] == city.stamp else rays.load(city.stamp, mapped=True)
        except Exception:   # being written, damaged: the database has it all
            e = None
        if not city.closed:
            city._packed = e
    return e


@lru_cache(maxsize=1)
def flat_ok():
    """Does this Pillow take a polygon as an array of float32 (much faster than a list)?"""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (8, 8))
    try:
        ImageDraw.Draw(img).polygon(np.array([1, 1, 5, 1, 5, 5, 1, 5], np.float32), fill=255)
    except Exception:
        return False
    return np.asarray(img)[..., 0].sum() == 25 * 255


@lru_cache(maxsize=1024)
def tile_png(city, z, x, y, hide=None):
    """256 px transparent PNG with city buildings coloured by roof height, drawn with their
    real outlines at every zoom (bounding boxes made diagonal blocks look like one big block).
    hide: the buildings left out (outlines.Hidden: building outlines under the city data)."""
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    if z >= MIN_ZOOM:
        n = 2 ** z * 256
        ox, oy = x * 256, y * 256
        outline = (0, 0, 0, 90) if z >= 17 else None
        bounds = tile_bounds(z, x, y)
        # buildings smaller than a pixel (zoomed out: most of them) are one pixel each, placed
        # from the index box: their outline is not read or unpacked
        kx = n / 360
        ky = kx / math.cos(math.radians((bounds[1] + bounds[3]) / 2))   # Mercator pixels per degree of latitude
        edges = packed(city)
        here = Packed(edges, bounds, z >= 16, 1 / kx, 1 / ky) if edges else Rows(city, bounds, z >= 16, 1 / kx, 1 / ky)
        if len(here.h):
            def pixels(lon, lat):
                sn = np.sin(np.radians(lat))
                return ((lon + 180) / 360 * n - ox).astype(int), ((0.5 - np.log((1 + sn) / (1 - sn)) / (4 * math.pi)) * n - oy).astype(int)
            x0, x1, y0, y1 = here.box
            clon, clat = (x0 + x1) / 2, (y0 + y1) / 2
            tops = here.h + ground_many(city, clon, clat)
            rgba = colour_lut()[np.clip((tops / H_MAX * (LUT_N - 1)).round().astype(int), 0, LUT_N - 1)]
            order = np.lexsort((here.ids, tops))                         # low roofs first, high on top
            if hide is not None:
                order = order[~hide.has(here.ids[order])]
            canvas = np.zeros((256, 256, 4), np.uint8)
            t = order[~here.big[order]]
            cx, cy = pixels(clon[t], clat[t])
            inside = (cx >= 0) & (cx < 256) & (cy >= 0) & (cy < 256)
            canvas[cy[inside], cx[inside]] = rgba[t[inside]]
            t = order[here.big[order]]                                   # the rest: real outlines
            if len(t):
                ll, start, end, owner = here.outlines(t)
                # whole pixels, as Pillow takes them
                xy = np.column_stack(pixels(ll[:, 0] / 1e7, ll[:, 1] / 1e7))
                fills = np.ascontiguousarray(rgba[t]).view("<u4")[:, 0][owner]
                L = None if outline else fast.lib()
                if L:                                                    # thousands of them: in C, the same pixels
                    ok = end - start >= 3
                    fast.fill(L, canvas, xy, start[ok], end[ok], fills[ok])
                    t = t[:0]
            img = Image.fromarray(canvas, "RGBA")
            if len(t):
                xy = xy.astype(np.float32).ravel()
                polygon, flat = ImageDraw.Draw(img).polygon, flat_ok()
                for s, e, c in zip((2 * start).tolist(), (2 * end).tolist(), fills.tolist()):
                    if e - s >= 6:
                        polygon(xy[s:e] if flat else xy[s:e].tolist(), fill=c, outline=outline)
    return png_of(img)


def png_of(img):
    """A map square as PNG bytes. Pillow looks for the best filter of every line, which takes longer than all the rest
    and makes squares of few colours larger: without it, a third of the time. With a list of its colours (nearly all
    squares have less than 256; 0.603) half of that again, and the browser has it on the screen sooner."""
    w, h = img.size
    a = np.ascontiguousarray(img)
    few = fast.colours(L, a) if a.shape == (h, w, 4) and (L := fast.lib()) else None
    if few:
        rows, seen = few
        head = [(b"PLTE", seen[:, :3].tobytes()), (b"tRNS", seen[:, 3].tobytes())]
    else:
        rows = np.zeros((h, 1 + 4 * w), np.uint8)   # 0 in front of every line: no filter
        rows[:, 1:] = a.reshape(h, 4 * w)
        head = []
    out = b"\x89PNG\r\n\x1a\n"
    for kind, data in ((b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 3 if few else 6, 0, 0, 0)), *head,
                       (b"IDAT", zlib.compress(rows, 2)), (b"IEND", b"")):
        out += struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return out


LUT_N = 1024


@lru_cache(maxsize=1)
def colour_lut():
    """colour() for LUT_N heights from 0 to H_MAX, as RGBA rows (alpha 235)."""
    return np.array([colour(H_MAX * i / (LUT_N - 1)) + (235,) for i in range(LUT_N)], np.uint8)


def ground_many(city, lons, lats):
    """Ground above sea level at many points at once (0 where unknown)."""
    g = city.ground
    if not g:
        return np.zeros(len(lons))
    r = ((g.lat1 - lats) / g.step).astype(int)
    c = ((lons - g.lon0) / g.step).astype(int)
    ok = (r >= 0) & (r < g.grid.shape[0]) & (c >= 0) & (c < g.grid.shape[1])
    out = np.zeros(len(lons))
    out[ok] = g.grid[r[ok], c[ok]]
    return np.nan_to_num(out)


def roof(city, h, lon, lat):
    """Roof above sea level; building height alone if the ground is unknown."""
    g = city.ground.at(lon, lat) if city.ground else None
    return h + g if g is not None else h


NEAR_MAX_M = 3.0


def building_at(city, lon, lat, near=0.0, hide=None):
    """The roof the map shows at this point: {"h": building height above ground, "ground" (at the
    point), "asl": roof above sea level}. h and asl None = no building.
    As tile_png() draws it: a building stands on the ground at its centre, the highest roof is on top.
    near (m, at most NEAR_MAX_M): a building this close counts too. One pixel of the map: thin
    structures (masts as slices of a few cm) are drawn a pixel wide. Never more than what is seen: a
    wider circle gave the edge of a roof the height of the higher part next to it (0.583).
    hide: buildings the map leaves out (as in tile_png())."""
    from shapely.geometry import Point
    near = max(0.0, min(NEAR_MAX_M, near))
    local = Local(lat, lon)
    pad_lon, pad_lat = (near + 0.01) / local.kx, (near + 0.01) / local.ky
    centre = {i: ((x0 + x1) / 2, (y0 + y1) / 2) for i, x0, x1, y0, y1 in city.conn().execute(
        "SELECT id, minx, maxx, miny, maxy FROM idx WHERE maxx >= ? AND minx <= ? AND maxy >= ? AND miny <= ?",
        (lon - pad_lon, lon + pad_lon, lat - pad_lat, lat + pad_lat))}
    if hide is not None and centre:
        ids = list(centre)
        centre = {i: centre[i] for i, out in zip(ids, hide.has(ids).tolist()) if not out}
    here, best = Point(0, 0), None
    for bid, (poly, h) in city.decode(list(centre), local).items():
        if poly.distance(here) <= near:
            g = city.ground.at(*centre[bid]) if city.ground else None
            top = (h + (g or 0), h, g)
            if best is None or top[0] > best[0]:
                best = top
    _, h, g = best or (None, None, None)
    return {"h": h, "ground": city.ground.at(lon, lat) if city.ground else None,
            "asl": h + g if g is not None else None}


# ------------------------------------------------------- one building out of its parts
# The data holds roof parts (a tower can be 15 of them), and in a closed block every part touches the
# next building. One building, for the radio obstacle list: the highest part near a point, and the parts
# that hang together with it, at least half as high and within SHAPE_M of it.
TOUCH_M, SHAPE_M = 0.5, 30.0   # parts this close touch; how far a building reaches from its highest part
MARK_M = 17.0   # a mark is on a ray, its building up to 15 m beside it (los_half_w) and one step (5 m) along it


class Shapes:
    """The building a point stands on: {"top", "parts", "at", "outline"} (see building_shapes())."""
    KEEP, AREA_DEG = 5000, 0.002   # shapes kept; square of seeds(), about 200 m

    def __init__(self, city):
        self.city, self.of = city, {}

    def seeds(self, points):
        """Per mark of a ray (lat, lon, height above sea level) the part it comes from: within MARK_M, the roof
        nearest to the mark's height. None: nothing there explains that height (no data, terrain, or
        a building only Open Buildings knows). The marks of one square (AREA_DEG) are looked up together."""
        out, squares = [None] * len(points), {}
        for k, (lat, lon, _) in enumerate(points):
            squares.setdefault((math.floor(lat / self.AREA_DEG), math.floor(lon / self.AREA_DEG)), []).append(k)
        for marks in squares.values():
            lat, lon, asl = np.array([points[k] for k in marks], float).T
            local = Local((lat.min() + lat.max()) / 2, (lon.min() + lon.max()) / 2)
            dx, dy = MARK_M / local.kx, MARK_M / local.ky
            near = self.city.buildings(lon.min() - dx, lat.min() - dy, lon.max() + dx, lat.max() + dy, local)
            if not near:
                continue
            ids, polys = list(near), np.array([p for p, _ in near.values()], object)
            here = shapely.points((lon - local.lon0) * local.kx, (lat - local.lat0) * local.ky)
            m, b = shapely.STRtree(polys).query(here, predicate="dwithin", distance=MARK_M)
            best = {}
            ground = [(self.city.ground.at(x, y) if self.city.ground else None) or 0.0 for x, y in zip(lon.tolist(), lat.tolist())]
            for i, j, d in zip(m.tolist(), b.tolist(), shapely.distance(here[m], polys[b]).tolist()):
                h, g = near[ids[j]][1], ground[i]
                if h < (asl[i] - g) / 2:
                    continue
                key = (round(abs(h + g - asl[i])), d, ids[j])
                if i not in best or key < best[i]:
                    best[i] = key
            for i, key in best.items():
                out[marks[i]] = key[2]
        return out

    def shape(self, seed):
        s = self.of.get(seed)
        if s is None:
            s = self.find(seed)
            if len(self.of) >= self.KEEP:
                self.of.clear()
            self.of[seed] = s
        return s

    def find(self, seed):
        x0, x1, y0, y1 = self.city.conn().execute("SELECT minx, maxx, miny, maxy FROM idx WHERE id = ?", (seed,)).fetchone()
        local = Local((y0 + y1) / 2, (x0 + x1) / 2)
        far = 2 * SHAPE_M + 2
        parts = self.city.buildings(x0 - far / local.kx, y0 - far / local.ky, x1 + far / local.kx, y1 + far / local.ky, local)
        ids = np.array(sorted(parts))
        polys = np.array([parts[i][0] for i in ids], object)
        h = np.array([parts[i][1] for i in ids], float)
        s = int(np.searchsorted(ids, seed))

        def grow(start, low, below):   # what hangs together with `start`, and is near it
            free = (h >= low) & (h < below) & (shapely.distance(polys, polys[start]) <= SHAPE_M)
            free[start] = False
            found, todo = [start], [start]
            while todo:
                left = np.flatnonzero(free)
                near = left[shapely.distance(polys[left], polys[todo.pop()]) <= TOUCH_M]
                free[near] = False
                found += near.tolist()
                todo += near.tolist()
            return found

        below = np.inf
        while True:
            top = max(grow(s, h[s] / 2, below), key=lambda k: (h[k], -k))
            if h[s] >= h[top] / 2:
                break
            below = h[top] / 2   # a low building (or its base) next to a tower: not the tower
        found = sorted({s, *grow(top, h[top] / 2, below)})
        whole = shapely.buffer(shapely.union_all(shapely.buffer(polys[found], TOUCH_M / 2, join_style="mitre")),
                               -TOUCH_M / 2, join_style="mitre")
        pieces = [p for p in shapely.get_parts(shapely.simplify(whole, 0.3)) if p.geom_type == "Polygon" and not p.is_empty]
        if not pieces:
            pieces = [shapely.convex_hull(whole)]
        big = max(pieces, key=lambda p: p.area)
        mid = big.centroid if big.contains(big.centroid) else big.representative_point()

        def ll(x, y):
            return [round(local.lat0 + y / local.ky, 7), round(local.lon0 + x / local.kx, 7)]
        return {"top": int(ids[top]), "parts": [int(ids[k]) for k in found], "at": ll(mid.x, mid.y),
                "outline": [[ll(x, y) for x, y in p.exterior.coords[:-1]] for p in pieces]}


def building_shapes(city, points):
    """The buildings under the marks of the radio obstacle list: points [(lat, lon, height above sea
    level)] -> {"points": [[part, number in shapes] or None, ...], "shapes": [...]}. Only for showing
    which marks are one building: no check uses it."""
    if getattr(city, "_shapes", None) is None:
        city._shapes = Shapes(city)
    known, out, shapes, number = city._shapes, [], [], {}
    for seed in known.seeds(points):
        if seed is None:
            out.append(None)
            continue
        s = known.shape(seed)
        key = tuple(s["parts"])   # the seed is always one of them
        if key not in number:
            number[key] = len(shapes)
            shapes.append(s)
        out.append([int(seed), number[key]])
    return {"points": out, "shapes": shapes}


# ------------------------------------------------------- ground (sea level)
class Ground:
    """Ground height above sea level on a regular grid over the city."""
    def __init__(self, grid, lon0, lat1, step):
        self.grid, self.lon0, self.lat1, self.step = grid, lon0, lat1, step

    def at(self, lon, lat):
        r = int((self.lat1 - lat) / self.step)
        c = int((lon - self.lon0) / self.step)
        if 0 <= r < self.grid.shape[0] and 0 <= c < self.grid.shape[1]:
            v = float(self.grid[r, c])
            return v if v == v else None   # NaN = no data
        return None

    def grid32(self):
        """The grid as fast.py needs it: float32 (as it is downloaded), row after row."""
        if getattr(self, "_grid32", None) is None:
            self._grid32 = np.ascontiguousarray(self.grid, np.float32)
        return self._grid32

    def save(self, path):
        import numpy as np
        np.savez_compressed(path, grid=self.grid, meta=np.array([self.lon0, self.lat1, self.step]))

    @classmethod
    def load(cls, path):
        import numpy as np
        d = np.load(path)
        lon0, lat1, step = d["meta"]
        return cls(d["grid"], float(lon0), float(lat1), float(step))


def ground_path(name):
    return DATA / f"city_ground_{name}.npz"


def fetch_ground(city, image, name):
    """Download the ground grid for the city once from Earth Engine, keep it on disk."""
    import ee
    import numpy as np
    pad = 0.005
    x0, y0, x1, y1 = city.bbox
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    w, h = math.ceil((x1 - x0) / GRID_DEG), math.ceil((y1 - y0) / GRID_DEG)
    arr = ee.data.computePixels({
        "expression": image.rename("ground").toFloat(),
        "fileFormat": "NUMPY_NDARRAY",
        "grid": {"dimensions": {"width": w, "height": h},
                 "affineTransform": {"scaleX": GRID_DEG, "shearX": 0, "translateX": x0,
                                     "shearY": 0, "scaleY": -GRID_DEG, "translateY": y1},
                 "crsCode": "EPSG:4326"}})
    grid = np.asarray(arr["ground"], dtype="float32")
    if grid.shape != (h, w):
        raise ValueError(f"unexpected ground grid shape {grid.shape}")
    g = Ground(grid, x0, y1, GRID_DEG)
    g.save(ground_path(name))
    return g


def fake_ground(city):
    """Made-up ground for testing without Earth Engine: 5 m in the south, +1 m per km north."""
    import numpy as np
    x0, y0, x1, y1 = city.bbox
    w, h = math.ceil((x1 - x0) / GRID_DEG), math.ceil((y1 - y0) / GRID_DEG)
    km_from_south = (h - np.arange(h, dtype="float32")) * GRID_DEG * 110.574
    return Ground(np.repeat((5 + km_from_south)[:, None], w, axis=1), x0, y1, GRID_DEG)


# --------------------------------------------- tile rendering in worker processes
TILE_VERSION = 2      # bump when the drawing changes, so old saved tiles are not reused
LOW_ZOOMS = (12, 11, 10, 9, 8)     # kept ready too: made from zoom 13, in this order
PRE_ZOOMS = (13, *LOW_ZOOMS, 14, 15, 16)   # drawn ahead of time once the ground heights exist (z16: ~1500 tiles, ~1 min)
_worker = {}


def tile_dir(key):
    """Saved tiles: one folder per drawing version, ground source and building data (app.tile_key)."""
    return DATA / "city_tiles" / key


def prune_tiles(keep):
    """Remove saved tiles of older drawings or data: they are never shown again."""
    import shutil
    root = DATA / "city_tiles"
    for d in (root.iterdir() if root.is_dir() else []):
        if d.is_dir() and d.name != keep:
            shutil.rmtree(d, ignore_errors=True)


def ground_covers(g, bbox):
    """Does the ground grid g cover the building data's area?"""
    x0, y0, x1, y1 = bbox
    rows, cols = g.grid.shape
    return g.lon0 <= x0 and g.lon0 + cols * g.step >= x1 and g.lat1 >= y1 and g.lat1 - rows * g.step <= y0


def end_with_app():
    """In a process the app started: end when the app is gone, however it ended (closed, crashed, killed). A worker
    waits for its next square for ever otherwise, unseen (0.602: they stayed after each run)."""
    import multiprocessing
    import threading
    app = multiprocessing.parent_process()
    if app:
        threading.Thread(target=lambda: (app.join(), os._exit(0)), daemon=True).start()


def worker_init():
    import signal
    signal.signal(signal.SIGINT, signal.SIG_IGN)   # Ctrl+C is handled by the app, which stops us
    end_with_app()


def lower_priority():
    worker_init()
    if WINDOWS:   # background pre-drawing must not slow the page
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)   # BELOW_NORMAL_PRIORITY_CLASS
    else:
        os.nice(10)


def warm():
    return True


def render_tile(z, x, y, ground_file, fake, stamp=None):
    """Runs in a worker process: its own database connection and ground grid.
    stamp changes when the building data is rebuilt, so the worker opens the new file."""
    key = (ground_file, fake, stamp)
    if _worker.get("key") != key:
        if _worker.get("city"):
            _worker["city"].close()
        c = City()
        if fake:
            c.ground = fake_ground(c)
        elif ground_file and Path(ground_file).exists():
            c.ground = Ground.load(ground_file)
        _worker.update(key=key, city=c)
    return tile_png.__wrapped__(_worker["city"], z, x, y)


def smaller(parts):
    """A tile out of the four of the next zoom: [top left, top right, bottom left, bottom right], PNG
    bytes or None (nothing there). Below MIN_ZOOM: buildings are smaller than a pixel there, and reading
    all of them for every tile would take long. Each pixel is the mean of four, so streets still show."""
    from PIL import Image
    big = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    for k, png in enumerate(parts):
        if png:
            big.paste(Image.open(io.BytesIO(png)).convert("RGBA"), (256 * (k % 2), 256 * (k // 2)))
    # RGBa: colours weighted with how much is there (an empty pixel is black and must not darken the others)
    out = big.convert("RGBa").resize((256, 256), Image.Resampling.BOX).convert("RGBA")
    return png_of(out)


def low_tile(box, z, x, y, get):
    """A tile below MIN_ZOOM from the ones of the next zoom, get(z, x, y) -> PNG bytes; only those that
    touch the data's box (west, south, east, north) are asked for."""
    parts = []
    for k in range(4):
        xx, yy = 2 * x + k % 2, 2 * y + k // 2
        w, s, e, n = tile_bounds(z + 1, xx, yy)
        parts.append(get(z + 1, xx, yy) if w <= box[2] and e >= box[0] and s <= box[3] and n >= box[1] else None)
    return smaller(parts)


def tiles_covering(city, zooms=PRE_ZOOMS):
    """Every tile with city data at the given zooms."""
    x0, y0, x1, y1 = getattr(city, "bbox", city)
    for z in zooms:
        n = 2 ** z
        def tx(lon):
            return int((lon + 180) / 360 * n)
        def ty(lat):
            s = math.sin(math.radians(lat))
            return int((0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n)
        for x in range(tx(x0), tx(x1) + 1):
            for y in range(ty(y1), ty(y0) + 1):
                yield z, x, y
