"""Time the real 0.45 line-of-sight pipeline (fake Earth Engine bins, real city code,
worker pool like app.py) for routes of several lengths, current presets and 5 m presets."""
import sys as _sys, pathlib as _pl
HERE = _pl.Path(__file__).resolve().parent
ROOT = HERE.parents[2]   # the uavmap folder
_sys.path[:0] = [str(ROOT), str(HERE)]
import json, math, sys, time
from concurrent.futures import ProcessPoolExecutor
import multiprocessing as mp
import analysis, city

lat0, lon0 = -34.615, -58.445
ky, kx = 110574.0, 111320 * math.cos(math.radians(lat0))


def mission(km, home=(1500, 1500)):
    """Zigzag (lawnmower) route of about km kilometres inside the 10 km city."""
    pts, left, x, y, leg = [], km * 1000, 2000.0, 2000.0, 3000.0
    pts.append((x, y)); up = True
    while left > 0:
        d = min(leg, left); y += d if up else -d; pts.append((x, y)); left -= d
        if left <= 0: break
        d = min(400, left); x += d; pts.append((x, y)); left -= d; up = not up
    items = "".join(f'<missionitem no="{i+1}" action="WAYPOINT" lat="{lat0 + py / ky:.7f}" lon="{lon0 + px / kx:.7f}" '
                    f'alt="120" parameter1="0" parameter2="0" parameter3="0" flag="{165 if i == len(pts)-1 else 0}"></missionitem>'
                    for i, (px, py) in enumerate(pts))
    hx, hy = home
    return (f'<?xml version="1.0"?><mission><mwp home-x="{lon0 + hx / kx:.7f}" home-y="{lat0 + hy / ky:.7f}"></mwp>'
            + items + "</mission>")


def run(preset, km, pool):
    analysis.set_preset(preset)
    t = time.time()
    out = analysis.line_of_sight(mission(km), fake=True, pool=pool)
    secs = time.time() - t
    size = len(json.dumps(out["prof"])) / 1e6
    return secs, len(out["rays"]), size


if __name__ == "__main__":
    analysis.configure("MID")
    ctx = mp.get_context("fork")
    pool = ProcessPoolExecutor(2, mp_context=ctx)
    for km in [float(a) for a in sys.argv[2:]]:
        for preset in sys.argv[1].split(","):
            s, n, mb = run(preset, km, pool)
            print(f"RESULT {preset:8} {km:5.1f} km: {n:5d} rays, {s:6.1f} s, profiles {mb:6.1f} MB JSON", flush=True)
