"""Batch + OpenCL versions against City.ray_profile on the synthetic city."""
import sys as _sys, pathlib as _pl
HERE = _pl.Path(__file__).resolve().parent
ROOT = HERE.parents[2]   # the uavmap folder
_sys.path[:0] = [str(ROOT), str(HERE)]
import math, random, sys, time
import numpy as np
import city as citymod
import batch

C = citymod.City()
x0, y0, x1, y1 = C.bbox
rnd = random.Random(3)
home = {"lat": (y0 + y1) / 2 - 0.004, "lon": (x0 + x1) / 2 - 0.006}
N = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
W = 15
tg = [{"lat": rnd.uniform(y0, y1), "lon": rnd.uniform(x0, x1)} for _ in range(N)]
area = C.area(home, [p["lon"] for p in tg], [p["lat"] for p in tg], W)
polys, hs, tree = area
t = time.time(); ref = [C.ray_profile(home, p, W, area=area)[0] for p in tg]; t_sh = time.time() - t
loc = citymod.Local(home["lat"], home["lon"])
targets = [loc.xy(p["lon"], p["lat"]) for p in tg]
t = time.time(); packed = batch.pack(polys); t_pack = time.time() - t
t = time.time(); pr, pb = batch.pairs(tree, targets, W); t_pairs = time.time() - t
print(f"{N} rays, {len(polys)} buildings, {len(pr)} candidate pairs; shapely {t_sh:.2f} s; pack {t_pack:.2f} s, pairs {t_pairs:.2f} s")


def check(lo, hi, hit, d, label, secs):
    lo, hi = np.maximum(lo, 0), np.minimum(hi, d[pr])
    bad, worst, nb = 0, 0.0, 0
    for r, a in enumerate(ref):
        m = (pr == r) & hit
        ka = sorted(zip(a[2].round(3), a[0].round(2), a[1].round(2)))
        kb = sorted(zip(hs[pb[m]].round(3), lo[m].round(2), hi[m].round(2)))
        nb += len(ka)
        if len(ka) != len(kb):
            bad += 1; continue
        for u, v in zip(ka, kb):
            worst = max(worst, abs(u[1] - v[1]), abs(u[2] - v[2]))
    print(f"  {label}: {secs:.2f} s; rays with a different building count {bad}/{len(ref)}; "
          f"buildings {nb}; largest start/end difference {worst * 1000:.2f} mm")


for double in (False, True):
    k = batch.CL(double)
    k.run(packed, pr, pb, targets, W)          # warm-up (kernel build, first copy)
    t = time.time(); res = k.run(packed, pr, pb, targets, W); secs = time.time() - t
    check(*res, f"OpenCL {'double' if double else 'single'} on {k.name}", secs)
t = time.time(); res = batch.run_numpy(packed, pr, pb, targets, W); check(*res, "numpy all rays at once", time.time() - t)
