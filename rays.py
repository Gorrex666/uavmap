"""City buildings along line-of-sight rays, for all rays at once (0.5).

For every ray from home to a route point and a strip of half width w around it, the buildings
that overlap the strip, as (start, end along the ray in metres from home, height above ground).
Same answer as City.ray_profile() (shapely), which stays as ray_device = shapely.

How:
  * Every building outline is packed once into flat arrays (vertices in degrees, the next
    vertex of each edge, the first edge of each building, height, bounding box) plus a grid
    index (buildings per cell). Kept in memory and in DATA/city_edges.npz for the same data.
  * Candidates: points along each ray's strip are looked up in the grid; a building is
    registered in every cell its box (grown by half a cell) touches, so none is missed.
    Then a quick box test in the ray's frame.
  * Each (ray, building) pair: the building's edges are turned into the ray's frame and
    clipped to the strip rectangle 0..D x -w..w (Liang-Barsky); min / max along the ray of the
    clipped parts; plus the rectangle's corners that are inside the building. It counts if a
    clipped edge's middle is strictly inside the strip or a corner is inside (= shapely's
    "overlap with area > 0").
  * That last step runs in numpy, or as an OpenCL kernel (graphics card of any make, or the
    processor), set by config.ini [performance] ray_device.
  * With numpy, the candidate search and the clipping run in batches on several threads
    (config.ini [performance] threads): numpy works on big arrays without Python's lock.
"""
import math
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from paths import DATA

CELL_M = 40.0          # grid cell; buildings are registered with their box grown by CELL_M / 2
STEP_M = 20.0          # candidate look-up points along the strip (<= CELL_M / 2)
CHUNK_PAIRS = 400_000  # (ray, building) pairs per batch: keeps memory small
EDGES_FILE = DATA / "city_edges.npz"
_cache = {"stamp": None, "edges": None}
_lock = threading.Lock()


# ------------------------------------------------------------------------- packing
class Edges:
    """All building outlines of the city data as flat arrays (degrees); ids: their database ids."""
    def __init__(self, vx, vy, nxt, bstart, h, box, lat_ref, ids):
        self.ids = ids
        self.vx, self.vy, self.nxt, self.bstart, self.h, self.box = vx, vy, nxt, bstart, h, box
        self.n = len(h)
        self.lat_ref = lat_ref
        self.cx = CELL_M / (111320 * math.cos(math.radians(lat_ref)))   # cell size in degrees
        self.cy = CELL_M / 110574
        self.max_vertices = int(np.diff(bstart).max(initial=0))
        self._grids = {}
        self._grids_lock = threading.Lock()

    def grid(self, grow):
        """Buildings per cell: each in every cell its box, grown by `grow` cells, touches."""
        with self._grids_lock:
            if grow not in self._grids:
                self._grids[grow] = Grid(self, grow)
            return self._grids[grow]

    def tight(self):
        """The index the C library walks (native/fast.c looks at every cell the strip touches)."""
        return self.grid(0.0)


class Grid:
    def __init__(self, e, grow):
        box, n = e.box, e.n
        gx, gy = e.cx * grow, e.cy * grow
        i0 = np.floor((box[:, 0] - gx) / e.cx).astype(np.int64)
        i1 = np.floor((box[:, 1] + gx) / e.cx).astype(np.int64)
        j0 = np.floor((box[:, 2] - gy) / e.cy).astype(np.int64)
        j1 = np.floor((box[:, 3] + gy) / e.cy).astype(np.int64)
        self.i_min, self.j_min = (int(i0.min()), int(j0.min())) if n else (0, 0)
        self.ni = int(i1.max()) - self.i_min + 1 if n else 1
        self.nj = int(j1.max()) - self.j_min + 1 if n else 1
        ni, nj = i1 - i0 + 1, j1 - j0 + 1
        cnt = (ni * nj).astype(np.intp)   # repeat counts: the platform's index type (32-bit Windows)
        b = np.repeat(np.arange(n), cnt)
        k = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        ci = np.repeat(i0, cnt) + k % np.repeat(ni, cnt) - self.i_min
        cj = np.repeat(j0, cnt) + k // np.repeat(ni, cnt) - self.j_min
        cell = cj * self.ni + ci
        order = np.argsort(cell, kind="stable")
        self.b = b[order].astype(np.int32)
        self.start = np.searchsorted(cell[order], np.arange(self.ni * self.nj + 1)).astype(np.int32)


def pack(city):
    """Edges for a City, from its database (about 1-2 s for 300,000 buildings)."""
    vx, vy, nxt, bstart, hs, boxes, ids = [], [], [], [0], [], [], []
    n = 0
    for bid, h, blob in city.conn().execute("SELECT id, h, geom FROM b ORDER BY id"):
        a = np.frombuffer(zlib.decompress(blob), dtype=np.int32)
        nparts = int(a[0])
        xy = a[1 + nparts:].reshape(-1, 2) / 1e7
        starts = list(a[1:1 + nparts]) + [len(xy)]
        rings = [xy[s0:e0] for s0, e0 in zip(starts, starts[1:]) if e0 - s0 >= 3]
        if not rings:
            continue
        m0 = n
        for r in rings:
            if len(r) > 3 and r[0][0] == r[-1][0] and r[0][1] == r[-1][1]:
                r = r[:-1]   # closed ring: drop the repeated first point
            m = len(r)
            vx.append(r[:, 0]); vy.append(r[:, 1])
            nxt.append(n + (np.arange(m) + 1) % m)
            n += m
        allxy = np.concatenate(rings)
        boxes.append((allxy[:, 0].min(), allxy[:, 0].max(), allxy[:, 1].min(), allxy[:, 1].max()))
        hs.append(h)
        ids.append(bid)
        bstart.append(n)
        assert n > m0
    if not hs:
        z = np.zeros(0)
        return Edges(z, z, np.zeros(0, np.int32), np.zeros(1, np.int32), z, np.zeros((0, 4)), -34.6, np.zeros(0, np.int64))
    box = np.asarray(boxes, float)
    return Edges(np.concatenate(vx), np.concatenate(vy), np.concatenate(nxt).astype(np.int32),
                 np.asarray(bstart, np.int32), np.asarray(hs, float), box,
                 float((box[:, 2].min() + box[:, 3].max()) / 2), np.asarray(ids, np.int64))


def edges_for(city):
    """Edges of the city data in use: from memory, from DATA/city_edges.npz, or packed now."""
    with _lock:
        if _cache["stamp"] == city.stamp:
            return _cache["edges"]
        e = None
        try:
            if EDGES_FILE.exists():
                with np.load(EDGES_FILE) as d:   # closed at once: Windows cannot replace an open file
                    if str(d["stamp"]) == city.stamp:
                        e = Edges(d["vx"], d["vy"], d["nxt"], d["bstart"], d["h"], d["box"], float(d["lat_ref"]),
                                  d["ids"])
        except Exception as ex:   # a damaged or old file: pack again
            print("city_edges.npz not used:", ex)
        if e is None:
            t0 = time.time()
            e = pack(city)
            try:
                tmp = EDGES_FILE.with_name("city_edges.tmp.npz")
                np.savez(tmp, stamp=np.array(city.stamp), vx=e.vx, vy=e.vy, nxt=e.nxt, bstart=e.bstart,
                         h=e.h, box=e.box, lat_ref=np.array(e.lat_ref), ids=e.ids)
                tmp.replace(EDGES_FILE)
            except OSError as ex:
                print("city_edges.npz not saved:", ex)
            print(f"Building outlines packed for the line of sight: {e.n:,} buildings in {time.time() - t0:.1f} s")
        _cache.update(stamp=city.stamp, edges=e)
        return e


# ---------------------------------------------------------------------- candidates
def _map(fn, jobs, threads, tick=None):
    """[fn(job) for job in jobs], on up to `threads` threads, in order. tick() is called before
    each job: it may raise to stop the work (a newer check replaced this one)."""
    if tick is not None:
        inner = fn

        def fn(job):
            tick()
            return inner(job)
    if threads <= 1 or len(jobs) <= 1:
        return [fn(job) for job in jobs]
    with ThreadPoolExecutor(min(threads, len(jobs))) as ex:
        return list(ex.map(fn, jobs))


def pairs(e, home, targets, w, threads=1, tick=None):
    """(ray index, building index) of every building that may overlap each ray's strip.
    targets: (n, 2) array of (x, y) metres from home. Sorted by ray."""
    lat0, lon0 = home
    kx, ky = 111320 * math.cos(math.radians(lat0)), 110574.0
    if not e.n or not len(targets):
        return np.zeros(0, np.int32), np.zeros(0, np.int32)
    D = np.hypot(targets[:, 0], targets[:, 1])
    # look-up lines across the strip at most 10 m apart: every point of the strip is then within
    # sqrt((STEP_M / 2)^2 + 5^2) of a look-up point, less than the half cell each box is grown by
    offs = np.linspace(-w, w, max(3, int(math.ceil(2 * w / 10.0)) + 1))
    groups, group, size = [], [], 0
    for r in range(len(targets)):   # rays in groups of about 200,000 look-up points
        group.append(r)
        size += len(offs) * (int(D[r] / STEP_M) + 2)
        if size > 200_000:
            groups.append(group)
            group, size = [], 0
    if group:
        groups.append(group)

    g = e.grid(0.5)   # every box grown by half a cell

    def one(group):
        """Candidates of one group of rays, after the box test (sorted by ray)."""
        rr = np.asarray(group)
        n = (D[rr] / STEP_M).astype(int) + 2
        ray = np.repeat(rr, n)
        k = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
        t = np.minimum(k * STEP_M, np.repeat(D[rr], n))
        ux = targets[ray, 0] / np.maximum(D[ray], 1e-9)
        uy = targets[ray, 1] / np.maximum(D[ray], 1e-9)
        xs = np.concatenate([t * ux - s * uy for s in offs])
        ys = np.concatenate([t * uy + s * ux for s in offs])
        ray3 = np.tile(ray, len(offs))
        ci = np.floor((lon0 + xs / kx) / e.cx).astype(np.int64) - g.i_min
        cj = np.floor((lat0 + ys / ky) / e.cy).astype(np.int64) - g.j_min
        ok = (ci >= 0) & (cj >= 0) & (ci < g.ni) & (cj < g.nj)
        key = np.unique(ray3[ok].astype(np.int64) * (g.ni * g.nj) + cj[ok] * g.ni + ci[ok])
        ray_c, cell = key // (g.ni * g.nj), key % (g.ni * g.nj)
        a, b = g.start[cell].astype(np.int64), g.start[cell + 1].astype(np.int64)
        cnt = (b - a).astype(np.intp)
        idx = np.repeat(a, cnt) + (np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt))
        pk = np.unique(np.repeat(ray_c, cnt) * e.n + g.b[idx])
        pr, pb = (pk // e.n).astype(np.int32), (pk % e.n).astype(np.int32)
        # quick test: the building's box, turned into the ray's frame, must overlap the strip
        bx = (e.box[pb][:, :2] - lon0) * kx
        by = (e.box[pb][:, 2:] - lat0) * ky
        ux = targets[pr, 0] / np.maximum(D[pr], 1e-9)
        uy = targets[pr, 1] / np.maximum(D[pr], 1e-9)
        us = [bx[:, i] * ux + by[:, j] * uy for i in (0, 1) for j in (0, 1)]
        vs = [by[:, j] * ux - bx[:, i] * uy for i in (0, 1) for j in (0, 1)]
        umin, umax = np.minimum.reduce(us), np.maximum.reduce(us)
        vmin, vmax = np.minimum.reduce(vs), np.maximum.reduce(vs)
        keep = (umax >= 0) & (umin <= D[pr]) & (vmax >= -w) & (vmin <= w)
        return pr[keep], pb[keep]
    got = _map(one, groups, threads, tick)
    return np.concatenate([g[0] for g in got]), np.concatenate([g[1] for g in got])


# --------------------------------------------------------------------- the clipping
def clip_numpy(X, Y, e, pr, pb, ux, uy, D, w, threads=1, tick=None):
    """lo, hi along the ray and hit, per pair (numpy, float64). Batches on `threads` threads."""
    n = len(pr)
    lo = np.full(n, np.inf); hi = np.full(n, -np.inf); hit = np.zeros(n, bool)
    size = CHUNK_PAIRS if threads <= 1 else max(20_000, min(CHUNK_PAIRS, -(-n // (2 * threads))))

    def one(s):
        sl = slice(s, s + size)
        _clip_part(X, Y, e, pr[sl], pb[sl], ux, uy, D, w, lo[sl], hi[sl], hit[sl])
    _map(one, list(range(0, n, size)), threads, tick)
    return lo, hi, hit & (hi > lo)


def _clip_part(X, Y, e, pr, pb, ux, uy, Dr, w, lo, hi, hit):
    cnt = (e.bstart[pb + 1] - e.bstart[pb]).astype(np.intp)
    pair = np.repeat(np.arange(len(pr)), cnt)
    k = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt) + np.repeat(e.bstart[pb].astype(np.int64), cnt)
    k2 = e.nxt[k]
    r = pr[pair]
    cx, cy, D = ux[r], uy[r], Dr[r]
    ax = X[k] * cx + Y[k] * cy; ay = Y[k] * cx - X[k] * cy
    bx = X[k2] * cx + Y[k2] * cy; by = Y[k2] * cx - X[k2] * cy
    dx, dy = bx - ax, by - ay
    t0 = np.zeros_like(ax); t1 = np.ones_like(ax); ok = np.ones(len(ax), bool)
    with np.errstate(divide="ignore", invalid="ignore"):
        for p, q in ((-dx, ax), (dx, D - ax), (-dy, ay + w), (dy, w - ay)):
            par = p == 0
            ok &= ~(par & (q < 0))
            rr = q / p
            t0 = np.where(~par & (p < 0), np.maximum(t0, rr), t0)
            t1 = np.where(~par & (p > 0), np.minimum(t1, rr), t1)
        ok &= t0 <= t1
        ua, ub = ax + t0 * dx, ax + t1 * dx
        mv, mu = ay + (t0 + t1) / 2 * dy, (ua + ub) / 2
        np.minimum.at(lo, pair[ok], np.minimum(ua, ub)[ok])
        np.maximum.at(hi, pair[ok], np.maximum(ua, ub)[ok])
        hit[pair[ok & (np.abs(mv) < w) & (mu > 0) & (mu < D)]] = True
        Dp = Dr[pr]
        for ccy in (-w, w):
            cr = (ay > ccy) != (by > ccy)
            xi = ax + (ccy - ay) * dx / dy
            for at_end in (False, True):
                c = cr & ((D if at_end else 0.0) < xi)
                par_ = np.zeros(len(pr), np.int64)
                np.add.at(par_, pair[c], 1)
                inside = par_ % 2 == 1
                val = Dp if at_end else 0.0
                lo[:] = np.where(inside, np.minimum(lo, val), lo)
                hi[:] = np.where(inside, np.maximum(hi, val), hi)
                hit |= inside


KERNEL = r"""
#ifdef USE_DOUBLE
#pragma OPENCL EXTENSION cl_khr_fp64 : enable
typedef double real;
#else
typedef float real;
#endif
__kernel void prof(__global const real *ex, __global const real *ey, __global const int *bstart,
                   __global const int *enext, __global const int *pray, __global const int *pbld,
                   __global const real *rux, __global const real *ruy, __global const real *rd,
                   const real w, __global real *lo_out, __global real *hi_out, __global int *hit_out)
{
    int i = get_global_id(0);
    int r = pray[i], b = pbld[i];
    real ux = rux[r], uy = ruy[r], D = rd[r];
    real lo = INFINITY, hi = -INFINITY; int hit = 0;
    int ins0 = 0, ins1 = 0, ins2 = 0, ins3 = 0;
    for (int k = bstart[b]; k < bstart[b + 1]; k++) {
        int k2 = enext[k];
        real ax = ex[k] * ux + ey[k] * uy,  ay = ey[k] * ux - ex[k] * uy;
        real bx = ex[k2] * ux + ey[k2] * uy, by = ey[k2] * ux - ex[k2] * uy;
        real dx = bx - ax, dy = by - ay;
        if ((ay > -w) != (by > -w)) { real xi = ax + (-w - ay) * dx / dy; if (0 < xi) ins0 ^= 1; if (D < xi) ins2 ^= 1; }
        if ((ay >  w) != (by >  w)) { real xi = ax + ( w - ay) * dx / dy; if (0 < xi) ins1 ^= 1; if (D < xi) ins3 ^= 1; }
        real t0 = 0, t1 = 1; int ok = 1;
        real p[4] = {-dx, dx, -dy, dy}, q[4] = {ax, D - ax, ay + w, w - ay};
        for (int j = 0; j < 4; j++) {
            if (p[j] == 0) { if (q[j] < 0) ok = 0; }
            else { real t = q[j] / p[j]; if (p[j] < 0) t0 = fmax(t0, t); else t1 = fmin(t1, t); }
        }
        if (!ok || t0 > t1) continue;
        real ua = ax + t0 * dx, ub = ax + t1 * dx, mv = ay + (t0 + t1) / 2 * dy, mu = (ua + ub) / 2;
        lo = fmin(lo, fmin(ua, ub)); hi = fmax(hi, fmax(ua, ub));
        if (fabs(mv) < w && mu > 0 && mu < D) hit = 1;
    }
    if (ins0 || ins1) { lo = fmin(lo, (real)0); hi = fmax(hi, (real)0); hit = 1; }
    if (ins2 || ins3) { lo = fmin(lo, D); hi = fmax(hi, D); hit = 1; }
    lo_out[i] = lo; hi_out[i] = hi; hit_out[i] = hit && hi > lo;
}
"""


class OpenCL:
    """The clipping as an OpenCL kernel on one device."""
    def __init__(self, dev, double):
        import pyopencl as cl
        self.cl = cl
        self.dev = dev
        self.double = double and "cl_khr_fp64" in dev.extensions
        self.ctx = cl.Context([dev])
        self.q = cl.CommandQueue(self.ctx)
        self.dt = np.float64 if self.double else np.float32
        prg = cl.Program(self.ctx, ("#define USE_DOUBLE\n" if self.double else "") + KERNEL).build()
        self.k = cl.Kernel(prg, "prof")
        kind = "graphics card" if dev.type & cl.device_type.GPU else "processor"
        self.name = f"{dev.name.strip()} ({kind}, OpenCL, {'double' if self.double else 'single'})"
        self.gpu = bool(dev.type & cl.device_type.GPU)

    def clip(self, X, Y, e, pr, pb, ux, uy, D, w):
        cl, dt = self.cl, self.dt
        mf = cl.mem_flags

        def buf(a):
            return cl.Buffer(self.ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=np.ascontiguousarray(a))
        bx, by = buf(X.astype(dt)), buf(Y.astype(dt))
        bs, bn = buf(e.bstart.astype(np.int32)), buf(e.nxt.astype(np.int32))
        bux, buy, bd = buf(ux.astype(dt)), buf(uy.astype(dt)), buf(D.astype(dt))
        n = len(pr)
        lo, hi, hit = np.empty(n, dt), np.empty(n, dt), np.empty(n, np.int32)
        step = 4_000_000
        for s in range(0, n, step):
            m = min(step, n - s)
            lo_b, hi_b, hit_b = (cl.Buffer(self.ctx, mf.WRITE_ONLY, m * a.itemsize) for a in (lo, hi, hit))
            self.k(self.q, (m,), None, bx, by, bs, bn, buf(pr[s:s + m].astype(np.int32)),
                   buf(pb[s:s + m].astype(np.int32)), bux, buy, bd, dt(w), lo_b, hi_b, hit_b)
            for a, b in ((lo, lo_b), (hi, hi_b), (hit, hit_b)):
                cl.enqueue_copy(self.q, a[s:s + m], b)
        self.q.finish()
        return lo.astype(float), hi.astype(float), hit.astype(bool)


_device = {"key": None, "dev": None, "note": ""}


def device(choice="auto", name="", precision="double"):
    """(OpenCL engine or None for numpy, plain words for the terminal and page)."""
    key = (choice, name, precision)
    if _device["key"] == key:
        return _device["dev"], _device["note"]
    dev, note = None, ""
    if choice in ("auto", "gpu"):
        try:
            import pyopencl as cl
            found = []
            for p in cl.get_platforms():
                try:
                    found += p.get_devices()
                except cl.Error:
                    pass
            if name:
                found = [d for d in found if name.lower() in d.name.lower()]
            gpus = [d for d in found if d.type & cl.device_type.GPU]
            cpus = [d for d in found if not d.type & cl.device_type.GPU]
            pick = gpus or (cpus if choice == "auto" else [])
            for d in pick:
                try:
                    dev = OpenCL(d, precision == "double")
                    break
                except Exception as ex:   # driver problem: try the next one
                    note = f"OpenCL device {d.name.strip()} could not be used ({str(ex)[:80]}); "
            if dev is None:
                note += ("no OpenCL graphics card found" if choice == "gpu" else "no OpenCL device found") + \
                    (f" matching '{name}'" if name else "") + "; using the processor (numpy)"
            elif precision == "double" and not dev.double:
                note = "this device has no 64-bit numbers: using single"
        except ImportError:
            note = "PyOpenCL is not installed; using the processor (numpy)"
        except Exception as ex:
            note = f"OpenCL not available ({str(ex)[:80]}); using the processor (numpy)"
    _device.update(key=key, dev=dev, note=note)
    return dev, note


def describe(choice="auto", name="", precision="double"):
    """One line for the start-up message and --selftest."""
    import fast
    if choice in ("auto", "cpu") and fast.lib():
        return "processor (fast library)"
    if choice == "shapely":
        return "processor (shapely, as 0.45)"
    if choice == "cpu":
        return "processor (numpy)"
    dev, note = device(choice, name, precision)
    return (dev.name if dev else "processor (numpy)") + (f" - {note}" if note else "")


# ------------------------------------------------------------------------- the call
def profiles(city, home, targets_lonlat, w, choice="auto", name="", precision="double", stats=None, threads=1,
             tick=None):
    """For each target: (starts, ends, heights) arrays of the buildings overlapping the strip
    from home, and the tallest suspect height (or None). stats: dict filled with timing.
    threads: for the candidate search and the numpy clipping. tick(): called between batches; it may
    raise to stop the work."""
    from city import Local, SUSPECT_M
    t0 = time.time()
    e = edges_for(city)
    loc = Local(home["lat"], home["lon"])
    tl = np.asarray(targets_lonlat, float).reshape(-1, 2)
    targets = np.column_stack(((tl[:, 0] - loc.lon0) * loc.kx, (tl[:, 1] - loc.lat0) * loc.ky))
    D = np.hypot(targets[:, 0], targets[:, 1])
    t1 = time.time()
    pr, pb = pairs(e, (home["lat"], home["lon"]), targets, w, threads, tick)
    t2 = time.time()
    X = (e.vx - loc.lon0) * loc.kx
    Y = (e.vy - loc.lat0) * loc.ky
    ux, uy = targets[:, 0] / np.maximum(D, 1e-9), targets[:, 1] / np.maximum(D, 1e-9)
    dev, note = (None, "") if choice == "cpu" else device(choice, name, precision)
    used = dev.name if dev else "processor (numpy)"
    lo = hi = hit = None
    if dev is not None and len(pr):
        try:
            lo, hi, hit = dev.clip(X, Y, e, pr, pb, ux, uy, D, w)
        except Exception as ex:
            print("OpenCL failed, using the processor (numpy):", str(ex)[:200])
            used = "processor (numpy) after an OpenCL error"
            lo = None
    if lo is None:
        lo, hi, hit = clip_numpy(X, Y, e, pr, pb, ux, uy, D, w, threads, tick)
    t3 = time.time()
    out = []
    bounds = np.searchsorted(pr, np.arange(len(targets) + 1))
    for r in range(len(targets)):
        s = slice(bounds[r], bounds[r + 1])
        m = hit[s]
        hs = e.h[pb[s][m]]
        big = hs[hs > SUSPECT_M]
        out.append(((np.maximum(lo[s][m], 0.0), np.minimum(hi[s][m], D[r]), hs),
                    float(big.max()) if len(big) else None))
    if stats is not None:
        stats.update(device=used, note=note, pairs=int(len(pr)), t_pack=round(t1 - t0, 2),
                     t_search=round(t2 - t1, 2), t_clip=round(t3 - t2, 2))
    return out
