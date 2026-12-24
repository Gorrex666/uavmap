"""uavmap with made-up answers of Earth Engine, for test_window.py and by hand:

    .venv/bin/python test/pretend_ee.py --port 8766 [other options of app.py]

Unlike --fake-obstacles everything else is as with real data: checks are saved, linked and opened again, and after a
waypoint edit the rays of the check before are reused (none of that is done with made-up heights). Heights depend only
on the place. Give it a folder of its own (UAVMAP_DATA): what it saves is not true. UAVMAP_LATE="0 0.1 3": some of its
answers come so many seconds late, by chance but always the same."""
import contextlib
import os
import random
import time

import libpath  # noqa: F401  (lib/ on the path)

import numpy as np


def ground(lon, lat):
    return 12 + 6 * np.sin(np.asarray(lon) * 700) + 4 * np.cos(np.asarray(lat) * 900)


def roof(lon, lat):
    """On the ground, or 5 to 33 m above it."""
    lon, lat = np.asarray(lon), np.asarray(lat)
    h = np.floor(lon * 4000) * 7 + np.floor(lat * 4500) * 3
    return ground(lon, lat) + np.where(h % 5 < 3, 5 + h % 29, 0)


def query_route(home_pt, pts, only=None):
    n = len(pts)
    ob, g, line = [None] * n, [None] * n, [None] * n
    for i in range(n) if only is None else only:
        lon, lat = np.array(pts[i]["strip"]).T
        ob[i], g[i], line[i] = float(roof(lon, lat).max()), float(ground(lon, lat).max()), float(roof(lon, lat).mean())
    return ob, g, line, float(ground(home_pt["lon"], home_pt["lat"]))


def query_los_ee(h0, pts, items, note=None):
    import analysis
    out = {}
    for j, D in items:
        t = (np.arange(analysis.n_bins(D)) + .5) * analysis.P["bin_m"] / max(D, 1)
        lon, lat = (h0[k] + (pts[j][k] - h0[k]) * t for k in ("lon", "lat"))
        out[j] = roof(lon, lat), ground(lon, lat)
    return out


def ob_at(lon, lat, ee_ok=True, near=None, under=None):
    return {"asl": round(float(roof(lon, lat)), 1), "ground": round(float(ground(lon, lat)), 1), "src": "earthengine"}


def city_ground(c, image, name):
    import city
    g = city.fake_ground(c)
    g.save(city.ground_path(name))
    return g


def area(area_id, progress=None):
    """areas.download() without its outlines (they come from Google's files)."""
    import areas
    with contextlib.closing(areas.Unfinished(area_id)) as parts:
        about = parts.about
    box = areas.check_bbox(about["bbox"])
    (lon, lat, dx, dy, w, h), (glon, glat, step, gw, gh) = areas.ob_grid(box), areas.g_grid(box)
    ob = areas.compact(np.rint(roof(*np.meshgrid(lon + (np.arange(w) + .5) * dx, lat - (np.arange(h) + .5) * dy)) * 10).astype(np.int32))
    g = ground(*np.meshgrid(glon + (np.arange(gw) + .5) * step, glat - (np.arange(gh) + .5) * step)).astype(np.float32)
    areas.write(area_id, box, about["name"], ob.shape, [ob], (int(ob.min()), int(ob.max()), ob.size), g.shape, [g],
                (lon, lat, dx, dy), (glon, glat, step), about["ground"], as_is=ob.dtype == np.int16)
    areas.unlink(areas.unfinished_file(area_id))
    return area_id


def no_outlines(*a, **k):
    raise OSError("made-up answers have none.")


def late(answer, seconds):
    def f(self):
        if not self.path.startswith(("/stream", "/video", "/city", "/basemap")):
            time.sleep(random.choice(seconds))
        answer(self)
    return f


def main():
    import analysis
    import app
    import areas
    import city
    import ee_setup
    import outlines
    ee_setup.init = lambda *a, **k: None
    analysis.layers = lambda: (None, None, None)
    analysis.query_route, analysis.query_los_ee, analysis.ob_at, city.fetch_ground = query_route, query_los_ee, ob_at, city_ground
    areas.download, outlines.download, outlines.ahead = area, no_outlines, lambda box: contextlib.nullcontext()
    seconds = [float(s) for s in os.environ.get("UAVMAP_LATE", "").split()]
    if seconds:
        random.seed(int(os.environ.get("UAVMAP_LATE_SEED", 15)))
        app.Handler.do_GET, app.Handler.do_POST = late(app.Handler.do_GET, seconds), late(app.Handler.do_POST, seconds)
    app.main()


if __name__ == "__main__":
    main()
