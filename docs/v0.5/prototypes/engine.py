"""Prototype: city ray profiles with plain array maths (no shapely per ray).

For each ray (home at 0,0 -> target tx,ty) and strip half width w:
  every building that overlaps the strip rectangle 0..D x -w..w (in the ray's frame)
  -> (start, end along the ray, height), like City.ray_profile().
Method: rotate the building's edges into the ray frame, clip each edge to the
rectangle (Liang-Barsky), take min/max of the clipped ends; add rectangle corners
that lie inside the building (crossing test). Exact, no raster.
"""
import sys as _sys, pathlib as _pl
HERE = _pl.Path(__file__).resolve().parent
ROOT = HERE.parents[2]   # the uavmap folder
_sys.path[:0] = [str(ROOT), str(HERE)]
import numpy as np
import shapely


def pack(polys, hs):
    """Flat edge arrays for all buildings (exterior rings; multi-part = all parts)."""
    x0, y0, x1, y1, owner = [], [], [], [], []
    for i, p in enumerate(polys):
        parts = getattr(p, "geoms", [p])
        for g in parts:
            if g.is_empty:
                continue
            c = np.asarray(g.exterior.coords)
            x0.append(c[:-1, 0]); y0.append(c[:-1, 1]); x1.append(c[1:, 0]); y1.append(c[1:, 1])
            owner.append(np.full(len(c) - 1, i))
    owner = np.concatenate(owner)
    order = np.argsort(owner, kind="stable")
    e = np.column_stack([np.concatenate(a)[order] for a in (x0, y0, x1, y1)])
    owner = owner[order]
    start = np.searchsorted(owner, np.arange(len(polys) + 1))
    return {"e": e, "start": start, "h": np.asarray(hs, float), "n": len(polys)}


def ray_profile(pk, idx, tx, ty, w, dtype=np.float64):
    """idx: candidate building indices. Returns (lo, hi, h) like City.ray_profile()."""
    D = float(np.hypot(tx, ty))
    ux, uy = tx / D, ty / D
    st, en = pk["start"][idx], pk["start"][idx + 1]
    cnt = en - st
    sel = np.concatenate([np.arange(a, b) for a, b in zip(st, en)]) if len(idx) else np.zeros(0, int)
    who = np.repeat(np.arange(len(idx)), cnt)
    e = pk["e"][sel].astype(dtype)
    ux, uy, D, w = dtype(ux), dtype(uy), dtype(D), dtype(w)
    ax = e[:, 0] * ux + e[:, 1] * uy; ay = e[:, 1] * ux - e[:, 0] * uy
    bx = e[:, 2] * ux + e[:, 3] * uy; by = e[:, 3] * ux - e[:, 2] * uy
    dx, dy = bx - ax, by - ay
    t0 = np.zeros_like(ax); t1 = np.ones_like(ax); ok = np.ones(len(ax), bool)
    for p, q in ((-dx, ax), (dx, D - ax), (-dy, ay + w), (dy, w - ay)):
        par = p == 0
        ok &= ~(par & (q < 0))
        with np.errstate(divide="ignore", invalid="ignore"):
            r = q / p
        t0 = np.where(~par & (p < 0), np.maximum(t0, r), t0)
        t1 = np.where(~par & (p > 0), np.minimum(t1, r), t1)
    ok &= t0 <= t1
    ua, ub = ax + t0 * dx, ax + t1 * dx
    va, vb = ay + t0 * dy, ay + t1 * dy
    # does the clipped piece run strictly inside the strip (not just along its border)?
    # a chord of the rectangle with any point strictly inside has its midpoint strictly inside
    mu, mv = (ua + ub) / 2, (va + vb) / 2
    inner = ok & (np.abs(mv) < w) & (mu > 0) & (mu < D)
    k = len(idx)
    lo = np.full(k, np.inf, dtype); hi = np.full(k, -np.inf, dtype); hit = np.zeros(k, bool)
    np.minimum.at(lo, who[ok], np.minimum(ua, ub)[ok])
    np.maximum.at(hi, who[ok], np.maximum(ua, ub)[ok])
    np.logical_or.at(hit, who[inner], True)
    # rectangle corners inside the building (crossing number, rotated frame)
    for cx, cy in ((0, -w), (0, w), (D, -w), (D, w)):
        cross = ((ay > cy) != (by > cy))
        with np.errstate(divide="ignore", invalid="ignore"):
            xint = ax + (cy - ay) * dx / dy
        cross &= cx < xint
        inside = np.zeros(k, int)
        np.add.at(inside, who[cross], 1)
        inside = inside % 2 == 1
        lo = np.where(inside, np.minimum(lo, cx), lo)
        hi = np.where(inside, np.maximum(hi, cx), hi)
        hit |= inside
    keep = hit & (hi > lo)
    return (np.maximum(lo[keep], 0.0).astype(float), np.minimum(hi[keep], D).astype(float),
            pk["h"][idx][keep])
