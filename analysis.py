"""Mission parsing, route sampling and obstacle queries.

Ported from the "UAV OBSTACLE MAP v4" Earth Engine script.
Buildings come from two sources, both returned so the page can switch:
  ob   - Google Open Buildings 2.5D (Earth Engine), roofs on Copernicus DSM
  city - Buenos Aires "Tejido Urbano" (local file, see build_city.py),
         roofs on bare-ground terrain
Obstacles are checked along a continuous strip, so there are no gaps.

0.5: every precision works at 5 m (rays, steps along each ray, route samples); the presets
differ by the route length they keep at full detail. Now one Automatic precision keeps 2 m
rays on any route length (only a route too big for the work limit gets rays further apart);
Custom stays. The old names (Low, Mid, High, Extreme) open Automatic. Inside the city data the ground comes
from the local ground file (config.ini [earthengine] inside_city = local), so city flights
need no Earth Engine. Rays are placed where the view from home changes (adaptive rays,
docs/v0.5/ADAPTIVE_RAYS.md) and worked out by rays.py (numpy or OpenCL).
"""
import collections
import hashlib
import json
import math
import os
import random
import re
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

import numpy as np

import mission_io as mio

import los_settings
from paths import DATA

# A ray every 2 m on 2 m route samples (rays sit on samples), 5 m steps along each ray.
# Automatic: on any route length (up to AUTO_KM; adaptive rays drop the ones that cannot
# matter); the number of rays follows the route length. Only a check bigger than WORK_LIMIT
# gets rays further apart, just enough to fit (fit_work), and the page says so.
FIXED = dict(step_m=2.0, los_step_m=2.0, bin_m=5.0, los_half_w=15.0, scale=2, los_scale=2)
AUTO_KM = 100
PRESETS = {
    "AUTO": dict(FIXED, full_km=AUTO_KM, fit_work=True),
    "CUSTOM": dict(FIXED, full_km=10),   # from config.ini [custom_preset] on every check
}
WORK_LIMIT = 50_000_000   # rays x steps along them: more is refused (memory and the page)


class Stopped(Exception):
    """Raised by a progress callback: a newer check replaced this one (the work stops)."""


def preset_values(name):
    """Every value of a preset as used now (Custom and adaptive settings from config.ini)."""
    v, _ = los_settings.get()
    if name == "CUSTOM":
        c = "custom_preset"
        # rays sit on route samples (the page matches them), so samples are at least as fine as rays
        out = dict(full_km=v[c, "full_km"], step_m=min(v[c, "route_step_m"], v[c, "ray_step_m"]),
                   los_step_m=v[c, "ray_step_m"],
                   bin_m=v[c, "bin_m"], los_half_w=v[c, "half_width_m"],
                   scale=v[c, "ee_pixel_m"], los_scale=v[c, "ee_pixel_m"])
        src = c
    else:
        out = dict(PRESETS[name])
        src = "performance"
    out.setdefault("fit_work", False)
    out.update(adaptive=v[src, "adaptive_rays"], adaptive_vertical_m=v[src, "adaptive_vertical_m"],
               adaptive_max_gap_m=v[src, "adaptive_max_gap_m"], adaptive_alt_margin_m=v[src, "adaptive_alt_margin_m"])
    out["max_pts"] = int(math.ceil(out["full_km"] * 1000 / out["step_m"]))
    out["los_max_rays"] = int(math.ceil(out["full_km"] * 1000 / out["los_step_m"]))
    return out


def preset_label(name, values=None):
    """Menu text for a preset."""
    v = values or preset_values(name)
    if name == "CUSTOM":
        fine = max(v["los_step_m"], v["bin_m"], v["step_m"])
        txt = f"Custom: {v['los_step_m']:g} m rays, {v['bin_m']:g} m steps, up to {v['full_km']:g} km"
        return txt + (" (below 5 m)" if fine > 5 else "")
    return f"Automatic: {v['los_step_m']:g} m rays on the whole route (default)"


class _Preset:
    """Preset for the current request. Each web request runs in its own thread, so several
    analyses with different presets can run at once. Values are read when it is set."""
    _local = threading.local()

    def name(self):
        return getattr(self._local, "name", "AUTO")

    def values(self):
        v = getattr(self._local, "values", None)
        if v is None:
            v = self._local.values = preset_values(self.name())
        return v

    def __getitem__(self, key):
        return self.values()[key]


P = _Preset()
# missions saved and scripts written before: every fixed level is Automatic now
OLD_NAMES = {n: "AUTO" for n in ("LOW", "MID", "HIGH", "EXTREME", "LITE", "BALANCED", "PRECISE")}
GROUND = "fabdem"   # or "copernicus"
TILE_SCALE = 4
CORRIDOR_M = 20   # alerts: anything this close to the route counts
LINE_M = 1        # graph: buildings (city and Open Buildings) within this many metres each side of the route line
PRESENCE_THRESH, SAFETY_BUFFER_M = -0.1, 0
ASL_MIN, ASL_MAX = 0, 150
PALETTE = ["000000", "0000FF", "00FFFF", "FFFF00", "FF0000"]
LOS_IGNORE_M = 10
HOME_AGL = 2          # home antenna above the ground, as the page (HOME_AGL in app.js)
LAM_MAX = 299.792458 / 915   # longest wavelength of the page's radios (915 MHz): widest Fresnel zone
EE_CHUNK = 200        # rays per Earth Engine request
MIN_EE_CHUNK = 25     # a chunk that stays "too busy" is split in half down to this many rays
CITY = None   # city.City instance when the local file exists


def set_preset(preset):
    """Preset for analyses run by this thread (values read from config.ini now)."""
    preset = OLD_NAMES.get(preset, preset)
    if preset not in PRESETS:
        raise ValueError(f"Unknown preset {preset!r}")
    P._local.name = preset
    P._local.values = preset_values(preset)


def configure(preset="AUTO", ground="fabdem"):
    global GROUND, CITY
    GROUND = ground
    set_preset(preset)
    try:
        import city
        if city.PATH.exists():
            CITY = city.City()
    except ImportError as e:
        print("City data not used:", e)


def parsed(text):
    """A mission file's text, or the document mio.parse() already made of it."""
    return mio.parse(text) if isinstance(text, (str, bytes)) else text


def mission_count(text):
    return len(mio.segments(parsed(text)))


def edit_points(seg):
    """The waypoints the editor shows, in file order. at_home: INAV flies it to home (read_route()
    puts it there; the position in the file is not used)."""
    out = []
    for it in mio.geographic(seg):
        p = {k: it[k] for k in ("lat", "lon", "alt", "p3")}
        if mio.flies_home(it):
            p["at_home"] = True
        out.append(p)
    return out


def mission_path(seg):
    """Visit JUMPs in execution order, keeping file indices for the waypoint editor."""
    points = edit_points(seg)
    if len(points) < 2:
        raise mio.MissionError("Need at least 2 waypoints")
    if not any(it["action"] == "JUMP" for it in seg):
        return points, None
    index = {id(it): i for i, it in enumerate(mio.geographic(seg))}
    # remaining: jumps left per JUMP. As INAV (navigation.c, resetJumpCounter), a JUMP that has run
    # out starts again with its full count the next time it is reached: a loop inside another loop.
    path, remaining, looped = [], {}, set()
    pc = 0
    for _ in range(20000):
        if pc >= len(seg):
            break
        it = seg[pc]
        if it["action"] == "JUMP":
            dest = it["p1"] - 1
            if not path or not 0 <= dest < len(seg) or id(seg[dest]) not in index or it["p2"] < -1:
                raise mio.MissionError(f"Invalid or unsupported JUMP at item {pc + 1}. Route not checked.")
            left = remaining.get(pc, it["p2"])
            if left == -1:
                # The same JUMP with the same counters: from here the cycle repeats identically.
                state = (pc, tuple(sorted(remaining.items())))
                if state in looped:
                    break
                looped.add(state)
            elif left > 0:
                remaining[pc] = left - 1
            else:
                remaining.pop(pc, None)
            if left:
                pc = dest
                continue
        elif id(it) in index:
            j = index[id(it)]
            path.append(dict(points[j], wp_index=j))
        pc += 1
    else:
        raise mio.MissionError("JUMP sequence too long to check. Reduce the repeat count.")
    if len(path) < 2:
        raise mio.MissionError("JUMP sequence leaves fewer than two waypoints to check.")
    return path, points


def read_route(text, mission=1, home=None):
    """(home, the checked path, the waypoints in file order or None when they are the path) of one
    mission. home: from the request (choose_home()). Fly-by-home waypoints are put at home."""
    document = parsed(text)
    path, editable = mission_path(mio.selected(document, mission))
    h = choose_home(document, path, home)
    for p in path + (editable or []):
        if p.get("at_home"):
            p["lat"], p["lon"] = h["lat"], h["lon"]
    return h, path, editable


def parse_mission(text, mission=1, home=None):
    """The checked path, including repeated waypoint visits in execution order."""
    return read_route(text, mission, home)[1]


def mission_home(text):
    h = mio.home(parsed(text))
    return {"lat": h[0], "lon": h[1], "src": "mission file"} if h else None


def choose_home(text, wps, home=None):
    """Home from the request (map / UAV arm point), else the mission file, else WP1."""
    if home:
        lat, lon = float(home["lat"]), float(home["lon"])
        if not (abs(lat) <= 90 and abs(lon) <= 180):
            raise ValueError("Home position out of range")
        return {"lat": lat, "lon": lon, "src": str(home.get("src", "set"))[:40]}
    h = mission_home(text)
    if h:
        return h
    if wps[0].get("at_home"):
        raise mio.MissionError("WP1 is flown to home, and home is not known: press Set home on map, "
                               "then click the take-off spot.")
    return {"lat": wps[0]["lat"], "lon": wps[0]["lon"], "src": "WP1"}


def dist(a, b):
    r = math.pi / 180
    h = (math.sin((b["lat"] - a["lat"]) * r / 2) ** 2
         + math.cos(a["lat"] * r) * math.cos(b["lat"] * r)
         * math.sin((b["lon"] - a["lon"]) * r / 2) ** 2)
    return 2 * 6371000 * math.asin(min(1, math.sqrt(h)))


def wrap_lon(deg):
    return deg if -180 <= deg <= 180 else (deg + 180) % 360 - 180


def check_extent(h0, wps):
    # The city, downloaded grids and Earth Engine strips all require a contiguous box.
    lons = [h0["lon"]] + [w["lon"] for w in wps]
    if max(lons) - min(lons) > 180:
        raise ValueError("This map cannot check a route or home across the date line. Split the route at ±180°.")


def sample_route(wps):
    cum = [0.0]
    for a, b in zip(wps, wps[1:]):
        cum.append(cum[-1] + dist(a, b))
    step = max(P["step_m"], cum[-1] / P["max_pts"])
    pts = []
    for i, (a, b) in enumerate(zip(wps, wps[1:])):
        length = cum[i + 1] - cum[i]
        n = max(1, math.ceil(length / step))
        for k in range(0 if i == 0 else 1, n + 1):
            t = k / n
            pts.append({"leg": i, "t": t, "d": cum[i] + t * length,
                        "lat": a["lat"] + (b["lat"] - a["lat"]) * t,
                        "lon": wrap_lon(a["lon"] + wrap_lon(b["lon"] - a["lon"]) * t)})
    add_strips(pts)
    return pts, cum[-1]


def add_strips(pts):
    """Each sample covers the route from halfway to its neighbours."""
    def mid(p, q):
        return [wrap_lon(p["lon"] + wrap_lon(q["lon"] - p["lon"]) / 2), (p["lat"] + q["lat"]) / 2]

    for i, p in enumerate(pts):
        line = [[p["lon"], p["lat"]]]
        if i > 0:
            line.insert(0, mid(pts[i - 1], p))
        if i < len(pts) - 1:
            line.append(mid(p, pts[i + 1]))
        p["strip"] = [c for n, c in enumerate(line) if n == 0 or c != line[n - 1]]


# ---------------------------------------------------------------- Earth Engine
def layers():
    """Open Buildings obstacle (as the original script), roof image, bare ground."""
    import ee

    col = ee.ImageCollection("GOOGLE/Research/open-buildings-temporal/v1")
    dsm = ee.ImageCollection("COPERNICUS/DEM/GLO30_2024_1").select("DEM").mosaic()
    newest = col.aggregate_max("system:time_start")
    bm = col.filter(ee.Filter.eq("system:time_start", newest)).mosaic()
    roof = (dsm.add(bm.select("building_height").updateMask(
        bm.select("building_presence").gt(PRESENCE_THRESH)))
        .add(SAFETY_BUFFER_M).rename("roof"))
    obstacle = roof.unmask(0).max(dsm.unmask(0)).rename("obstacle")
    if GROUND == "fabdem":
        ground = ee.ImageCollection("projects/sat-io/open-datasets/FABDEM").mosaic().select(0)
    else:
        ground = dsm
    return roof, obstacle, ground.rename("ground")


def roof_tile_url():
    m = layers()[0].getMapId({"min": ASL_MIN, "max": ASL_MAX, "palette": PALETTE})
    return m["tile_fetcher"].url_format


OB_AT = collections.OrderedDict()   # (lon, lat to ~1 m) -> Earth Engine answer, newest last
OB_AT_MAX = 5000
OB_EE_TIMEOUT_S = 8      # a mouse readout waits this long for Earth Engine
OB_EE_PAUSE_S = 30       # after no answer: don't ask again for this long (offline: no waiting on every move)
_ob_lock = threading.Lock()
_ob_pool = ThreadPoolExecutor(2, thread_name_prefix="ob_at")
_ob_ee_pause = [0.0]


def ob_at(lon, lat, ee_ok=True):
    """Open Buildings at one point for the mouse readout, without internet where it can:
    1. a downloaded area that holds the point (areas.py, on this computer): its obstacle
       ("top": the roof where there is a building, else the surface) and ground, "src": "area";
    2. else Earth Engine, the same roof image as the map's layer: {"asl": roof m ASL or None
       (no building), "ground": m ASL or None, "src": "earthengine"}. Answers are kept; it waits
       at most OB_EE_TIMEOUT_S, and after no answer it is not asked for OB_EE_PAUSE_S.
    ee_ok=False (Earth Engine not usable): downloaded areas only."""
    import areas
    got = areas.at_point(lon, lat, GROUND)
    if got:
        meta, ob, g = got
        return {"asl": round(ob, 1), "ground": None if g is None else round(g, 1), "src": "area",
                "area": meta.get("name") or meta.get("id")}
    key = (round(lon, 5), round(lat, 5))
    with _ob_lock:
        if key in OB_AT:
            OB_AT.move_to_end(key)
            return OB_AT[key]
    outside = "not in a downloaded area"
    if not ee_ok:
        raise ValueError(f"{outside}, and Earth Engine is not available")
    if time.time() < _ob_ee_pause[0]:
        raise ValueError(f"{outside}, and Earth Engine did not answer just now (offline?)")

    def ask():
        import ee
        roof, _, ground = layers()
        # asked once, without ee_call()'s waits: a mouse readout must not hold a request slot
        # the route check or line of sight could use
        return roof.addBands(ground).reduceRegion(
            reducer=ee.Reducer.first(), geometry=ee.Geometry.Point([lon, lat]), scale=1).getInfo()
    try:
        res = _ob_pool.submit(ask).result(timeout=OB_EE_TIMEOUT_S)
    except Exception as e:
        _ob_ee_pause[0] = time.time() + OB_EE_PAUSE_S
        why = "no answer" if isinstance(e, (TimeoutError, FutureTimeout)) else type(e).__name__
        raise ValueError(f"{outside}, and Earth Engine did not answer ({why}; offline?)") from e
    r, g = res.get("roof"), res.get("ground")
    out = {"asl": None if r is None else round(float(r), 1),
           "ground": None if g is None else round(float(g), 1), "src": "earthengine"}
    with _ob_lock:
        OB_AT[key] = out
        while len(OB_AT) > OB_AT_MAX:
            OB_AT.popitem(last=False)
    return out


def inside_city_local():
    """True when the ground inside the city comes from the local ground file."""
    return bool(los_settings.value("earthengine", "inside_city") == "local"
                and CITY and CITY.ground is not None)


def ground_at(lons, lats):
    """Ground (m above sea level) from the city ground file at many points; NaN where unknown."""
    g = CITY.ground if CITY else None
    lons, lats = np.asarray(lons, float), np.asarray(lats, float)
    out = np.full(len(lons), np.nan)
    if g is None:
        return out
    r = np.floor((g.lat1 - lats) / g.step).astype(np.int64)
    c = np.floor((lons - g.lon0) / g.step).astype(np.int64)
    ok = (r >= 0) & (r < g.grid.shape[0]) & (c >= 0) & (c < g.grid.shape[1])
    out[ok] = g.grid[r[ok], c[ok]]
    return out


# ------------------------------------------------------------- reuse between checks
# A waypoint edit changes only the route samples and rays next to it: the rest of the route gives
# the same answers as the check before. Route answers from Earth Engine and line-of-sight rays are
# kept in memory (oldest dropped first) and reused when nothing they depend on has changed: the
# key holds the exact sample strip or ray ends and every setting and data version they use.
class Memo:
    def __init__(self, limit):
        self.limit, self.size = limit, 0
        self.d = collections.OrderedDict()
        self.lock = threading.Lock()

    def get_many(self, keys):
        """{name: value} for the {name: key} found."""
        out = {}
        with self.lock:
            for name, k in keys.items():
                v = self.d.get(k)
                if v is not None:
                    self.d.move_to_end(k)
                    out[name] = v[0]
        return out

    def put_many(self, items):
        """items: [(key, value, size)]"""
        with self.lock:
            for k, v, size in items:
                old = self.d.pop(k, None)
                if old is not None:
                    self.size -= old[1]
                self.d[k] = (v, size)
                self.size += size
            while self.size > self.limit and self.d:
                self.size -= self.d.popitem(last=False)[1][1]

    def clear(self):
        with self.lock:
            self.d.clear()
            self.size = 0


ROUTE_MEMO = Memo(100_000)        # route samples (about 200 km of route at 2 m, ~35 MB)
LOS_MEMO = Memo(80_000_000)       # characters of ray profiles (about 80 MB)
LAST_DEVICE = [None]              # where the last rays were worked out (a check that reused them all)


def point_key(p):
    return struct.pack("<2d", p["lat"], p["lon"])


def strip_key(p):
    return struct.pack(f"<{2 * len(p['strip'])}d", *(c for xy in p["strip"] for c in xy))


def route_from_ee(home_pt, pts, rest, need_home):
    """query_route() for the samples rest, reusing earlier answers for the same strips.
    Returns ob, g, line, home ground, number reused."""
    ns = ("route", GROUND, P["scale"], CORRIDOR_M, LINE_M)
    keys = {i: ns + (strip_key(pts[i]),) for i in rest}
    hkey = ns + ("home", point_key(home_pt))
    got = ROUTE_MEMO.get_many({**keys, "home": hkey})
    todo = [i for i in rest if i not in got]
    n = len(pts)
    ob, g, line = [None] * n, [None] * n, [None] * n
    home = got.get("home")
    if todo or (need_home and home is None):
        ob, g, line, home = query_route(home_pt, pts, todo)
        ROUTE_MEMO.put_many([(keys[i], (ob[i], g[i], line[i]), 1) for i in todo
                             if ob[i] is not None and g[i] is not None]
                            + ([(hkey, home, 1)] if home is not None else []))
    for i in rest:
        if i in got:
            ob[i], g[i], line[i] = got[i]
    return ob, g, line, home, len(rest) - len(todo)


def ground_stamp(g):
    """Identity of an immutable, loaded grid. Compute its content digest once per load."""
    if g is None:
        return None
    if getattr(g, "_digest", None) is None:
        g._digest = hashlib.sha256(np.ascontiguousarray(g.grid)).hexdigest()
    return (g.grid.shape, g.grid.dtype.str, g.lon0, g.lat1, g.step, g._digest)


def dataset_stamp():
    """Inputs shared by the saved check and ray caches. Overlapping areas use the newest first."""
    import areas
    city = CITY
    buildings = (city.source, city.stamp, tuple(city.bbox), ground_stamp(city.ground)) if city else None
    return (GROUND, buildings, los_settings.value("earthengine", "inside_city"),
            tuple(m["id"] for m in areas.usable(GROUND)))


def query_route(home_pt, pts, only=None):
    """Earth Engine: obstacle and ground along the route strips (only: these sample indices)."""
    import ee

    _, obstacle, ground = layers()
    idx = list(range(len(pts))) if only is None else list(only)
    feats, n = [], len(pts)
    for i in idx:
        s = pts[i]["strip"]
        geom = ee.Geometry.LineString(s) if len(s) > 1 else ee.Geometry.Point(s[0])
        feats.append(ee.Feature(geom.buffer(CORRIDOR_M, 2), {"id": i}))       # alerts
        feats.append(ee.Feature(geom.buffer(LINE_M, 0.5), {"id": i + n}))     # graph
    ob, g, line = [None] * n, [None] * n, [None] * n   # None = no data, never "clear"
    scale = P["scale"]   # read here: the threads below do not see this request's precision

    def part(k):   # at most 1000 samples per request
        st = obstacle.addBands(ground).reduceRegions(
            collection=ee.FeatureCollection(feats[k:k + 2 * 1000]), reducer=ee.Reducer.max(),
            scale=scale, tileScale=TILE_SCALE)
        st = st.filter(ee.Filter.notNull(["obstacle", "ground"]))   # keeps the lists aligned
        q = {"id": st.aggregate_array("id"), "ob": st.aggregate_array("obstacle"), "g": st.aggregate_array("ground")}
        if k == 0:
            q["home"] = ground.reduceRegion(
                reducer=ee.Reducer.first(), scale=30,
                geometry=ee.Geometry.Point([home_pt["lon"], home_pt["lat"]])).get("ground")
        return ee_call(ee.Dictionary(q).getInfo)
    # several requests at once (config.ini [performance] ee_parallel)
    answers = run_parallel(part, list(range(0, max(len(feats), 1), 2 * 1000)), ee_parallel())
    home = answers[0].get("home")
    for res in answers:
        for i, o, gr in zip(res["id"], res["ob"], res["g"]):
            i = int(i)
            if i < n:
                ob[i], g[i] = o, gr
            else:
                line[i - n] = o
    return ob, g, line, home


def local_route(pts):
    """Route samples fully inside the city data, with their ground from the local file:
    {index: ground max within the corridor}. Empty when inside_city is not local."""
    if not inside_city_local() or not pts:
        return {}
    from city import Local
    lon = np.array([c[0] for p in pts for c in p["strip"]])
    lat = np.array([c[1] for p in pts for c in p["strip"]])
    owner = np.repeat(np.arange(len(pts)), [len(p["strip"]) for p in pts])
    cov = CITY.coverage_many(lon, lat)
    full = np.ones(len(pts), bool)
    np.logical_and.at(full, owner, cov == 2)
    loc = Local(pts[0]["lat"], pts[0]["lon"])
    dx, dy = CORRIDOR_M / loc.kx, CORRIDOR_M / loc.ky
    gmax = np.full(len(pts), -np.inf)
    for ox, oy in ((0, 0), (dx, 0), (-dx, 0), (0, dy), (0, -dy), (dx, dy), (-dx, -dy), (dx, -dy), (-dx, dy)):
        np.maximum.at(gmax, owner, np.nan_to_num(ground_at(lon + ox, lat + oy), nan=-np.inf))
    ok = full & np.isfinite(gmax)
    return {int(i): float(gmax[i]) for i in np.flatnonzero(ok)}


def home_ground(h0):
    """Ground at home from the city ground file, or None."""
    if not (CITY and CITY.ground is not None):
        return None
    v = ground_at([h0["lon"]], [h0["lat"]])[0]
    return None if np.isnan(v) else float(v)


def add_city(pts):
    """City data per route sample: coverage, tallest building within the corridor, suspect height.
    All samples at once (CITY.strip_max_many: the same numbers as strip_max() one by one)."""
    for p in pts:
        p["cov"], p["city_h"], p["suspect"] = 0, None, None
    if not CITY or not pts:
        return
    cov = CITY.coverage_many([p["lon"] for p in pts], [p["lat"] for p in pts])
    idx = np.flatnonzero(cov)
    hs, sus = CITY.strip_max_many([pts[i]["strip"] for i in idx], CORRIDOR_M)
    for i, c in zip(idx.tolist(), cov[idx].tolist()):
        pts[i]["cov"] = c
    for i, h, s in zip(idx.tolist(), hs, sus):
        pts[i]["city_h"], pts[i]["suspect"] = h, s


def city_on_line(wps, pts):
    """City buildings cut exactly against the route line: [[d_from, d_to, height], ...]
    in metres along the route (height above ground). Only where the city data applies."""
    if not CITY:
        return []
    out, cum = [], 0.0
    for a, b in zip(wps, wps[1:]):
        length = dist(a, b)
        for d0, d1, h in CITY.line_profile(a, b, LINE_M):
            out.append([round(cum + d0, 2), round(cum + d1, 2), round(h, 2)])
        cum += length
    return out


def analyze(text, fake=False, home=None, mission=1):
    t0 = time.time()
    document = mio.parse(text)
    home_pt, wps, editable = read_route(document, mission, home)
    check_extent(home_pt, wps)
    pts, total = sample_route(wps)
    n = len(pts)
    local = local_route(pts)
    rest = [i for i in range(n) if i not in local]
    ob, g, line = [None] * n, [None] * n, [None] * n
    home_g = home_ground(home_pt)
    in_area = {}
    t1 = time.time()
    if not fake:   # downloaded areas (areas.py): worked out here instead of by Earth Engine
        import areas
        in_area = areas.route(pts, rest, CORRIDOR_M, LINE_M, GROUND)
        rest = [i for i in rest if i not in in_area]
        if home_g is None:
            home_g = areas.ground_at_point(home_pt["lon"], home_pt["lat"], GROUND)
    t_area = time.time() - t1
    t1 = time.time()
    reused = 0
    if fake:
        rnd = random.Random(1)
        for i in rest:
            ob[i] = 20 + rnd.random() * 25 + (30 if rnd.random() > .95 else 0)
            line[i], g[i] = ob[i] - rnd.random() * 15, 20.0
        if home_g is None:
            home_g = 20.0
    elif rest or home_g is None:
        ob, g, line, ee_home, reused = route_from_ee(home_pt, pts, rest, home_g is None)
        home_g = home_g if home_g is not None else ee_home
    t_ee = time.time() - t1
    for i, (o, gr, ol) in in_area.items():
        ob[i], g[i], line[i] = o, gr, ol
    for i, gr in local.items():   # Open Buildings is not checked inside the city here
        g[i] = gr
    for p, o, gr, ol in zip(pts, ob, g, line):
        p["ob"], p["ground"], p["ob_line"] = o, gr, ol
    t1 = time.time()
    add_city(pts)
    city_line = city_on_line(wps, pts)
    t_city = time.time() - t1
    print(f"Route check times: {n} samples ({total / 1000:.1f} km): {len(local)} with local ground, "
          f"{len(in_area)} in downloaded areas ({t_area:.1f} s), "
          + (f"{len(rest)} made up (testing)" if fake else
             f"{len(rest)} from Earth Engine ({reused} of them reused from the last check, {t_ee:.1f} s)")
          + f"; city buildings {t_city:.1f} s; "
          f"total {time.time() - t0:.1f} s")
    return {"wps": wps, "pts": pts, "total": total, "home": home_g, "home_pt": home_pt,
            "city_line": city_line, "edit_wps": editable,
            "rth": any(it["action"] == "RTH" for it in mio.selected(document, mission)),
            "corridor": CORRIDOR_M, "local_pts": len(local), "area_pts": len(in_area),
            "fake": fake, "preset": P.name(), "ground_src": GROUND,
            "city": CITY.source if CITY else None, "mission": mission, "missions": len(mio.segments(document))}


# ------------------------------------------------------------- line of sight
def ray_geom(h0, tg):
    kx = 111320 * math.cos(math.radians(h0["lat"]))
    dx, dy = wrap_lon(tg["lon"] - h0["lon"]) * kx, (tg["lat"] - h0["lat"]) * 110574
    d = math.hypot(dx, dy)
    return {"D": d, "brg": math.degrees(math.atan2(dx, dy)),
            "ax": kx * dx / d if d else 0, "ay": 110574 * dy / d if d else 0}


def plan_heights(wps, pts, alt_mode="auto", home_alt=None, home_g=None):
    """(home antenna m ASL, planned m ASL per route sample), as the page works them out;
    (None, None) when the ground at home is not known."""
    hg = home_g if home_g is not None else home_alt
    ha = home_alt if home_alt is not None else hg
    if hg is None or ha is None:
        return None, None
    mode = alt_mode if alt_mode in ("auto", "rel", "asl") else "auto"
    asl = [w["alt"] if (mode == "asl" or (mode == "auto" and (w["p3"] & 1))) else hg + w["alt"] for w in wps]
    plan = np.array([asl[p["leg"]] + (asl[p["leg"] + 1] - asl[p["leg"]]) * p["t"] for p in pts])
    return ha + HOME_AGL, plan


def roof_grid(h0, xy, cell=50.0):
    """Tallest roof (m above sea level) per cell around home and the route, from the city data;
    inf where it is not known (outside full city coverage or no ground), so rays stay dense there."""
    import rays
    from city import Local
    loc = Local(h0["lat"], h0["lon"])
    w = P["los_half_w"]
    x0, y0 = np.minimum(xy.min(0), 0) - 100
    x1, y1 = np.maximum(xy.max(0), 0) + 100
    nx, ny = int((x1 - x0) // cell) + 1, int((y1 - y0) // cell) + 1
    # Coordinates, masks and intermediate heights coexist. Stop before allocating any grid.
    # The estimate runs concurrently with the check and Windows x86 has limited address space.
    if nx * ny > (750_000 if struct.calcsize("P") == 4 else 2_000_000):
        return None
    cxs = x0 + (np.arange(nx) + 0.5) * cell
    cys = y0 + (np.arange(ny) + 0.5) * cell
    gx, gy = np.meshgrid(cxs, cys)
    lon, lat = loc.lon0 + gx.ravel() / loc.kx, loc.lat0 + gy.ravel() / loc.ky
    ground = ground_at(lon, lat).reshape(ny, nx)
    cov = CITY.coverage_many(lon, lat).reshape(ny, nx)
    roof = np.where((cov == 2) & ~np.isnan(ground), ground, np.inf)
    e = rays.edges_for(CITY)
    bx0, bx1 = (e.box[:, 0] - loc.lon0) * loc.kx, (e.box[:, 1] - loc.lon0) * loc.kx
    by0, by1 = (e.box[:, 2] - loc.lat0) * loc.ky, (e.box[:, 3] - loc.lat0) * loc.ky
    sel = (bx1 >= x0) & (bx0 <= x1) & (by1 >= y0) & (by0 <= y1)
    j0 = np.clip(((bx0[sel] - w - x0) // cell).astype(int), 0, nx - 1)
    j1 = np.clip(((bx1[sel] + w - x0) // cell).astype(int), 0, nx - 1)
    i0 = np.clip(((by0[sel] - w - y0) // cell).astype(int), 0, ny - 1)
    i1 = np.clip(((by1[sel] + w - y0) // cell).astype(int), 0, ny - 1)
    h = e.h[sel]
    flat = np.where(np.isfinite(roof), roof, -np.inf).ravel()
    gflat = np.nan_to_num(ground, nan=-np.inf).ravel()
    for di in range(int((i1 - i0).max(initial=0)) + 1):
        for dj in range(int((j1 - j0).max(initial=0)) + 1):
            m = (i0 + di <= i1) & (j0 + dj <= j1)
            k = (i0[m] + di) * nx + (j0[m] + dj)
            np.maximum.at(flat, k, gflat[k] + h[m])
    roof = np.where(np.isfinite(roof), flat.reshape(ny, nx), np.inf)
    return roof, x0, y0, cell


def danger_reach(grid, xy, A, B):
    """For each route sample: farthest distance from home where a roof + Fresnel zone + 2 m can
    reach the line from home (A m ASL) to the aircraft (B m ASL). docs/v0.5/ADAPTIVE_RAYS.md."""
    roof, x0, y0, cell = grid
    D = np.hypot(xy[:, 0], xy[:, 1])
    out = np.zeros(len(xy))
    for s in range(0, len(xy), 500):
        sl = slice(s, s + 500)
        d = D[sl]
        n = np.maximum((d / 10).astype(int), 0) + 2
        owner = np.repeat(np.arange(len(d)), n)
        k = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
        r = np.minimum(k * 10.0, np.repeat(d, n))
        dd = np.maximum(np.repeat(d, n), 1e-9)
        xs = np.repeat(xy[sl, 0], n) * r / dd
        ys = np.repeat(xy[sl, 1], n) * r / dd
        i = np.clip(((ys - y0) // cell).astype(int), 0, roof.shape[0] - 1)
        j = np.clip(((xs - x0) // cell).astype(int), 0, roof.shape[1] - 1)
        fres = np.sqrt(LAM_MAX * r * np.maximum(dd - r, 0) / dd)
        z = A + (np.repeat(B[sl], n) - A) * r / dd
        hit = roof[i, j] + fres + 2.0 >= z
        reach = np.zeros(len(d))
        np.maximum.at(reach, owner[hit], r[hit] + 10.0)
        out[sl] = np.minimum(reach, d)
    return out


def ray_lengths(h0, pts):
    """Distance from home to every route sample, metres (as ray_geom)."""
    kx = 111320 * math.cos(math.radians(h0["lat"]))
    lon = np.array([p["lon"] for p in pts])
    lat = np.array([p["lat"] for p in pts])
    delta = lon - h0["lon"]
    delta = np.where(np.abs(delta) > 180, (delta + 180) % 360 - 180, delta)
    return np.hypot(delta * kx, (lat - h0["lat"]) * 110574)


def rays_work(Dall, rays_):
    """Steps along these rays (as los_work), for the work limit."""
    D = Dall[np.asarray(rays_, int)]
    D = D[D > 2 * LOS_IGNORE_M]
    return int(np.maximum(1, np.ceil(D / P["bin_m"] - 1e-9)).sum())


def make_rays(h0, pts, total, A=None, plan=None):
    """Route samples that get a line-of-sight ray, and how they were chosen.
    Uniform: one every los_step_m (wider when the route is longer than the preset's length,
    smoothly). Adaptive: where the view from home changes enough (ADAPTIVE_RAYS.md).
    Automatic (fit_work): rays spread only as much as needed to stay within WORK_LIMIT."""
    if not pts:
        return [], {"adaptive": False, "factor": 1.0, "step_m": P["los_step_m"], "uniform": 0}
    from city import Local
    G, cap = P["los_step_m"], P["los_max_rays"]
    fit = P["fit_work"]
    Dall = ray_lengths(h0, pts) if fit else None
    d = np.array([p["d"] for p in pts])
    must = {0, len(pts) - 1} | {i for i, p in enumerate(pts) if p["t"] == 1}   # every waypoint
    uniform = int(total // G) + 1
    info = {"uniform": uniform}
    adaptive = bool(P["adaptive"] and A is not None and plan is not None and CITY and CITY.ground is not None)
    if adaptive:
        loc = Local(h0["lat"], h0["lon"])
        xy = np.array([((p["lon"] - loc.lon0) * loc.kx, (p["lat"] - loc.lat0) * loc.ky) for p in pts])
        grid = roof_grid(h0, xy)
        if grid is None:
            info["grid_limited"] = True
            adaptive = False
    if adaptive:
        B = plan - P["adaptive_alt_margin_m"]
        reach = danger_reach(grid, xy, A, B)
        th = np.arctan2(xy[:, 0], xy[:, 1])
        D = np.maximum(np.hypot(xy[:, 0], xy[:, 1]), 1.0)
        slope = (B - A) / D
        W = P["los_half_w"]
        def select(f):
            gl, gv, smax = G * f, P["adaptive_vertical_m"] * f, max(P["adaptive_max_gap_m"] * f, G * f)
            rays_, last = [0], 0
            for j in range(1, len(pts)):
                dth = abs((th[j] - th[last] + math.pi) % (2 * math.pi) - math.pi)
                rd = max(reach[j], reach[last])
                near = reach[j] >= D[j] - 30 or reach[last] >= D[last] - 30
                gap = d[j] - d[last]
                if ((near and gap > gl) or rd * dth > gl or rd * abs(slope[j] - slope[last]) > gv
                        or max(D[j], D[last]) * dth > max(2 * W - 5, gl) or gap > smax):
                    k = j - 1 if j - 1 > last else j
                    rays_.append(k)
                    last = k
                elif j in must:
                    rays_.append(j)
                    last = j
            return sorted(set(rays_) | must)

        def fits(rays_):
            return len(rays_) <= cap * 1.02 and (not fit or rays_work(Dall, rays_) <= WORK_LIMIT)

        f, low = 1.0, None
        for _ in range(8):
            rays_ = select(f)
            if fits(rays_) or f > 1e4:
                break
            low = f
            over = rays_work(Dall, rays_) / WORK_LIMIT if fit else 0
            f *= max(len(rays_) / cap, over) * 1.05
        if low is not None and fit and f <= 1e4:
            # the steps above overshoot (adaptive rays do not thin out evenly): narrow it down, so
            # the rays are only as far apart as the work limit needs
            high, best = f, rays_
            for _ in range(6):
                mid = (low + high) / 2
                got = select(mid)
                if fits(got):
                    high, best = mid, got
                else:
                    low = mid
            f, rays_ = high, best
        info.update(adaptive=True, factor=round(f, 3), step_m=round(G * f, 2), widened=bool(fit and f > 1.0001))
        return rays_, info
    spacing = max(G, total / cap) if cap else G

    def pick_at(spacing):
        want = np.arange(0, total + 1e-9, spacing)
        near_idx = np.clip(np.searchsorted(d, want), 0, len(pts) - 1)
        prev = np.clip(near_idx - 1, 0, len(pts) - 1)
        pick = np.where(np.abs(d[prev] - want) < np.abs(d[near_idx] - want), prev, near_idx)
        return sorted(set(pick.tolist()) | must)
    rays_ = pick_at(spacing)
    if fit and rays_work(Dall, rays_) > WORK_LIMIT:
        low = high = spacing
        while rays_work(Dall, pick_at(high)) > WORK_LIMIT and high < total + G:
            low, high = high, high * 1.5
        for _ in range(8):   # the smallest spacing (within ~1 %) that fits the work limit
            mid = (low + high) / 2
            if rays_work(Dall, pick_at(mid)) <= WORK_LIMIT:
                high = mid
            else:
                low = mid
        spacing = high
        rays_ = pick_at(spacing)
    info.update(adaptive=False, factor=round(spacing / G, 3), step_m=round(spacing, 2),
                widened=bool(fit and spacing > G * 1.0001))
    return rays_, info


def query_los_ee(h0, pts, items, note=None):
    """Earth Engine, per ray: max Open Buildings obstacle and ground per bin_m step along it.
    items: [(j, D)]. Returns {j: (ob per step, ground per step)} (NaN where no pixel)."""
    import ee

    _, obstacle, ground = layers()
    lon0, lat0 = h0["lon"], h0["lat"]
    bm, half_w, scale = P["bin_m"], P["los_half_w"], P["los_scale"]   # read here, for the threads
    nbins = {j: n_bins(D) for j, D in items}
    out = {}
    chunks = [items[k:k + EE_CHUNK] for k in range(0, len(items), EE_CHUNK)]
    if note:
        note("Earth Engine", 0, len(chunks))

    def one(chunk):
        return ask_split(ask, chunk)

    def ask(chunk):
        feats = []
        for j, D in chunk:
            g = ray_geom(h0, pts[j])
            feats.append(ee.Feature(
                ee.Geometry.LineString([[lon0, lat0], [pts[j]["lon"], pts[j]["lat"]]])
                .buffer(half_w, 1), {"j": j, "D": D, "ax": g["ax"], "ay": g["ay"]}))

        def per_ray(f):
            f = ee.Feature(f)
            d = ee.Number(f.get("D"))
            px = ee.Image.pixelLonLat()
            d1 = (px.select("longitude").subtract(lon0).multiply(ee.Number(f.get("ax")))
                  .add(px.select("latitude").subtract(lat0).multiply(ee.Number(f.get("ay"))))
                  .clamp(0, d))
            b = d1.divide(bm).floor().int().rename("b")
            r = obstacle.addBands(ground).addBands(b).reduceRegion(
                reducer=ee.Reducer.max().repeat(2).group(groupField=2, groupName="b"),
                geometry=f.geometry(), scale=scale, maxPixels=1e9, tileScale=4)
            return ee.Feature(None, {"j": f.get("j"), "g": r.get("groups")})

        res = ee.FeatureCollection(feats).map(per_ray)
        return ee.Dictionary({"j": res.aggregate_array("j"), "g": res.aggregate_array("g")}).getInfo()
    # several requests at once (config.ini [performance] ee_parallel)
    answers = run_parallel(one, chunks, ee_parallel(), done=note and (lambda m: note("Earth Engine", m, len(chunks))))
    for res in answers:
        for j, gr in zip(res["j"], res["g"]):
            j = int(j)
            nb = nbins[j]
            ob, gd = np.full(nb, np.nan), np.full(nb, np.nan)
            for o in gr or []:
                k, mx = int(o["b"]), o.get("max")
                if mx and 0 <= k < nb and mx[0] is not None and mx[1] is not None:
                    ob[k], gd[k] = mx[0], mx[1]
            out[j] = (ob, gd)
    return out


def n_bins(D):
    return max(1, int(math.ceil(D / P["bin_m"] - 1e-9)))


def local_ground_bins(h0, tg, D):
    """Ground per bin_m step along a ray from the city ground file (max across the strip).
    One ray at a time: the reference for local_ground_bins_many() (test/test_threads.py)."""
    bm, w = P["bin_m"], P["los_half_w"]
    nb = n_bins(D)
    kx = 111320 * math.cos(math.radians(h0["lat"]))
    ux, uy = (tg["lon"] - h0["lon"]) * kx / max(D, 1e-9), (tg["lat"] - h0["lat"]) * 110574 / max(D, 1e-9)
    step = min(bm, 10.0)
    r = np.arange(0, D + step, step)
    r[-1] = min(r[-1], D)
    offs = np.linspace(-w, w, 5)
    rr = np.tile(r, len(offs))
    ss = np.repeat(offs, len(r))
    x, y = rr * ux - ss * uy, rr * uy + ss * ux
    g = ground_at(h0["lon"] + x / kx, h0["lat"] + y / 110574)
    out = np.full(nb, -np.inf)
    k = np.minimum((rr / bm).astype(int), nb - 1)
    np.maximum.at(out, k, np.nan_to_num(g, nan=-np.inf))
    # a step at a bin end belongs to both bins
    k2 = np.clip(np.ceil(rr / bm - 1e-9).astype(int) - 1, 0, nb - 1)
    np.maximum.at(out, k2, np.nan_to_num(g, nan=-np.inf))
    return np.where(np.isfinite(out), out, np.nan)


def ray_full_city(h0, tg, D):
    """True when every part of the ray is inside full city coverage."""
    n = max(2, int(D / 50) + 2)
    f = np.linspace(0, 1, n)
    cov = CITY.coverage_many(h0["lon"] + (tg["lon"] - h0["lon"]) * f, h0["lat"] + (tg["lat"] - h0["lat"]) * f)
    return bool((cov == 2).all())


def profile_heights(values, decimetres=False):
    """Encode measured heights, retaining missing terrain runs as JSON null."""
    measured = np.isfinite(values)
    if decimetres:
        values = np.rint(np.where(measured, values, 0) * 10).astype(np.int64)
    out = values.tolist()
    for i in np.flatnonzero(~measured):
        out[i] = None
    return out


def build_profiles(h0, tg, D, city_prof, g_bins, ob_bins, all_city=False):
    """Three obstacle profiles for one ray: city, ob (Open Buildings), max, as runs of equal
    height: {name: [[distances], [heights]]} (start and end of every run, metres from home).
    One ray at a time: the reference for build_profiles_many(), which the check uses."""
    bm = P["bin_m"]
    nb = n_bins(D)
    lo = np.arange(nb) * bm
    hi = np.minimum(lo + bm, D)
    g = np.asarray(g_bins, float)
    ob = np.asarray(ob_bins, float)
    ob = np.where(np.isnan(ob), g, ob)
    c = np.full(nb, np.nan)
    if city_prof is not None and len(city_prof[2]):
        s, e, h = city_prof
        k0 = np.clip((s / bm).astype(int), 0, nb - 1)
        k1 = np.clip(np.maximum(np.ceil(e / bm - 1e-9).astype(int) - 1, k0), 0, nb - 1)
        cnt = k1 - k0 + 1
        kk = np.repeat(k0, cnt) + (np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt))
        cm = np.full(nb, -np.inf)
        np.maximum.at(cm, kk, np.repeat(h, cnt))
        c = np.where(np.isfinite(cm), cm, np.nan)
    c = g + c
    cg = np.where(np.isnan(c), g, c)
    if all_city:
        cov = np.full(nb, 2)
    elif CITY:
        f = np.concatenate((lo, (lo + hi) / 2, hi)) / D if D else np.zeros(3 * nb)
        cov3 = CITY.coverage_many(h0["lon"] + (tg["lon"] - h0["lon"]) * f,
                                  h0["lat"] + (tg["lat"] - h0["lat"]) * f).reshape(3, -1)
        cov = np.where((cov3 == 2).all(axis=0), 2, np.where((cov3 == 0).all(axis=0), 0, 1))
    else:
        cov = np.zeros(nb, int)
    mx = np.maximum(np.maximum(ob, g), cg)
    vals = {"ob": ob, "max": mx, "city": np.where(cov == 2, np.maximum(g, cg), np.where(cov == 1, mx, ob))}
    out = {}
    for k, H in vals.items():
        H = np.where(np.isfinite(g), np.round(H, 1), -np.inf)
        cut = np.flatnonzero(H[1:] != H[:-1]) + 1
        st, en = np.r_[0, cut], np.r_[cut, nb]
        dd = np.column_stack((lo[st], hi[en - 1])).ravel()
        out[k] = [np.round(dd, 1).tolist(), profile_heights(np.repeat(H[st], 2))]
    return out


# ------------------------------------------------------- many rays at once (threads)
CHUNK_POINTS = 1_000_000   # ground look-ups per batch of rays: keeps memory small, and one batch per thread


def ee_parallel():
    """Earth Engine requests at the same time: config.ini [performance] ee_parallel."""
    return max(1, int(los_settings.value("performance", "ee_parallel") or 1))


def threads():
    """Processor threads for the line of sight: config.ini [performance] threads, 0 = one per core (up to 8)."""
    n = int(los_settings.value("performance", "threads") or 0)
    return n if n > 0 else max(1, min(8, os.cpu_count() or 1))


# ---------------------------------------------- Earth Engine: busy errors and how many at once
# Earth Engine refuses work over a project's limits: "Too many concurrent aggregations" (a fixed
# limit: every ray of a chunk is one aggregation) and "HTTP 429: Too Many Requests" (concurrent
# requests). The route check and the line of sight can run at the same time, so one limiter
# counts all requests of this app; a busy answer halves it (down to 1) and the request is tried
# again after a growing wait; each success lets it grow back by one, up to [performance] ee_parallel.
EE_BUSY = ("too many concurrent", "too many requests", "rate limit exceeded", "quota exceeded")
# "429" only as the HTTP status itself: as plain text it also turns up in project IDs, asset names and
# numbers, and a real error (permission denied...) would then be retried for minutes
EE_429 = re.compile(r"(httperror|http error|status|code)\W{0,3}429\b", re.I)
EE_WAITS = (2, 4, 8, 16, 30, 60)   # s between tries of one request (then the error is raised)
# A daily limit (the project's "EECU-time per day" quota, set in the Cloud console) also comes as
# 429, but waiting minutes does not help: retried with split chunks it took ~8 min to show the error.
EE_DAILY = ("daily_eecu", "per day", "daily")


def ee_busy(error):
    """Is this Earth Engine error "too busy, try again later" (not a mistake in the request)?"""
    status = getattr(getattr(error, "resp", None), "status", None)   # googleapiclient HttpError
    text = str(error)
    low = text.lower()
    if any(t in low for t in EE_DAILY):
        return False
    return status in (429, "429") or bool(EE_429.search(text)) or any(t in low for t in EE_BUSY)


class EELimit:
    """How many Earth Engine requests this app may have running at once (shared by all checks)."""

    def __init__(self):
        self.cond = threading.Condition()
        self.running = 0
        self.cap = None
        self.ok = 0
        self.busy = 0   # busy answers seen (terminal line, tests)

    def top(self):
        return ee_parallel()

    def __enter__(self):
        with self.cond:
            if self.cap is None:
                self.cap = self.top()
            while self.running >= min(self.cap, self.top()):
                self.cond.wait(1)
            self.running += 1
        return self

    def __exit__(self, kind, error, tb):
        with self.cond:
            self.running -= 1
            if error is None:
                self.ok += 1
                if self.ok >= 3 and self.cap < self.top():
                    self.cap, self.ok = self.cap + 1, 0
            elif ee_busy(error):
                self.busy += 1
                self.cap, self.ok = max(1, min(self.cap, self.top()) // 2), 0
            self.cond.notify_all()
        return False


EE_LIMIT = EELimit()


def ee_call(fn, sleep=time.sleep):
    """fn() (one Earth Engine request) within the shared limit; tried again on busy answers."""
    for wait in EE_WAITS + (None,):
        try:
            with EE_LIMIT:
                return fn()
        except Exception as error:   # ee.EEException, or an HTTP error from the client library
            if wait is None or not ee_busy(error):
                raise
            print(f"Earth Engine busy ({str(error)[:80]}): trying again in {wait} s, "
                  f"{EE_LIMIT.cap} request(s) at a time", flush=True)
            sleep(wait * (0.75 + random.random() / 2))


def ask_split(ask, chunk, call=None):
    """ask(chunk) -> {"j": [...], "g": [...]} through ee_call(); when Earth Engine stays too busy
    for it, split the chunk in half and ask each (each ray is one aggregation: fewer at once)."""
    call = call or ee_call
    try:
        return call(lambda: ask(chunk))
    except Exception as error:
        if len(chunk) < 2 * MIN_EE_CHUNK or not ee_busy(error):
            raise
        half = len(chunk) // 2
        a, b = ask_split(ask, chunk[:half], call), ask_split(ask, chunk[half:], call)
        return {"j": a["j"] + b["j"], "g": a["g"] + b["g"]}


def run_parallel(fn, jobs, workers, done=None):
    """fn(job) for every job, on up to `workers` threads, results in order. numpy works on big
    arrays without holding Python's lock, so the batches really run at the same time.
    done(n) is called in this thread as jobs finish (progress; it may raise to stop)."""
    if workers <= 1 or len(jobs) <= 1:
        out = []
        for n, job in enumerate(jobs):
            out.append(fn(job))
            if done:
                done(n + 1)
        return out
    name, values = P.name(), P.values()   # the precision is per thread: the workers get this request's

    def call(job):
        P._local.name, P._local.values = name, values
        return fn(job)
    with ThreadPoolExecutor(min(workers, len(jobs))) as ex:
        futures = [ex.submit(call, job) for job in jobs]
        try:
            for n, f in enumerate(futures):
                f.result()
                if done:
                    done(n + 1)
        except BaseException:
            for f in futures:
                f.cancel()
            raise
        return [f.result() for f in futures]


def _ray_index(counts):
    """For element counts per ray: (ray of each element, its position within the ray)."""
    counts = np.asarray(counts).astype(np.intp)   # np.repeat needs the index type (32-bit: int32)
    ray = np.repeat(np.arange(len(counts)), counts)
    pos = np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts)
    return ray, pos


def bins_of(Ds):
    """n_bins() for many rays: (bins per ray, where each ray's bins start in one long array)."""
    nb = np.maximum(1, np.ceil(np.asarray(Ds, float) / P["bin_m"] - 1e-9).astype(np.int64))
    return nb, np.cumsum(nb) - nb


def local_ground_bins_many(h0, tgs, Ds):
    """local_ground_bins() for many rays at once, the same numbers: all rays' bins in a row."""
    bm, w = P["bin_m"], P["los_half_w"]
    Ds = np.asarray(Ds, float)
    nb, starts = bins_of(Ds)
    kx = 111320 * math.cos(math.radians(h0["lat"]))
    tlon = np.array([t["lon"] for t in tgs], float)
    tlat = np.array([t["lat"] for t in tgs], float)
    Dm = np.maximum(Ds, 1e-9)
    ux, uy = (tlon - h0["lon"]) * kx / Dm, (tlat - h0["lat"]) * 110574 / Dm
    step = min(bm, 10.0)
    nr = np.ceil((Ds + step) / step).astype(np.int64)   # len(np.arange(0, D + step, step))
    ray, pos = _ray_index(nr)
    r = pos * step
    end = pos == nr[ray] - 1
    r[end] = np.minimum(r[end], Ds[ray[end]])
    offs = np.linspace(-w, w, 5)
    rr = np.tile(r, len(offs))
    ss = np.repeat(offs, len(r))
    rx = np.tile(ray, len(offs))
    x, y = rr * ux[rx] - ss * uy[rx], rr * uy[rx] + ss * ux[rx]
    g = np.nan_to_num(ground_at(h0["lon"] + x / kx, h0["lat"] + y / 110574), nan=-np.inf)
    out = np.full(int(nb.sum()), -np.inf)
    last = nb[rx] - 1
    np.maximum.at(out, np.minimum((rr / bm).astype(int), last) + starts[rx], g)
    # a step at a bin end belongs to both bins
    np.maximum.at(out, np.clip(np.ceil(rr / bm - 1e-9).astype(int) - 1, 0, last) + starts[rx], g)
    return np.where(np.isfinite(out), out, np.nan)


class RawJSON(str):
    """A ray's profile already written as JSON text. A long check holds millions of runs: as
    Python lists of floats they took about 10x the memory of their text (a 25 km route outside
    the city data: 4.7 GB, the app was killed at 50 km). los_json_chunks() writes them as they are."""
    __slots__ = ()


def los_json_chunks(result):
    """A line_of_sight() result as JSON text, piece by piece: the same text json.dumps gives,
    without one giant string or a copy of the profiles."""
    head = json.dumps({k: v for k, v in result.items() if k != "prof"}, separators=(",", ":"))
    yield (head[:-1] + "," if head != "{}" else "{") + '"prof":{'
    for n, (name, table) in enumerate(result.get("prof", {}).items()):
        yield ("," if n else "") + json.dumps(str(name)) + ":{"
        for m, (j, v) in enumerate(table.items()):
            yield ("," if m else "") + json.dumps(str(j)) + ":" + (
                v if isinstance(v, RawJSON) else json.dumps(v, separators=(",", ":")))
        yield "}"
    yield "}}"


def v3_to_v2(x):
    """A "v": 3 profile [[boundaries], [heights]] (whole decimetres) as v2 [[start, end of each
    run], [height twice]] in metres (0 and v2 profiles as they are): tests and tools."""
    if isinstance(x, str):
        x = json.loads(x)
    if not x or len(x[0]) != len(x[1]) + 1:
        return x
    b, h = [v / 10 for v in x[0]], [None if v is None else v / 10 for v in x[1]]
    return [[v for k in range(len(h)) for v in (b[k], b[k + 1])], [v for v in h for _ in (0, 1)]]


def build_profiles_many(h0, tgs, Ds, city_profs, g_all, ob_all, all_city=False, as_json=False):
    """build_profiles() for many rays at once, the same numbers. g_all, ob_all: every ray's bins
    in a row (NaN = no pixel). Returns one {name: [[d...], [H...]]} per ray (v2, as build_profiles);
    as_json: each as RawJSON text in the "v": 3 form [[boundaries...], [heights...]], whole
    decimetres (what line_of_sight() keeps: a small part of the memory, under half the text)."""
    bm = P["bin_m"]
    Ds = np.asarray(Ds, float)
    n = len(Ds)
    nb, starts = bins_of(Ds)
    tot = int(nb.sum())
    ray, k = _ray_index(nb)
    lo = k * bm
    hi = np.minimum(lo + bm, Ds[ray])
    g = np.asarray(g_all, float)
    ob = np.asarray(ob_all, float)
    ob = np.where(np.isnan(ob), g, ob)
    cm = np.full(tot, -np.inf)
    have = [(r, p) for r, p in enumerate(city_profs) if p is not None and len(p[2])]
    if have:
        R = np.concatenate([np.full(len(p[2]), r) for r, p in have])
        S = np.concatenate([np.asarray(p[0], float) for _, p in have])
        E = np.concatenate([np.asarray(p[1], float) for _, p in have])
        H = np.concatenate([np.asarray(p[2], float) for _, p in have])
        last = nb[R] - 1
        k0 = np.clip((S / bm).astype(int), 0, last)
        k1 = np.clip(np.maximum(np.ceil(E / bm - 1e-9).astype(int) - 1, k0), 0, last)
        cnt = (k1 - k0 + 1).astype(np.intp)
        kk = np.repeat(k0 + starts[R], cnt) + (np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt))
        np.maximum.at(cm, kk, np.repeat(H, cnt))
    c = g + np.where(np.isfinite(cm), cm, np.nan)
    cg = np.where(np.isnan(c), g, c)
    if all_city:
        cov = np.full(tot, 2)
    elif CITY:
        D = Ds[ray]
        lon_d, lat_d = (np.array([t[key] for t in tgs], float) - h0[key] for key in ("lon", "lat"))
        f = np.concatenate((lo, (lo + hi) / 2, hi)) / np.tile(D, 3)
        cov3 = CITY.coverage_many(h0["lon"] + np.tile(lon_d[ray], 3) * f,
                                  h0["lat"] + np.tile(lat_d[ray], 3) * f).reshape(3, -1)
        cov = np.where((cov3 == 2).all(axis=0), 2, np.where((cov3 == 0).all(axis=0), 0, 1))
    else:
        cov = np.zeros(tot, int)
    mx = np.maximum(np.maximum(ob, g), cg)
    vals = {"ob": ob, "max": mx, "city": np.where(cov == 2, np.maximum(g, cg), np.where(cov == 1, mx, ob))}
    out = [{} for _ in range(n)]
    # No buildings from the city, and the obstacle already includes terrain.
    # Encode a single table only when all three sources provably coincide.
    shared = as_json and not CITY and not have and np.array_equal(ob, mx, equal_nan=True)
    for name, H in ({"city": ob} if shared else vals).items():
        H = np.where(np.isfinite(g), np.round(H, 1), -np.inf)
        cut = np.ones(tot, bool)
        cut[1:] = H[1:] != H[:-1]
        cut[starts] = True                       # a run never goes on into the next ray
        st = np.flatnonzero(cut)
        en = np.r_[st[1:], tot]
        first = np.searchsorted(st, starts).tolist() + [len(st)]
        if as_json:
            # "v": 3, per ray [boundaries, heights] in whole decimetres: each run's start, then the
            # ray's end; one height per run. A run ends where the next one starts, so this is v2's
            # [[d...], [H...]] (start and end of every run, its height twice) in half the numbers, and
            # whole numbers are written 4x faster than decimals. The page divides by 10: the same
            # values np.round(x, 1) gives (it is rint(10 x) / 10).
            bb = np.rint(lo[st] * 10).astype(np.int64).tolist()
            ends = np.rint(hi[starts + nb - 1] * 10).astype(np.int64).tolist()
            hs = profile_heights(H[st], decimetres=True)
            for r in range(n):
                a, b = first[r], first[r + 1]
                out[r][name] = RawJSON(json.dumps([bb[a:b] + [ends[r]], hs[a:b]], separators=(",", ":")))
            continue
        dd = np.round(np.column_stack((lo[st], hi[en - 1])).ravel(), 1).tolist()
        hh = profile_heights(np.repeat(H[st], 2))
        for r in range(n):
            a, b = 2 * first[r], 2 * first[r + 1]
            out[r][name] = [dd[a:b], hh[a:b]]
    if shared:
        for result in out:
            result.update(ob=result["city"], max=result["city"])
    return out


def chunks_of(items, Ds_of=lambda it: it[1]):
    """Rays in batches of about CHUNK_POINTS ground look-ups (5 across the strip every 5 m)."""
    out, cur, size = [], [], 0
    for it in items:
        cur.append(it)
        size += 5 * (int(Ds_of(it) / 5) + 2)
        if size >= CHUNK_POINTS:
            out.append(cur)
            cur, size = [], 0
    if cur:
        out.append(cur)
    return out


def los_work(items):
    """Steps along all rays (the Custom work limit)."""
    return sum(n_bins(D) for _, D in items)


def line_of_sight(text, fake=False, home=None, progress=None, alt_mode="auto", home_alt=None, home_g=None, mission=1):
    """progress(stage, done, total) is called while it works (for the page); it may raise to
    stop the work. alt_mode / home_alt / home_g: the page's altitude mode, home altitude and
    ground at home (for adaptive rays; the ground file is used when they are missing)."""
    import rays
    note = progress or (lambda *a: None)
    v, warnings = los_settings.get()
    t0 = time.time()
    h0, wps, _ = read_route(text, mission, home)
    pts, total = sample_route(wps)
    check_extent(h0, wps)
    note("choosing rays", 0, 0)
    hg = home_g if home_g is not None else home_ground(h0)
    A, plan = plan_heights(wps, pts, alt_mode, home_alt, hg)
    chosen, info = make_rays(h0, pts, total, A, plan)
    items = []
    for j in chosen:
        D = ray_geom(h0, pts[j])["D"]
        if D > 2 * LOS_IGNORE_M:
            items.append((j, D))
    work = los_work(items)
    if work > WORK_LIMIT:
        raise ValueError(f"This check would need {work / 1e6:.0f} million steps along the rays; the limit is "
                         f"{WORK_LIMIT / 1e6:.0f} million. Use larger steps (config.ini [custom_preset]) "
                         "or a lower precision.")
    t_choose = time.time() - t0
    # rays the last checks already worked out (same home, same end, same settings and data):
    # after a waypoint edit only the rays next to it are new
    reused, keys = {}, {}
    if not fake:
        data_at_start = dataset_stamp()
        ns = (data_at_start, P["bin_m"], P["los_half_w"], P["los_scale"], LOS_IGNORE_M,
              v["performance", "ray_device"], v["performance", "gpu_precision"], point_key(h0))
        keys = {j: ns + (point_key(pts[j]),) for j, _ in items}
        reused = LOS_MEMO.get_many(keys)
    all_items, items = items, [(j, D) for j, D in items if j not in reused]
    local = set()
    if inside_city_local():
        local = {j for j, D in items if ray_full_city(h0, pts[j], D)}
    ee_items = [(j, D) for j, D in items if j not in local]
    t1 = time.time()
    area_bins = {}
    if not fake and ee_items:   # rays inside a downloaded area (areas.py): no Earth Engine for them
        import areas
        note("downloaded area", 0, len(ee_items))
        # progress after each batch: also where a newer check from the same page stops this one
        area_bins = areas.los(h0, pts, ee_items, P["bin_m"], P["los_half_w"], GROUND,
                              run_parallel, threads(), progress=lambda d, t: note("downloaded area", d, t))
        ee_items = [(j, D) for j, D in ee_items if j not in area_bins]
    t_area = time.time() - t1
    t1 = time.time()
    if fake:
        rnd = random.Random(2)
        ee_bins = {}
        for j, D in ee_items:   # made-up "Open Buildings": ground 20 m, a building every 35 m
            ob = np.full(n_bins(D), 20.0)
            ob[3::7] = 20 + 30 * rnd.random()
            ee_bins[j] = (ob, np.full(n_bins(D), 20.0))
    elif ee_items:
        ee_bins = query_los_ee(h0, pts, ee_items, note)
    else:
        ee_bins = {}
    ee_bins.update(area_bins)
    area_ray_ids = set(area_bins)
    del area_bins   # profile batches release the grid arrays as they consume ee_bins
    t_ee = time.time() - t1
    t2 = time.time()
    workers = threads()
    device = v["performance", "ray_device"]
    stats = {}
    city_profs = {}
    if CITY and items:
        note("rays", 0, len(items))
        if device == "shapely":
            area = CITY.area(h0, [pts[j]["lon"] for j, _ in items], [pts[j]["lat"] for j, _ in items], P["los_half_w"])
            for n, (j, D) in enumerate(items):
                if n % 50 == 0:
                    note("rays", n, len(items))
                city_profs[j] = CITY.ray_profile(h0, pts[j], P["los_half_w"], area=area)
            stats["device"] = "processor (shapely, as 0.45)"
        else:
            got = rays.profiles(CITY, h0, [(pts[j]["lon"], pts[j]["lat"]) for j, _ in items], P["los_half_w"],
                                device, v["performance", "gpu_name"], v["performance", "gpu_precision"], stats,
                                threads=workers, tick=lambda: note("rays", 0, len(items)))
            city_profs = {j: g for (j, _), g in zip(items, got)}
        note("rays", len(items), len(items))
    t_rays = time.time() - t2
    t3 = time.time()
    prof = {"city": {}, "ob": {}, "max": {}}
    suspects = [s for j, _ in items for s in [city_profs.get(j, (None, None))[1]] if s]

    def batch(chunk):
        """Profiles of one batch of rays, all local or all from Earth Engine (one thread)."""
        Ds = [D for _, D in chunk]
        tgs = [pts[j] for j, _ in chunk]
        cps = [city_profs.get(j, (None, None))[0] for j, _ in chunk]
        if chunk[0][0] in local:
            gb = local_ground_bins_many(h0, tgs, Ds)
            return build_profiles_many(h0, tgs, Ds, cps, gb, np.full(len(gb), np.nan), all_city=True,
                                       as_json=True)
        # taken out as used: the bins of all rays are the largest thing a long check holds
        got = [ee_bins.pop(j, None) or (np.full(n_bins(D), np.nan),) * 2 for j, D in chunk]
        return build_profiles_many(h0, tgs, Ds, cps, np.concatenate([gd for _, gd in got]),
                                   np.concatenate([ob for ob, _ in got]), as_json=True)
    chunks = (chunks_of([it for it in items if it[0] in local])
              + chunks_of([it for it in items if it[0] not in local]))
    sizes = [len(c) for c in chunks]
    note("profiles", 0, len(items))
    results = run_parallel(batch, chunks, workers,
                           done=lambda m: note("profiles", sum(sizes[:m]), len(items)))
    for chunk, per_ray in zip(chunks, results):
        for (j, _), per in zip(chunk, per_ray):
            for k in prof:
                prof[k][j] = per[k]
            if per["max"] == per["city"]:   # always inside the city data: sent once (the page reads 0 as "as city")
                prof["max"][j] = 0
            if per["ob"] == per["city"]:    # never inside it ("v": 3): Open Buildings is the city profile
                prof["ob"][j] = 0
    t_prof = time.time() - t3
    kinds = {}
    for j, _ in items:
        kinds[j] = "local" if j in local else "area" if j in area_ray_ids else "ee"
    if keys and data_at_start == dataset_stamp():
        LOS_MEMO.put_many([(keys[j], {"prof": {k: prof[k][j] for k in prof}, "suspect": city_profs.get(j, (None, None))[1],
                                      "kind": kinds[j]},
                            sum(len(v) if isinstance(v, str) else 1 for v in (prof[k][j] for k in prof)))
                           for j, _ in items])
    for j, e in reused.items():
        for k in prof:
            prof[k][j] = e["prof"][k]
        if e["suspect"]:
            suspects.append(e["suspect"])
        kinds[j] = e["kind"]
    n_kind = collections.Counter(kinds.values())
    items = all_items
    ray_km = sum(D for _, D in items) / 1000
    print(f"Line of sight times: Earth Engine {t_ee:.0f} s, buildings {t_rays + t_prof:.1f} s "
          f"({len(items)} rays, {n_kind['local']} with local ground, {n_kind['area']} in downloaded areas "
          f"({t_area:.1f} s), {n_kind['ee']} from Earth Engine ({len(ee_items)} asked now); "
          f"{len(reused)} reused from the last check; "
          f"{stats.get('device', 'no city data')}; {workers} thread{'s' if workers > 1 else ''}; preset {P.name()}"
          + (f", adaptive: {len(chosen)} rays instead of {info['uniform']}" if info.get("adaptive") else "") + ")")
    info.update(terrain_coverage=True, rays=len(chosen), local_rays=n_kind["local"], area_rays=n_kind["area"], ee_rays=n_kind["ee"],
                reused_rays=len(reused),
                device=stats.get("device") or (LAST_DEVICE[0] if reused else None),
                ray_km=round(ray_km, 2), bin_m=P["bin_m"], full_km=P["full_km"],
                below_5m=bool(info.get("step_m", 5) > 5.0 + 1e-6 or P["bin_m"] > 5 + 1e-6),
                alt_margin=P["adaptive_alt_margin_m"] if info.get("adaptive") else None,
                alt={"alt_mode": alt_mode, "home_alt": home_alt, "home_ground": hg}, warnings=warnings,
                seconds={"choose": round(t_choose, 2), "ee": round(t_ee, 2), "area": round(t_area, 2),
                         "rays": round(t_rays, 2),
                         "profiles": round(t_prof, 2), "total": round(time.time() - t0, 2)})
    if stats.get("device"):
        LAST_DEVICE[0] = stats["device"]
    if not reused:   # learned speed: only checks that worked out every ray
        record_timing(info, len(ee_items))
    return {"v": 3, "rays": chosen, "prof": prof, "home_pt": h0,
            "suspect": max(suspects) if suspects else None, "info": info}


# ------------------------------------------------------------------ time estimate
TIMING = DATA / "timing.json"
_timing_lock = threading.Lock()


def _timing():
    try:
        return json.loads(TIMING.read_text())
    except (OSError, ValueError):
        return {}


def record_timing(info, n_ee):
    """Keep how long this computer took, per device: seconds per ray-km (buildings) and per
    Earth Engine ray; the last 10 checks."""
    s = info["seconds"]
    with _timing_lock:
        t = _timing()
        d = t.setdefault(info.get("device") or "none", {"local": [], "ee": []})
        if info["ray_km"] > 0.05:
            d["local"] = (d["local"] + [(s["rays"] + s["profiles"] + s["choose"]) / info["ray_km"]])[-10:]
        if n_ee:
            d["ee"] = (d["ee"] + [s["ee"] / n_ee])[-10:]
        t["last_device"] = info.get("device")
        try:
            tmp = TIMING.with_name("timing.json.tmp")
            tmp.write_text(json.dumps(t))
            tmp.replace(TIMING)
        except OSError:
            pass


def estimate(text, home=None, alt_mode="auto", home_alt=None, home_g=None, mission=1):
    """What a line-of-sight check of this mission would do, for the line under the menu."""
    h0, wps, _ = read_route(text, mission, home)
    pts, total = sample_route(wps)
    check_extent(h0, wps)
    hg = home_g if home_g is not None else home_ground(h0)
    A, plan = plan_heights(wps, pts, alt_mode, home_alt, hg)
    chosen, info = make_rays(h0, pts, total, A, plan)
    items = [(j, ray_geom(h0, pts[j])["D"]) for j in chosen]
    items = [(j, D) for j, D in items if D > 2 * LOS_IGNORE_M]
    far = max((D for _, D in items), default=0)
    local = 0
    loc = set()
    if inside_city_local():
        loc = {j for j, D in items if ray_full_city(h0, pts[j], D)}
        local = len(loc)
    import areas   # rays inside a downloaded area: no Earth Engine, about as fast as local ones
    rest = [(j, D) for j, D in items if j not in loc]
    who = areas.owner(areas.ray_boxes(h0, [pts[j] for j, _ in rest], P["los_half_w"] + areas.STEP_M), GROUND) \
        if rest else []
    in_area = sum(a is not None for a in who)
    ray_km = sum(D for _, D in items) / 1000
    t = _timing()
    dev = t.get("last_device")
    rec = t.get(dev or "", {})
    secs = None
    if rec.get("local"):
        secs = float(np.median(rec["local"])) * ray_km
        n_ee = len(items) - local - in_area
        if n_ee:
            secs = secs + float(np.median(rec["ee"])) * n_ee if rec.get("ee") else None
    work = los_work(items)
    return {"preset": P.name(), "label": preset_label(P.name(), P.values()), "route_km": round(total / 1000, 2),
            "far_km": round(far / 1000, 2), "rays": len(chosen), "uniform": info["uniform"], "ray_step_m": P["los_step_m"],
            "adaptive": info.get("adaptive", False), "grid_limited": info.get("grid_limited", False),
            "step_m": info["step_m"], "bin_m": P["bin_m"],
            "full_km": P["full_km"], "below_5m": bool(info["step_m"] > 5 + 1e-6 or P["bin_m"] > 5 + 1e-6),
            "over_length": bool(total / 1000 > P["full_km"] + 1e-9), "local_rays": int(local),
            "widened": bool(info.get("widened")),
            "area_rays": int(in_area),
            "ee_rays": len(items) - int(local) - int(in_area), "seconds": None if secs is None else round(secs, 1),
            "device": dev, "work": work, "over_limit": work > WORK_LIMIT,
            "warnings": los_settings.get()[1], "los_on": los_settings.value("performance", "line_of_sight"),
            "alt_margin": P["adaptive_alt_margin_m"] if info.get("adaptive") else None}
