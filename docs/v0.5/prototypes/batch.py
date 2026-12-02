"""All rays at once: candidate (ray, building) pairs in one tree query, then one array pass
over every (pair, edge). Same maths as engine.py. Also the OpenCL kernel (PoCL here)."""
import sys as _sys, pathlib as _pl
HERE = _pl.Path(__file__).resolve().parent
ROOT = HERE.parents[2]   # the uavmap folder
_sys.path[:0] = [str(ROOT), str(HERE)]
import math
import numpy as np
import shapely

KERNEL = r"""
#ifdef USE_DOUBLE
#pragma OPENCL EXTENSION cl_khr_fp64 : enable
typedef double real;
#else
typedef float real;
#endif
// one work item per (ray, building) pair: loop over the building's edges
__kernel void prof(__global const real *ex, __global const real *ey,   // vertices, rings closed
                   __global const int *bstart,                          // building b: edges bstart[b]..bstart[b+1]-1 (edge k = vertex k -> k+1 within its ring)
                   __global const int *enext,                            // index of the edge's end vertex
                   __global const int *pray, __global const int *pbld,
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
        // corners inside (crossing number)
        if ((ay > -w) != (by > -w)) { real xi = ax + (-w - ay) * dx / dy; if (0 < xi) ins0 ^= 1; if (D < xi) ins2 ^= 1; }
        if ((ay >  w) != (by >  w)) { real xi = ax + ( w - ay) * dx / dy; if (0 < xi) ins1 ^= 1; if (D < xi) ins3 ^= 1; }
        // Liang-Barsky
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


def pack(polys):
    vx, vy, nxt, bstart = [], [], [], [0]
    n = 0
    for p in polys:
        for g in getattr(p, "geoms", [p]):
            if g.is_empty:
                continue
            c = np.asarray(g.exterior.coords)[:-1]
            m = len(c)
            vx.append(c[:, 0]); vy.append(c[:, 1])
            nxt.append(n + (np.arange(m) + 1) % m)
            n += m
        bstart.append(n)
    return np.concatenate(vx), np.concatenate(vy), np.concatenate(nxt).astype(np.int32), np.asarray(bstart, np.int32)


def pairs(tree, targets, w):
    """(ray index, building index) for every candidate, same boxes as City.ray_profile."""
    boxes, owner = [], []
    for r, (tx, ty) in enumerate(targets):
        d = math.hypot(tx, ty); n = max(1, math.ceil(d / 40)); f = np.arange(n + 1) / n
        xs, ys = tx * f, ty * f
        boxes.append(np.column_stack((np.minimum(xs[:-1], xs[1:]) - w, np.minimum(ys[:-1], ys[1:]) - w,
                                      np.maximum(xs[:-1], xs[1:]) + w, np.maximum(ys[:-1], ys[1:]) + w)))
        owner.append(np.full(n, r))
    boxes, owner = np.concatenate(boxes), np.concatenate(owner)
    bi, pi = tree.query(shapely.box(*boxes.T))
    pr = owner[bi]
    key = np.unique(pr.astype(np.int64) * 10_000_000 + pi)
    return (key // 10_000_000).astype(np.int32), (key % 10_000_000).astype(np.int32)


class CL:
    def __init__(self, double):
        import pyopencl as cl
        self.cl = cl
        dev = [d for p in cl.get_platforms() for d in p.get_devices()][0]
        self.ctx = cl.Context([dev]); self.q = cl.CommandQueue(self.ctx)
        self.dt = np.float64 if double else np.float32
        self.prg = cl.Program(self.ctx, ("#define USE_DOUBLE\n" if double else "") + KERNEL).build()
        self.name = dev.name; self.k = cl.Kernel(self.prg, "prof")

    def run(self, packed, pr, pb, targets, w):
        cl, dt = self.cl, self.dt
        vx, vy, nxt, bstart = packed
        t = np.asarray(targets, float); d = np.hypot(t[:, 0], t[:, 1])
        mf = cl.mem_flags
        buf = lambda a: cl.Buffer(self.ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=np.ascontiguousarray(a))
        n = len(pr)
        lo, hi, hit = np.empty(n, dt), np.empty(n, dt), np.empty(n, np.int32)
        blo, bhi, bhit = (cl.Buffer(self.ctx, mf.WRITE_ONLY, a.nbytes) for a in (lo, hi, hit))
        self.k(self.q, (n,), None, buf(vx.astype(dt)), buf(vy.astype(dt)), buf(bstart), buf(nxt),
                      buf(pr), buf(pb), buf((t[:, 0] / d).astype(dt)), buf((t[:, 1] / d).astype(dt)),
                      buf(d.astype(dt)), dt(w), blo, bhi, bhit)
        for a, b in ((lo, blo), (hi, bhi), (hit, bhit)):
            cl.enqueue_copy(self.q, a, b)
        self.q.finish()
        return lo.astype(float), hi.astype(float), hit.astype(bool), d


def run_numpy(packed, pr, pb, targets, w, dtype=np.float64):
    """Same maths as the kernel, all (pair, edge) items at once in numpy (processor path)."""
    vx, vy, nxt, bstart = packed
    t = np.asarray(targets, float); d = np.hypot(t[:, 0], t[:, 1])
    ux, uy = (t[:, 0] / d).astype(dtype), (t[:, 1] / d).astype(dtype)
    cnt = bstart[pb + 1] - bstart[pb]
    pair = np.repeat(np.arange(len(pr)), cnt)
    k = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt) + np.repeat(bstart[pb], cnt)
    k2 = nxt[k]
    r = pr[pair]
    X, Y = vx.astype(dtype), vy.astype(dtype)
    cx, cy, D, w = ux[r], uy[r], d[r].astype(dtype), dtype(w)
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
        n = len(pr)
        lo = np.full(n, np.inf); hi = np.full(n, -np.inf); hit = np.zeros(n, bool)
        np.minimum.at(lo, pair[ok], np.minimum(ua, ub)[ok]); np.maximum.at(hi, pair[ok], np.maximum(ua, ub)[ok])
        hit[pair[ok & (np.abs(mv) < w) & (mu > 0) & (mu < D)]] = True
        for ccy, sides in ((-w, (0, 1)), (w, (0, 1))):
            cr = (ay > ccy) != (by > ccy)
            xi = ax + (ccy - ay) * dx / dy
            for which, ccx in ((0, 0.0), (1, None)):
                lim = 0 if which == 0 else D
                c = cr & (lim < xi)
                par_ = np.zeros(n, int); np.add.at(par_, pair[c], 1)
                inside = par_ % 2 == 1
                val = 0.0 if which == 0 else d[pr]
                lo = np.where(inside, np.minimum(lo, val), lo); hi = np.where(inside, np.maximum(hi, val), hi)
                hit |= inside
    return lo, hi, hit & (hi > lo), d
