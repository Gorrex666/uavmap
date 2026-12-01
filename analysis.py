"""Mission parsing, route sampling and obstacle queries.

Ported from the "UAV OBSTACLE MAP v4" Earth Engine script.
Buildings come from two sources, both returned so the page can switch:
  ob   - Google Open Buildings 2.5D (Earth Engine), roofs on Copernicus DSM
  city - Buenos Aires "Tejido Urbano" (local file, see build_city.py),
         roofs on bare-ground terrain
Obstacles are checked along a continuous strip, so there are no gaps.
"""
import math
import random
import re
import threading

PRESETS = {
    # step_m / max_pts: route sample spacing and cap; scale: Earth Engine pixel (m)
    # los_step_m: one line-of-sight ray every this many metres along the route
    # (evenly spaced, plus one at every waypoint), capped at los_max_rays
    "LOW":  dict(step_m=7.5, max_pts=1200, scale=4, los_step_m=25, los_max_rays=400,
                 los_half_w=10, los_scale=4, los_bin_grow=1.05),
    "MID":  dict(step_m=5, max_pts=2000, scale=3, los_step_m=15, los_max_rays=700,
                 los_half_w=12, los_scale=3, los_bin_grow=1.035),
    "HIGH": dict(step_m=3, max_pts=3500, scale=2, los_step_m=10, los_max_rays=1200,
                 los_half_w=15, los_scale=2, los_bin_grow=1.025),
}
class _Preset:
    """Preset values for the current request. Each web request runs in its own
    thread, so several analyses with different presets can run at once."""
    _local = threading.local()

    def name(self):
        return getattr(self._local, "name", "MID")

    def __getitem__(self, key):
        return PRESETS[self.name()][key]


P = _Preset()
OLD_NAMES = {"LITE": "LOW", "BALANCED": "MID", "PRECISE": "HIGH"}   # missions saved before the rename
GROUND = "fabdem"   # or "copernicus"
TILE_SCALE = 4
CORRIDOR_M = 20   # alerts: anything this close to the route counts
LINE_M = 1        # graph: buildings (city and Open Buildings) within this many metres each side of the route line
PRESENCE_THRESH, SAFETY_BUFFER_M = -0.1, 0
ASL_MIN, ASL_MAX = 0, 150
PALETTE = ["000000", "0000FF", "00FFFF", "FFFF00", "FF0000"]
LOS_IGNORE_M = 10
CITY = None   # city.City instance when the local file exists


def set_preset(preset):
    """Preset for analyses run by this thread."""
    preset = OLD_NAMES.get(preset, preset)
    if preset not in PRESETS:
        raise ValueError(f"Unknown preset {preset!r}")
    P._local.name = preset


def configure(preset="MID", ground="fabdem"):
    global GROUND, CITY
    GROUND = ground
    set_preset(preset)
    try:
        import city
        if city.PATH.exists():
            CITY = city.City()
    except ImportError as e:
        print("City data not used:", e)


def attr(item, name):
    m = re.search(r'\b%s\s*=\s*"([^"]*)"' % name, item, re.I)
    try:
        return float(m.group(1)) if m else math.nan
    except ValueError:
        return math.nan


def parse_mission(text):
    wps = []
    for item in re.findall(r"<missionitem\b[^>]*>", text, re.I):
        a = re.search(r'action\s*=\s*"([^"]*)"', item, re.I)
        if a and not re.fullmatch("WAYPOINT|POSHOLD_TIME|LAND", a.group(1), re.I):
            continue
        lat, lon, alt, p3 = (attr(item, n) for n in ("lat", "lon", "alt", "parameter3"))
        if (all(map(math.isfinite, (lat, lon, alt))) and abs(lat) <= 90
                and abs(lon) <= 180 and (lat or lon)):
            wps.append({"lat": lat, "lon": lon, "alt": alt,
                        "p3": int(p3) if math.isfinite(p3) else 0})
    if len(wps) < 2:
        raise ValueError("Need at least 2 waypoints" if wps else "No valid waypoints found")
    return wps


def mission_home(text):
    """Planned home saved by mwp in the mission file (home-x = lon, home-y = lat)."""
    m = re.search(r"<(?:mwp|meta)\b[^>]*>", text, re.I)
    if m:
        lon, lat = attr(m.group(0), "home-x"), attr(m.group(0), "home-y")
        if math.isfinite(lat) and math.isfinite(lon) and (lat or lon) and abs(lat) <= 90 and abs(lon) <= 180:
            return {"lat": lat, "lon": lon, "src": "mission file"}
    return None


def choose_home(text, wps, home=None):
    """Home from the request (map / UAV arm point), else the mission file, else WP1."""
    if home:
        lat, lon = float(home["lat"]), float(home["lon"])
        if not (abs(lat) <= 90 and abs(lon) <= 180):
            raise ValueError("Home position out of range")
        return {"lat": lat, "lon": lon, "src": str(home.get("src", "set"))[:40]}
    return mission_home(text) or {"lat": wps[0]["lat"], "lon": wps[0]["lon"], "src": "WP1"}


def dist(a, b):
    r = math.pi / 180
    h = (math.sin((b["lat"] - a["lat"]) * r / 2) ** 2
         + math.cos(a["lat"] * r) * math.cos(b["lat"] * r)
         * math.sin((b["lon"] - a["lon"]) * r / 2) ** 2)
    return 2 * 6371000 * math.asin(min(1, math.sqrt(h)))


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
                        "lon": a["lon"] + (b["lon"] - a["lon"]) * t})
    add_strips(pts)
    return pts, cum[-1]


def add_strips(pts):
    """Each sample covers the route from halfway to its neighbours."""
    def mid(p, q):
        return [(p["lon"] + q["lon"]) / 2, (p["lat"] + q["lat"]) / 2]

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


def query_route(home_pt, pts):
    import ee

    _, obstacle, ground = layers()
    feats, n = [], len(pts)
    for i, p in enumerate(pts):
        s = p["strip"]
        geom = ee.Geometry.LineString(s) if len(s) > 1 else ee.Geometry.Point(s[0])
        feats.append(ee.Feature(geom.buffer(CORRIDOR_M, 2), {"id": i}))       # alerts
        feats.append(ee.Feature(geom.buffer(LINE_M, 0.5), {"id": i + n}))     # graph
    st = obstacle.addBands(ground).reduceRegions(
        collection=ee.FeatureCollection(feats), reducer=ee.Reducer.max(),
        scale=P["scale"], tileScale=TILE_SCALE)
    st = st.filter(ee.Filter.notNull(["obstacle", "ground"]))   # keeps the lists aligned
    home = ground.reduceRegion(
        reducer=ee.Reducer.first(), scale=30,
        geometry=ee.Geometry.Point([home_pt["lon"], home_pt["lat"]])).get("ground")
    res = ee.Dictionary({"id": st.aggregate_array("id"), "ob": st.aggregate_array("obstacle"),
                         "g": st.aggregate_array("ground"), "home": home}).getInfo()
    ob, g, line = [None] * n, [None] * n, [None] * n   # None = no data, never "clear"
    for i, o, gr in zip(res["id"], res["ob"], res["g"]):
        i = int(i)
        if i < n:
            ob[i], g[i] = o, gr
        else:
            line[i - n] = o
    return ob, g, line, res.get("home")


def add_city(pts):
    for p in pts:
        cov = CITY.coverage(p["lon"], p["lat"]) if CITY else 0
        p["cov"] = cov
        p["city_h"], p["suspect"] = CITY.strip_max(p["strip"], CORRIDOR_M) if cov else (None, None)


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


def analyze(text, fake=False, home=None):
    wps = parse_mission(text)
    home_pt = choose_home(text, wps, home)
    pts, total = sample_route(wps)
    if fake:
        rnd = random.Random(1)
        ob = [20 + rnd.random() * 25 + (30 if rnd.random() > .95 else 0) for _ in pts]
        line = [o - rnd.random() * 15 for o in ob]
        g, home = [20.0] * len(pts), 20.0
    else:
        ob, g, line, home = query_route(home_pt, pts)
    for p, o, gr, ol in zip(pts, ob, g, line):
        p["ob"], p["ground"], p["ob_line"] = o, gr, ol
    add_city(pts)
    return {"wps": wps, "pts": pts, "total": total, "home": home, "home_pt": home_pt,
            "city_line": city_on_line(wps, pts),
            "corridor": CORRIDOR_M,
            "fake": fake, "preset": P.name(), "ground_src": GROUND,
            "city": CITY.source if CITY else None}


# ------------------------------------------------------------- line of sight
def ray_geom(h0, tg):
    kx = 111320 * math.cos(math.radians(h0["lat"]))
    dx, dy = (tg["lon"] - h0["lon"]) * kx, (tg["lat"] - h0["lat"]) * 110574
    d = math.hypot(dx, dy)
    return {"D": d, "brg": math.degrees(math.atan2(dx, dy)),
            "ax": kx * dx / d if d else 0, "ay": 110574 * dy / d if d else 0}


def make_rays(h0, pts):
    """Rays home -> route, evenly spaced along the route (plus every waypoint):
    every k-th route sample, so the spacing is exactly k sample steps."""
    if not pts:
        return []
    spacing = pts[1]["d"] - pts[0]["d"] if len(pts) > 1 else 1
    k = max(1, round(P["los_step_m"] / max(spacing, 1e-6)),
            math.ceil(len(pts) / max(1, P["los_max_rays"])))
    rays = []
    for j, p in enumerate(pts):
        if j % k == 0 or p["t"] == 1 or j == len(pts) - 1:
            g = ray_geom(h0, p)
            g["j"] = j
            rays.append(g)
    return rays


def bin_of(d, total):
    """Bins 5 m wide at each end, growing towards the middle (as the original)."""
    m = min(d, total - d)
    return (1000 if d > total / 2 else 0) + math.floor(
        math.log(max(m, 0) / 5 + 1) / math.log(P["los_bin_grow"]))


def bin_ends(b, total):
    side, kb = (1, b - 1000) if b >= 1000 else (0, b)
    g = P["los_bin_grow"]
    lo, hi = 5 * (g ** kb - 1), min(5 * (g ** (kb + 1) - 1), total / 2)
    return (total - hi, total - lo) if side else (lo, hi)


def query_los_ee(h0, pts, rays):
    """Per ray: {bin: [open buildings obstacle, ground]} from Earth Engine."""
    import ee

    _, obstacle, ground = layers()
    lon0, lat0 = h0["lon"], h0["lat"]
    feats = [ee.Feature(
        ee.Geometry.LineString([[lon0, lat0], [pts[r["j"]]["lon"], pts[r["j"]]["lat"]]])
        .buffer(P["los_half_w"], 1), {"j": r["j"], "D": r["D"], "ax": r["ax"], "ay": r["ay"]})
        for r in rays if r["D"] > 2 * LOS_IGNORE_M]
    if not feats:
        return {}
    ln_g = math.log(P["los_bin_grow"])

    def per_ray(f):
        f = ee.Feature(f)
        d = ee.Number(f.get("D"))
        px = ee.Image.pixelLonLat()
        d1 = (px.select("longitude").subtract(lon0).multiply(ee.Number(f.get("ax")))
              .add(px.select("latitude").subtract(lat0).multiply(ee.Number(f.get("ay"))))
              .clamp(0, d))
        m = d1.min(ee.Image.constant(d).subtract(d1))
        b = (d1.gt(d.divide(2)).multiply(1000)
             .add(m.divide(5).add(1).log().divide(ln_g).floor()).int().rename("b"))
        r = obstacle.addBands(ground).addBands(b).reduceRegion(
            reducer=ee.Reducer.max().repeat(2).group(groupField=2, groupName="b"),
            geometry=f.geometry(), scale=P["los_scale"], maxPixels=1e9, tileScale=4)
        return ee.Feature(None, {"j": f.get("j"), "g": r.get("groups")})

    out = ee.FeatureCollection(feats).map(per_ray)
    res = ee.Dictionary({"j": out.aggregate_array("j"), "g": out.aggregate_array("g")}).getInfo()
    return {int(j): {o["b"]: o["max"] for o in (gr or []) if o.get("max")}
            for j, gr in zip(res["j"], res["g"])}


def build_profiles(h0, tg, total, ee_bins, cache=None):
    """Three obstacle profiles for one ray: city, ob (Open Buildings), max."""
    bins = {b: {"ob": v[0], "g": v[1], "c": None} for b, v in ee_bins.items()
            if v[0] is not None and v[1] is not None}
    suspect = None
    if CITY and total > 2 * LOS_IGNORE_M:
        cpts, suspect = CITY.ray_profile(h0, tg, P["los_half_w"], cache=cache)
        for p in cpts:
            b = bin_of(p["d"], total)
            e = bins.setdefault(b, {"ob": None, "g": None, "c": None})
            e["c"] = max(e["c"] or 0, p["h"])
    known_g = [e["g"] for e in bins.values() if e["g"] is not None]
    g_max = max(known_g) if known_g else 0

    def cov_at(d):
        f = d / total if total else 0
        return CITY.coverage(h0["lon"] + (tg["lon"] - h0["lon"]) * f,
                             h0["lat"] + (tg["lat"] - h0["lat"]) * f) if CITY else 0

    out = {"city": [], "ob": [], "max": []}
    for b, e in bins.items():
        lo, hi = bin_ends(b, total)
        covs = {cov_at(lo), cov_at((lo + hi) / 2), cov_at(hi)}
        cov = 2 if covs == {2} else 0 if covs == {0} else 1
        g = e["g"] if e["g"] is not None else g_max          # no pixel in a tiny bin
        ob = e["ob"] if e["ob"] is not None else g
        c = g + e["c"] if e["c"] is not None else None
        vals = {"ob": ob,
                "max": max(ob, g, c or g),
                "city": max(g, c or g) if cov == 2 else max(ob, g, c or g) if cov == 1 else ob}
        for k, H in vals.items():
            out[k] += [{"d": lo, "H": H}, {"d": hi, "H": H}]
    for k in out:
        out[k].sort(key=lambda q: q["d"])
    return out, suspect


def line_of_sight(text, fake=False, home=None, progress=None):
    """progress(stage, done, total) is called while it works (for the page)."""
    note = progress or (lambda *a: None)
    wps = parse_mission(text)
    pts, _ = sample_route(wps)
    h0 = choose_home(text, wps, home)
    rays = make_rays(h0, pts)
    note("Earth Engine", 0, len(rays))
    if fake:
        rnd = random.Random(2)
        ee_bins = {r["j"]: {b: [20 + rnd.random() * 30, 20.0]
                            for b in {bin_of(r["D"] * k / 40, r["D"]) for k in range(1, 40)}}
                   for r in rays}
    else:
        ee_bins = query_los_ee(h0, pts, rays)
    prof = {"city": {}, "ob": {}, "max": {}}
    suspects = []
    cache = {}   # city buildings decoded once for all rays from this home
    for i, r in enumerate(rays):
        note("rays", i, len(rays))
        if r["D"] <= 2 * LOS_IGNORE_M:
            continue
        per, s = build_profiles(h0, pts[r["j"]], r["D"], ee_bins.get(r["j"], {}), cache)
        for k in prof:
            prof[k][r["j"]] = per[k]
        if s:
            suspects.append(s)
    return {"rays": [r["j"] for r in rays], "prof": prof, "home_pt": h0,
            "suspect": max(suspects) if suspects else None}
