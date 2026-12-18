"""Compare the array engine with City.ray_profile (shapely) on the synthetic city."""
import sys as _sys, pathlib as _pl
HERE = _pl.Path(__file__).resolve().parent
ROOT = HERE.parents[2]   # the uavmap folder
_sys.path[:0] = [str(ROOT), str(HERE)]
import math, random, sys, time
import numpy as np
import shapely
import city as citymod
import engine

C = citymod.City()
x0, y0, x1, y1 = C.bbox
rnd = random.Random(3)
home = {"lat": (y0 + y1) / 2 - 0.004, "lon": (x0 + x1) / 2 - 0.006}
N = int(sys.argv[1]) if len(sys.argv) > 1 else 600
W = 15
tg = [{"lat": rnd.uniform(y0, y1), "lon": rnd.uniform(x0, x1)} for _ in range(N)]
# a few awkward ones: very short, axis-aligned with streets, target inside a building
tg += [{"lat": home["lat"] + 0.00002, "lon": home["lon"]}, {"lat": home["lat"], "lon": home["lon"] + 0.02},
       {"lat": home["lat"] + 0.02, "lon": home["lon"]}]
t = time.time()
area = C.area(home, [p["lon"] for p in tg], [p["lat"] for p in tg], W)
print(f"area: {len(area[0])} buildings, {time.time() - t:.2f} s")
polys, hs, tree = area
t = time.time()
ref = [C.ray_profile(home, p, W, area=area)[0] for p in tg]
t_sh = time.time() - t
t = time.time()
pk = engine.pack(polys, hs)
t_pack = time.time() - t
loc = citymod.Local(home["lat"], home["lon"])


def candidates(tx, ty):   # same candidate boxes as City.ray_profile
    d = math.hypot(tx, ty); n = max(1, math.ceil(d / 40)); f = np.arange(n + 1) / n
    xs, ys = tx * f, ty * f
    b = shapely.box(np.minimum(xs[:-1], xs[1:]) - W, np.minimum(ys[:-1], ys[1:]) - W,
                    np.maximum(xs[:-1], xs[1:]) + W, np.maximum(ys[:-1], ys[1:]) + W)
    return np.unique(tree.query(b)[1])


for dt in (np.float64, np.float32):
    t = time.time()
    got = []
    for p in tg:
        tx, ty = loc.xy(p["lon"], p["lat"])
        if math.hypot(tx, ty) < 1:
            got.append((np.zeros(0),) * 3); continue
        got.append(engine.ray_profile(pk, candidates(tx, ty), tx, ty, W, dt))
    t_ar = time.time() - t
    bad, worst, nb = 0, 0.0, 0
    for (a, b) in zip(ref, got):
        ka = sorted(zip(a[2].round(3), a[0].round(3), a[1].round(3)))
        kb = sorted(zip(b[2].round(3), b[0].round(3), b[1].round(3)))
        nb += len(ka)
        if len(ka) != len(kb):
            bad += 1; continue
        for u, v in zip(ka, kb):
            worst = max(worst, abs(u[1] - v[1]), abs(u[2] - v[2]))
    print(f"{dt.__name__}: rays {len(tg)}, buildings hit {nb}, rays with a different building count {bad}, "
          f"largest start/end difference {worst * 100:.2f} cm, array {t_ar:.2f} s (+pack {t_pack:.2f} s) vs shapely {t_sh:.2f} s")
