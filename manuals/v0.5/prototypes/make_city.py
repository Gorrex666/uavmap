"""Synthetic Buenos Aires-like city: 115 m blocks, lots along the edges, some L shapes."""
import sys as _sys, pathlib as _pl
HERE = _pl.Path(__file__).resolve().parent
ROOT = HERE.parents[2]   # the uavmap folder
_sys.path[:0] = [str(ROOT), str(HERE)]
import json, math, random, sys
rnd = random.Random(7)
lat0, lon0 = -34.615, -58.445
ky, kx = 110574.0, 111320 * math.cos(math.radians(lat0))
size = float(sys.argv[2]) if len(sys.argv) > 2 else 3000
out = open(sys.argv[1], "w")
n = 0
def put(poly, h):
    global n
    ring = [[lon0 + x / kx, lat0 + y / ky] for x, y in poly] 
    ring.append(ring[0])
    out.write(json.dumps({"type": "Feature", "properties": {"altura": round(h, 1)},
                          "geometry": {"type": "Polygon", "coordinates": [ring]}}) + "\n")
    n += 1
B, S = 100, 15
for bx in range(int(size // (B + S))):
    for by in range(int(size // (B + S))):
        x0, y0 = bx * (B + S), by * (B + S)
        for side in range(4):
            t = 0
            while t < B - 10:
                w = rnd.uniform(8, 12); d = rnd.uniform(15, 35)
                h = rnd.choice([rnd.uniform(3, 12)] * 3 + [rnd.uniform(12, 40), rnd.uniform(40, 120)])
                if side == 0:   pts = [(t, 0), (t + w, 0), (t + w, d), (t, d)]
                elif side == 1: pts = [(B, t), (B, t + w), (B - d, t + w), (B - d, t)]
                elif side == 2: pts = [(B - t, B), (B - t - w, B), (B - t - w, B - d), (B - t, B - d)]
                else:           pts = [(0, B - t), (0, B - t - w), (d, B - t - w), (d, B - t)]
                if rnd.random() < 0.15:   # concave L shape
                    a, b, c, e = pts
                    m1 = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                    m2 = ((b[0] + c[0]) / 2, (b[1] + c[1]) / 2)
                    ctr = ((a[0] + c[0]) / 2, (a[1] + c[1]) / 2)
                    pts = [a, m1, ctr, m2, c, e]
                put([(x0 + px, y0 + py) for px, py in pts], h)
                t += w + rnd.uniform(0, 1)
print(n, "buildings")
