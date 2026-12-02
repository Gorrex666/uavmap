"""Adaptive ray spacing, tested against uniform 5 m rays.

Seen from home (antenna A m ASL), the ray to the aircraft at horizontal distance D and
B m ASL has height z(r) = A + (B - A) r / D at distance r from home. A building can only
matter where it can reach the ray: roof + Fresnel radius + margin >= z(r). Call the far
end of that stretch r_d (the "danger reach"). Between two rays the unchecked wedge is, at
distance r: sideways  r * dtheta  (bearing change), up/down  r * d(slope)  (slope = (B-A)/D,
i.e. the elevation angle change). Inside the danger reach both must stay small:

    r_d * |dtheta| <= G_LAT     (5 m: the precision aim)
    r_d * |dslope| <= G_VERT    (1 m)
and, so the 15 m strips of neighbouring rays always overlap (nothing falls between them):
    D * |dtheta| <= 2 * W - 5   (25 m)
plus a maximum route distance between rays (S_MAX) and a ray at every waypoint.
"""
import sys as _sys, pathlib as _pl
HERE = _pl.Path(__file__).resolve().parent
ROOT = HERE.parents[2]   # the uavmap folder
_sys.path[:0] = [str(ROOT), str(HERE)]
import json, math, sys, time
import numpy as np
import fixed5, pipeline
import city as citymod
from concurrent.futures import ProcessPoolExecutor
import multiprocessing as mp

A_ = pipeline.analysis
G_LAT, G_VERT, W, S_MAX, CELL, MARGIN = 5.0, 1.0, 15.0, 100.0, 50.0, 2.0
LAM_MAX = 299.792458 / 915          # largest wavelength of the app's radios (915 MHz): widest Fresnel zone
GROUND, HOME_AGL = 20.0, 2.0         # fake ground of --fake-obstacles


def mission(points):
    lat0, lon0, ky, kx = pipeline.lat0, pipeline.lon0, pipeline.ky, pipeline.kx
    items = "".join(f'<missionitem no="{i+1}" action="WAYPOINT" lat="{lat0 + y / ky:.7f}" lon="{lon0 + x / kx:.7f}" '
                    f'alt="100" parameter1="0" parameter2="0" parameter3="0" flag="0"></missionitem>'
                    for i, (x, y) in enumerate(points))
    return f'<?xml version="1.0"?><mission><mwp home-x="{lon0 + 1500 / kx:.7f}" home-y="{lat0 + 1500 / ky:.7f}"></mwp>{items}</mission>'


def roof_grid(C, home, pts):
    """Tallest roof (m ASL) per CELL x CELL m square around the rays, from building boxes."""
    loc = citymod.Local(home["lat"], home["lon"])
    xy = np.array([loc.xy(p["lon"], p["lat"]) for p in pts] + [(0.0, 0.0)])
    x0, y0 = xy.min(0) - 100; x1, y1 = xy.max(0) + 100
    nx, ny = int((x1 - x0) // CELL) + 1, int((y1 - y0) // CELL) + 1
    g = np.full((ny, nx), GROUND)
    lo = (x0 / loc.kx + loc.lon0, y0 / loc.ky + loc.lat0); hi = (x1 / loc.kx + loc.lon0, y1 / loc.ky + loc.lat0)
    for minx, maxx, miny, maxy, h in C.boxes(lo[0], lo[1], hi[0], hi[1]):
        (ax, ay), (bx, by) = loc.xy(minx, miny), loc.xy(maxx, maxy)
        i0, i1 = int((ay - W - y0) // CELL), int((by + W - y0) // CELL)   # widen by the strip
        j0, j1 = int((ax - W - x0) // CELL), int((bx + W - x0) // CELL)
        sub = g[max(i0, 0):i1 + 1, max(j0, 0):j1 + 1]
        np.maximum(sub, GROUND + h, out=sub)
    return g, x0, y0, loc


def danger_reach(grid, tx, ty, A, B):
    """Farthest distance from home where a roof (+ Fresnel + margin) can reach the ray."""
    g, x0, y0 = grid
    D = math.hypot(tx, ty)
    if D < 1:
        return 0.0
    r = np.arange(0, D, 10.0)
    xs, ys = tx * r / D, ty * r / D
    i = np.clip(((ys - y0) // CELL).astype(int), 0, g.shape[0] - 1)
    j = np.clip(((xs - x0) // CELL).astype(int), 0, g.shape[1] - 1)
    roof = g[i, j]
    fres = np.sqrt(LAM_MAX * r * np.maximum(D - r, 0) / D)
    z = A + (B - A) * r / D
    hit = roof + fres + MARGIN >= z
    return float(r[hit].max() + 10.0) if hit.any() else 0.0


def choose(pts, xy, wp_idx, grid, A, B):
    """Greedy: next ray when the gap rules above would be broken."""
    th = np.arctan2(xy[:, 0], xy[:, 1]); D = np.hypot(xy[:, 0], xy[:, 1])
    slope = (B - A) / np.maximum(D, 1)
    reach = np.array([danger_reach(grid, x, y, A, B) for x, y in xy])
    rays, last = [0], 0
    for j in range(1, len(pts)):
        dth = abs((th[j] - th[last] + math.pi) % (2 * math.pi) - math.pi)
        rd = max(reach[j], reach[last])
        near_end = reach[j] >= D[j] - 30 or reach[last] >= D[last] - 30   # buildings can reach the ray at the aircraft
        bad = ((near_end and pts[j]["d"] - pts[last]["d"] > G_LAT) or rd * dth > G_LAT or rd * abs(slope[j] - slope[last]) > G_VERT
               or max(D[j], D[last]) * dth > 2 * W - 5 or pts[j]["d"] - pts[last]["d"] > S_MAX)
        if bad:
            k = j - 1 if j - 1 > last else j
            rays.append(k); last = k
        elif j in wp_idx:
            rays.append(j); last = j
    if rays[-1] != len(pts) - 1:
        rays.append(len(pts) - 1)
    return sorted(set(rays)), reach


def J(v):
    return np.where(v > -0.78, 6.9 + 20 * np.log10(np.sqrt((v - 0.1) ** 2 + 1) + v - 0.1), 0.0)


def worst(d, H, dA, hA, dB, hB, lam, ia, ib):
    m = (d > dA + ia) & (d < dB - ib)
    if not m.any():
        return -99.0, -1
    d1, d2 = d[m] - dA, dB - d[m]
    v = (H[m] - (hA + (hB - hA) * d1 / (dB - dA))) * np.sqrt(2 * (d1 + d2) / (lam * d1 * d2))
    k = int(np.argmax(v)); return float(v[k]), int(np.nonzero(m)[0][k])


def loss(prof, D, A, B, lam):
    """Deygout 3-edge diffraction loss, as linkProf() in app.js (dB)."""
    if not prof:
        return 0.0
    d = np.array([p["d"] for p in prof]); H = np.array([p["H"] for p in prof])
    H = H + d * (D - d) / (2 * 8.5e6)
    v, i = worst(d, H, 0, A, D, B, lam, 10, 10)
    L = float(J(np.array(v)))
    if i >= 0 and v > -0.78:
        L += float(J(np.array(worst(d, H, 0, A, d[i], H[i], lam, 10, 1)[0]))) + float(J(np.array(worst(d, H, d[i], H[i], D, B, lam, 1, 10)[0])))
    return L


if __name__ == "__main__":
    A_.PRESETS["TRUTH"] = dict(A_.PRESETS["MID"], max_pts=100000, los_max_rays=100000)
    A_.configure("MID"); A_.set_preset("TRUTH")
    pool = ProcessPoolExecutor(2, mp_context=mp.get_context("fork"))
    routes = {
        "lawnmower 9.9 km, 0.7-4 km from home": [(2000, 2000), (2000, 5000), (2400, 5000), (2400, 2000), (2800, 2000), (2800, 5000), (3200, 5000), (3200, 3300)],
        "_radial": [(1570, 1570), (5800, 5800)],
        "_circle": [(1500 + 300 * math.sin(a), 1500 + 300 * math.cos(a)) for a in np.linspace(0, 2 * math.pi, 25)],
        "crossing 3 km out": [(-1000, 4500), (6000, 4500)],
    }
    for name, pts_xy in routes.items():
        if name.startswith('_'): continue
        text = mission(pts_xy)
        t = time.time(); out = A_.line_of_sight(text, fake=True, pool=pool); t_los = time.time() - t
        wps = A_.parse_mission(text); pts, _ = A_.sample_route(wps); home = A_.choose_home(text, wps)
        truth_rays = out["rays"]; prof = out["prof"]["city"]
        g, x0, y0, loc = roof_grid(A_.CITY, home, pts)
        xy = np.array([loc.xy(p["lon"], p["lat"]) for p in pts])
        wp_idx = {i for i, p in enumerate(pts) if p["t"] in (0, 1)}
        A = GROUND + HOME_AGL
        for alt, low, mg in ((300, 220, 0), (300, 220, 80), (500, 400, 0), (500, 400, 100), (120, 60, 0), (120, 60, 60)):
            B = GROUND + alt - mg
            t = time.time(); rays, reach = choose(pts, xy, wp_idx, (g, x0, y0), A, B); t_ch = time.time() - t
            B = GROUND + low
            have = [j for j in rays if str(j) in prof or j in prof]
            key = (lambda j: str(j)) if str(truth_rays[0]) in prof else (lambda j: j)
            Dj = {j: max(math.hypot(*xy[j]), 1) for j in truth_rays}
            worst_opt = {}
            for lam_name, lam in (("2.4G", 299.792458 / 2440), ("915M", LAM_MAX)):
                Lt = {j: loss(prof.get(key(j), []), Dj[j], A, B, lam) for j in truth_rays}
                ra = [j for j in rays if j in Lt]
                errs = []
                k = 0
                for j in truth_rays:     # page rule: worse of the two neighbouring rays
                    while k < len(ra) - 1 and ra[k + 1] <= j: k += 1
                    est = max(Lt[ra[k]], Lt[ra[min(k + 1, len(ra) - 1)]] if ra[k] != j else Lt[ra[k]])
                    errs.append(Lt[j] - est)  # > 0: adaptive more optimistic than the truth
                e = np.array(errs)
                worst_opt[lam_name] = (e.max(), (e > 1).mean() * 100, (e > 3).mean() * 100)
            print(f"{name:30} plan {alt} m, rays for {alt-mg} m, checked at {low} m: rays {len(truth_rays):5d} -> {len(rays):5d} "
                  f"({len(rays) / len(truth_rays) * 100:4.0f}%), reach median {np.median(reach):5.0f} m; "
                  + "; ".join(f"{k}: worst optimistic {v[0]:4.1f} dB, >1 dB {v[1]:4.1f}%, >3 dB {v[2]:4.1f}%" for k, v in worst_opt.items()),
                  flush=True)
