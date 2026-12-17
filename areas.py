"""Downloaded areas: Earth Engine's Open Buildings obstacle image and ground heights for a box,
kept on this computer. Route checks and line-of-sight rays inside an area are then worked out
here, from the same images Earth Engine would use, instead of asking Earth Engine (much faster
on long flights, and they work offline).

One area = files in DATA/areas/: <id>.npz (the grids), <id>.json (name, box, size) and, where Google
has them, <id>.outlines.sqlite (the buildings' outlines, for the map: outlines.py).
- ob: the obstacle image of analysis.layers() (Open Buildings 2.5D roof heights on the
  Copernicus surface model, or the surface itself: metres above sea level) on a STEP_M grid,
  stored in decimetres (NODATA where Earth Engine had nothing): int16, or int32 where something
  is higher than 3,276 m (compact()).
- g: the ground image (FABDEM or Copernicus, as the app's --ground) on the city ground grid
  (city.GRID_DEG, about 25 m; the source is 30 m). An area is used only with the same ground.

Sampling: Earth Engine takes the highest pixel inside the ray's strip (or the route corridor),
per bin_m step along the ray. Here the strip is sampled every SAMPLE_M (less than one pixel), so
every pixel inside it is read, and each step keeps the highest value: the same maximum, within
one pixel at the strip's edges.

python3 areas.py list | compare MISSION_FILE [AREA_ID]  (compare: local vs Earth Engine, a few rays)
"""
import json
import math
import re
import threading
import time
import uuid

import numpy as np

import fast
from paths import DATA

DIR = DATA / "areas"
STEP_M = 4.0       # obstacle grid: Open Buildings has 4 m pixels
FINE_M = 2.0       # read at this pixel size, the highest value of each STEP_M pixel kept (download())
SAMPLE_M = 0.7 * STEP_M   # sample spacing inside a strip: below one pixel, so no pixel is skipped
SCALE = 10         # obstacle stored in decimetres
NODATA = -32768
TILE = 1024        # pixels per side of one download request: 4 km, 4 MB as int32 (Earth Engine allows
                   # 48 MB); small enough that reading it at 2 m stays well inside Earth Engine's limits
MAX_KM2 = 1000     # largest area (30 x 33 km): about 125 MB in memory (250 MB in high mountains)
MIN_KM2 = 0.01
KX, KY = 111320.0, 110574.0   # metres per degree of longitude (x cos lat) and of latitude, as analysis.py
BATCH = 400_000    # samples per batch: about 50 MB at the peak, per thread (up to 8: [performance] threads)

CLIPPED = "This older offline area may have clipped heights. Download it again to check this route."

_lock = threading.Lock()
_cache = {}        # id -> Area (loaded grids), the last few used
_metas = None      # [meta], newest first; None = read the folder again
_seen = None       # when the folder last changed, as _metas was read


class Stopped(Exception):
    pass


# ---------------------------------------------------------------- boxes and sizes
def check_bbox(bbox):
    """[west, south, east, north] in degrees, or ValueError with a plain message."""
    try:
        w, s, e, n = (float(v) for v in bbox)
    except (TypeError, ValueError):
        raise ValueError("the box needs west, south, east and north in degrees")
    if not (-180 <= w < e <= 180 and -85 <= s < n <= 85) or not all(map(math.isfinite, (w, s, e, n))):
        raise ValueError("not a valid box")
    km2 = box_km2((w, s, e, n))
    if km2 < MIN_KM2:
        raise ValueError("the box is too small")
    if km2 > MAX_KM2:
        raise ValueError(f"the box is {km2:,.0f} km²; the most is {MAX_KM2:,} km² (draw a smaller one, "
                         "or several)")
    return w, s, e, n


def box_km2(bbox):
    w, s, e, n = bbox
    return (e - w) * KX * math.cos(math.radians((s + n) / 2)) * (n - s) * KY / 1e6


def ob_grid(bbox):
    """(lon0, lat1, dlon, dlat, width, height) of the obstacle grid over the box (whole pixels)."""
    w, s, e, n = bbox
    dlat = STEP_M / KY
    dlon = STEP_M / (KX * math.cos(math.radians((s + n) / 2)))
    return w, n, dlon, dlat, math.ceil((e - w) / dlon), math.ceil((n - s) / dlat)


def g_grid(bbox):
    """(lon0, lat1, step, width, height) of the ground grid: the city ground grid, one cell larger."""
    from city import GRID_DEG
    w, s, e, n = bbox
    lon0 = math.floor(w / GRID_DEG) * GRID_DEG - GRID_DEG
    lat1 = math.ceil(n / GRID_DEG) * GRID_DEG + GRID_DEG
    return (lon0, lat1, GRID_DEG, math.ceil((e - lon0) / GRID_DEG) + 1, math.ceil((lat1 - s) / GRID_DEG) + 1)


def tiles(width, height):
    return [(r, c, min(TILE, height - r), min(TILE, width - c))
            for r in range(0, height, TILE) for c in range(0, width, TILE)]


def estimate(bbox):
    """What a download of this box would be: for the page, before it is confirmed."""
    import outlines
    bbox = check_bbox(bbox)
    *_, width, height = ob_grid(bbox)
    return {"bbox": list(bbox), "km2": round(box_km2(bbox), 1), "mb": round(width * height * 2 / 1e6, 1),
            "requests": len(tiles(width, height)) + 1, "outline_requests": len(outlines.squares(bbox)),
            "step_m": STEP_M}


# ---------------------------------------------------------------- the list on disk
def metas():
    """Every downloaded area's description, newest first. Read again when a file came or went in the folder:
    share_areas.py adds areas while the app runs."""
    global _metas, _seen
    try:
        changed = DIR.stat().st_mtime_ns
    except OSError:
        changed = None
    with _lock:
        if _metas is None or changed != _seen:
            _seen, out = changed, []
            for f in DIR.glob("*.json") if DIR.is_dir() else []:
                try:
                    m = json.loads(f.read_text())
                    if (f.with_suffix(".npz")).is_file() and m.get("id") == f.stem:
                        out.append(m)
                except (OSError, ValueError):
                    pass
            _metas = sorted(out, key=lambda m: (m.get("t", 0), m.get("created", "")), reverse=True)
        return [dict(m) for m in _metas]


def usable(ground):
    """Areas whose ground matches the app's ground source (others would mix two ground models)."""
    return [m for m in metas() if m.get("ground") == ground]


def check_id(area_id):
    if not re.fullmatch(r"[0-9a-f]{12}", str(area_id)):
        raise ValueError("unknown area")


def replace(src, dst):
    """src becomes dst. Windows refuses while dst is being read: tried again for 2 s."""
    for attempt in range(20):
        try:
            src.replace(dst)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1)


def unlink(file):
    """Remove a file that may not be there. Windows refuses while it is being read: tried again for 2 s."""
    for attempt in range(20):
        try:
            file.unlink(missing_ok=True)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1)


def tidy():
    """At start: files of downloads that were cut off (the app closed, a power cut). Unfinished outlines
    of an area that is still here stay: outlines.download() goes on with them."""
    import ob_files
    ob_files.tidy()
    waiting = {m["id"] for m in metas() if "outlines" not in m}
    for f in DIR.glob("*.tmp*") if DIR.is_dir() else []:
        if not (".outlines.tmp" in f.name and f.name.split(".")[0] in waiting):
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass


def update(area_id, **more):
    """Add to an area's description (its .json)."""
    global _metas
    f = DIR / f"{area_id}.json"
    tmp = DIR / f"{area_id}.json.tmp"
    tmp.write_text(json.dumps({**json.loads(f.read_text()), **more}))
    replace(tmp, f)
    with _lock:
        _metas = None


def remove(area_id):
    global _metas
    import outlines
    check_id(area_id)
    with _lock:
        if JOB["state"] == "running" and JOB["id"] == area_id:
            raise ValueError("its outlines are being downloaded: press Stop first")
    outlines.remove(area_id)
    found = False
    for ext in (".npz", ".json"):
        p = DIR / f"{area_id}{ext}"
        if p.exists():
            p.unlink()
            found = True
    with _lock:
        _cache.pop(area_id, None)
        _metas = None
    if not found:
        raise ValueError("unknown area")


class Area:
    """A downloaded area's grids, with look-ups at many points at once."""

    def __init__(self, meta, ob, g):
        self.meta = meta
        self.bbox = tuple(meta["bbox"])
        self.lon0, self.lat1, self.dlon, self.dlat = meta["ob_grid"]
        self.glon0, self.glat1, self.gstep = meta["g_grid"]
        self.ob, self.g = ob, g

    def ob_at(self, lon, lat):
        """Obstacle (m above sea level) at many points; -inf outside or without data."""
        r = np.floor((self.lat1 - lat) / self.dlat).astype(np.int64)
        c = np.floor((lon - self.lon0) / self.dlon).astype(np.int64)
        ok = (r >= 0) & (r < self.ob.shape[0]) & (c >= 0) & (c < self.ob.shape[1])
        v = np.full(len(r), NODATA, self.ob.dtype)
        v[ok] = self.ob[r[ok], c[ok]]
        if self.ob.dtype.itemsize == 2 and np.any(v == 32767):
            raise ValueError(CLIPPED)
        return np.where(v == NODATA, -np.inf, v / SCALE)

    def g_at(self, lon, lat):
        """Ground (m above sea level) at many points; -inf outside or without data."""
        r = np.floor((self.glat1 - lat) / self.gstep).astype(np.int64)
        c = np.floor((lon - self.glon0) / self.gstep).astype(np.int64)
        ok = (r >= 0) & (r < self.g.shape[0]) & (c >= 0) & (c < self.g.shape[1])
        v = np.full(len(r), np.nan, np.float32)
        v[ok] = self.g[r[ok], c[ok]]
        return np.where(np.isnan(v), -np.inf, v).astype(float)


def compact(ob):
    """The obstacle grid in 2 bytes per pixel when every height fits (up to 3,276.6 m), half the
    memory of 4: up to 3 areas are kept loaded. 32767 itself never goes into int16: there it marks
    the clipped heights of areas downloaded before 0.578 (Area.ob_at())."""
    if ob.dtype != np.int16 and ob.size and ob.min() >= NODATA and ob.max() < 32767:
        return ob.astype(np.int16)
    return ob


def load(area_id):
    with _lock:
        if area_id in _cache:
            _cache[area_id] = _cache.pop(area_id)   # most recently used last
            return _cache[area_id]
    with np.load(DIR / f"{area_id}.npz") as z:
        meta = json.loads((DIR / f"{area_id}.json").read_text())
        area = Area(meta, compact(z["ob"]), z["g"])
    with _lock:
        while len(_cache) >= 3:
            _cache.pop(next(iter(_cache)))
        _cache[area_id] = area
    return area


def owner(boxes, ground):
    """For boxes [(west, south, east, north)], the id of a downloaded area holding each whole box,
    or None (the first one in the list that holds it: newest first)."""
    boxes = np.asarray(boxes, float).reshape(-1, 4)
    out = np.full(len(boxes), None, object)
    for m in usable(ground):
        w, s, e, n = m["bbox"]
        inside = ((boxes[:, 0] >= w) & (boxes[:, 1] >= s) & (boxes[:, 2] <= e) & (boxes[:, 3] <= n)
                  & (out == None))   # noqa: E711 (element-wise)
        out[inside] = m["id"]
    return out


# ---------------------------------------------------------------- line of sight
def ray_boxes(h0, tlon, tlat, margin_m):
    """The box of each ray from h0 to (tlon, tlat), grown by margin_m."""
    mx = margin_m / (KX * math.cos(math.radians(h0["lat"])))
    my = margin_m / KY
    return np.column_stack((np.minimum(tlon, h0["lon"]) - mx, np.minimum(tlat, h0["lat"]) - my,
                            np.maximum(tlon, h0["lon"]) + mx, np.maximum(tlat, h0["lat"]) + my))


def los_bins(area, h0, tlon, tlat, Ds, bm, half_w):
    """Like Earth Engine in analysis.query_los_ee(): per ray from h0 to (tlon, tlat) and bm step along
    it, the highest obstacle and ground inside the strip (half_w each side). All rays' steps in a
    row, as analysis.local_ground_bins_many() (NaN where nothing was read)."""
    Ds = np.asarray(Ds, float)
    nb = np.maximum(1, np.ceil(Ds / bm - 1e-9).astype(np.int64))
    kx = KX * math.cos(math.radians(h0["lat"]))
    offs = np.linspace(-half_w, half_w, int(math.ceil(2 * half_w / SAMPLE_M)) + 1)
    L = fast.lib()
    if L:
        got, clipped = fast.area_rays(L, area, h0, kx, KY, tlon, tlat, Ds, nb, bm, offs, SAMPLE_M, NODATA)
        if clipped:
            raise ValueError(CLIPPED)
        return got
    size = np.cumsum((Ds / SAMPLE_M + 2) * len(offs))   # numpy: batches of about BATCH samples
    cuts = np.searchsorted(size, np.arange(BATCH, size[-1], BATCH)) + 1 if len(size) else []
    parts = [_los_bins(area, h0, tlon[r], tlat[r], Ds[r], nb[r], bm, offs, kx)
             for r in np.split(np.arange(len(Ds)), cuts) if len(r)]
    return tuple(np.concatenate([p[k] for p in parts]) for k in (0, 1)) if parts else (np.zeros(0), np.zeros(0))


def _los_bins(area, h0, tlon, tlat, Ds, nb, bm, offs, kx):
    starts = np.cumsum(nb) - nb
    Dm = np.maximum(Ds, 1e-9)
    ux, uy = (tlon - h0["lon"]) * kx / Dm, (tlat - h0["lat"]) * KY / Dm
    nr = np.ceil(Ds / SAMPLE_M).astype(np.int64) + 1          # along the ray, both ends included
    # samples in order (ray, along, across): their step number never goes down, so each step's
    # highest value is one maximum.reduceat
    per = (nr * len(offs)).astype(np.intp)   # np.repeat needs the index type (32-bit: int32)
    ray = np.repeat(np.arange(len(Ds)), per)
    k = np.arange(per.sum()) - np.repeat(np.cumsum(per) - per, per)
    along, across = k // len(offs), k % len(offs)
    r = np.minimum(along * SAMPLE_M, Ds[ray])
    s = offs[across]
    x, y = r * ux[ray] - s * uy[ray], r * uy[ray] + s * ux[ray]
    lon, lat = h0["lon"] + x / kx, h0["lat"] + y / KY
    key = starts[ray] + np.minimum((r / bm).astype(np.int64), nb[ray] - 1)
    first = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
    ob, g = np.full(int(nb.sum()), -np.inf), np.full(int(nb.sum()), -np.inf)
    ob[key[first]] = np.maximum.reduceat(area.ob_at(lon, lat), first)
    g[key[first]] = np.maximum.reduceat(area.g_at(lon, lat), first)
    return np.where(np.isfinite(ob), ob, np.nan), np.where(np.isfinite(g), g, np.nan)


# ---------------------------------------------------------------- route check
def disk(radius_m):
    """Offsets (east, north metres) every SAMPLE_M inside a circle, centre included."""
    n = int(math.ceil(radius_m / SAMPLE_M))
    a = np.arange(-n, n + 1) * SAMPLE_M
    ex, ny = np.meshgrid(a, a)
    keep = ex ** 2 + ny ** 2 <= radius_m ** 2 + 1e-9
    return ex[keep], ny[keep]


def route(pts, idx, corridor_m, line_m, ground):
    """The route samples idx (of route_file.Points) that lie inside a downloaded area: (their indices,
    obstacle, ground, obstacle on the line), as analysis.query_route() asks Earth Engine: the highest
    obstacle and ground within corridor_m of the sample's strip, the highest obstacle within line_m of it."""
    idx = np.asarray(idx, np.intp)
    none = np.zeros(0, np.intp), np.zeros(0), np.zeros(0), np.zeros(0)
    if not len(idx):
        return none
    xy, first = pts.strips
    kx = KX * math.cos(math.radians(pts.lat[0]))
    margin = corridor_m + STEP_M
    low, high = np.minimum.reduceat(xy, first[:-1])[idx], np.maximum.reduceat(xy, first[:-1])[idx]
    who = owner(np.column_stack((low - (margin / kx, margin / KY), high + (margin / kx, margin / KY))), ground)
    cx, cy = disk(corridor_m)
    lx, ly = disk(max(line_m, SAMPLE_M / 2))
    lx, ly = np.r_[lx, line_m, -line_m, 0, 0], np.r_[ly, 0, 0, line_m, -line_m]
    wide, line = np.array([cx / kx, cy / KY]), np.array([lx / kx, ly / KY])
    L, found = fast.lib(), []
    for area_id in {a for a in who if a is not None}:
        mine = idx[who == area_id]
        size = np.diff(first)[mine]
        new = np.concatenate(([0], np.cumsum(size)))
        points = xy[np.arange(new[-1]) + np.repeat(first[mine] - new[:-1], size)]
        if L:
            got, clipped = fast.area_route(L, load(area_id), points, new, kx, KY, SAMPLE_M, wide, line, NODATA)
            if clipped:
                raise ValueError(CLIPPED)
        else:
            got = _route(load(area_id), points, new, kx, wide, line)
        ok = (got[0] > -1e299) & (got[1] > -1e299)
        found.append((mine[ok], got[0][ok], got[1][ok], np.where(got[2] > -1e299, got[2], got[0])[ok]))
    if not found:
        return none
    order = np.argsort(np.concatenate([f[0] for f in found]), kind="stable")
    return tuple(np.concatenate([f[k] for f in found])[order] for k in range(4))


def _route(area, points, first, kx, wide, line):
    """One area's samples, the numpy way."""
    plon, plat, owner_i = [], [], []   # points along each strip, every SAMPLE_M
    for n, (f, e) in enumerate(zip(first[:-1].tolist(), first[1:].tolist())):
        s = points[f:e]
        if len(s) == 1:
            seg = s
        else:
            parts = []
            for a, b in zip(s[:-1], s[1:]):
                length = math.hypot((b[0] - a[0]) * kx, (b[1] - a[1]) * KY)
                t = np.linspace(0, 1, max(2, int(math.ceil(length / SAMPLE_M)) + 1))
                parts.append(a + (b - a) * t[:, None])
            seg = np.concatenate(parts)
        plon.append(seg[:, 0])
        plat.append(seg[:, 1])
        owner_i.append(np.full(len(seg), n))
    plon, plat, owner_i = np.concatenate(plon), np.concatenate(plat), np.concatenate(owner_i)
    res_ob, res_g, res_line = (np.full(len(first) - 1, -np.inf) for _ in range(3))
    step = max(1, BATCH // wide.shape[1])
    for a in range(0, len(plon), step):   # points in order of their sample: reduceat per sample
        P = slice(a, a + step)
        for (offx, offy), kind in ((wide, "corridor"), (line, "line")):
            lon = (plon[P][:, None] + offx[None, :]).ravel()
            lat = (plat[P][:, None] + offy[None, :]).ravel()
            who_s = np.repeat(owner_i[P], len(offx))
            start = np.flatnonzero(np.r_[True, who_s[1:] != who_s[:-1]])
            ob = np.maximum.reduceat(area.ob_at(lon, lat), start)
            if kind == "corridor":
                np.maximum.at(res_ob, who_s[start], ob)
                np.maximum.at(res_g, who_s[start], np.maximum.reduceat(area.g_at(lon, lat), start))
            else:
                np.maximum.at(res_line, who_s[start], ob)
    return res_ob, res_g, res_line


def holds(wps, home, ground, margin_m=60):
    """Is the whole mission (every waypoint and home, plus a margin for strips and corridors)
    inside one downloaded area? Then a check needs no Earth Engine at all."""
    lons = [w["lon"] for w in wps] + [home["lon"]]
    lats = [w["lat"] for w in wps] + [home["lat"]]
    mx = margin_m / (KX * math.cos(math.radians(lats[-1])))
    my = margin_m / KY
    return owner([(min(lons) - mx, min(lats) - my, max(lons) + mx, max(lats) + my)], ground)[0] is not None


def ground_at_point(lon, lat, ground):
    """Ground at one point from a downloaded area, or None."""
    who = owner([(lon, lat, lon, lat)], ground)[0]
    if who is None:
        return None
    v = load(who).g_at(np.array([lon]), np.array([lat]))[0]
    return float(v) if np.isfinite(v) else None


def at_point(lon, lat, ground):
    """The downloaded area holding one point, for the mouse readout (no internet): (meta, obstacle,
    ground) or None. Areas with the app's ground model first, then any (the obstacle does not
    depend on the ground model; the ground then comes from that area's model)."""
    ms = metas()
    for m in sorted(ms, key=lambda m: m.get("ground") != ground):   # stable: newest first within each
        w, s, e, n = m["bbox"]
        if not (w <= lon <= e and s <= lat <= n):
            continue
        a = load(m["id"])
        ob = float(a.ob_at(np.array([lon]), np.array([lat]))[0])
        if not np.isfinite(ob):
            continue
        g = float(a.g_at(np.array([lon]), np.array([lat]))[0])
        return m, ob, (g if np.isfinite(g) else None)
    return None


# ---------------------------------------------------------------- download
# what: "area" (heights), then "outlines" (the buildings' shapes); new: False = an area that was already
# here gets its outlines; note: what to say about the outlines
# unit: what done and total count: "part" (requests), "MB" (Google's files); "save" = the outlines' file is being made
# left: seconds still to go, None = not known yet
JOB = {"state": "idle", "what": "area", "new": True, "done": 0, "total": 0, "unit": "part", "left": None, "error": None,
       "note": None, "name": None, "id": None, "bbox": None}
_stop = threading.Event()


def job():
    with _lock:
        return dict(JOB)


def _set(**values):
    with _lock:
        JOB.update(values)


def _begin(**values):
    with _lock:
        if JOB["state"] == "running":
            raise ValueError("a download is already running")
        JOB.update(state="running", done=0, unit="part", left=None, error=None, note=None, **values)
    _stop.clear()


def start(bbox, name):
    """Start downloading a box in the background (one at a time), with its outlines. Returns the estimate."""
    est = estimate(bbox)
    name = re.sub(r"\s+", " ", str(name or "")).strip()[:60] or "Area"
    _begin(what="area", new=True, total=est["requests"], name=name, id=None, bbox=est["bbox"])
    threading.Thread(target=_run, args=(est["bbox"], name), daemon=True).start()
    return est


def start_outlines(area_id, ee_ok=True):
    """The outlines of an area downloaded before (0.584 and older, or they failed). ee_ok: Earth Engine works."""
    check_id(area_id)
    m = next((m for m in metas() if m["id"] == area_id), None)
    if not m:
        raise ValueError("unknown area")
    _begin(what="outlines", new=False, total=0, name=m["name"], id=area_id, bbox=m["bbox"])
    threading.Thread(target=_run, args=(m["bbox"], m["name"], area_id, ee_ok), daemon=True).start()


def cancel():
    _stop.set()


def _why(e):
    """An error of Earth Engine, the disk, ... in plain words."""
    if type(e).__module__.split(".")[0] in ("ee", "google", "googleapiclient"):
        try:
            import ee_setup
            return str(ee_setup.explain(e))[:300]
        except Exception:
            pass
    return str(e)[:300]


class Pace:
    """Seconds still to go, from what was done in the last half minute."""

    def __init__(self):
        self.seen = []

    def left(self, done, total, unit, now=None):
        now = time.monotonic() if now is None else now
        if self.seen and (unit, total) != self.seen[-1][2:]:
            self.seen = []
        self.seen = [s for s in self.seen if now - s[0] <= 30] + [(now, done, unit, total)]
        t, n = now - self.seen[0][0], done - self.seen[0][1]
        return round((total - done) * t / n) if t >= 3 and n > 0 else None


def _run(bbox, name, area_id=None, ee_ok=True):
    import outlines
    pace = Pace()

    def progress(done, total, unit="part"):
        _set(done=done, total=total, unit=unit, left=pace.left(done, total, unit))
    new = area_id is None
    try:
        if new:
            with outlines.ahead(bbox):
                area_id = download(bbox, name, progress=progress)
            _set(what="outlines", done=0, total=0, left=None, id=area_id)
        n = outlines.download(area_id, progress=progress, stopped=_stop.is_set, ee_ok=ee_ok)
        threading.Thread(target=outlines.warm, daemon=True).start()
        _set(state="done", note=f"{n:,} building outlines." if n else
             "Google has no building outlines there: the map shows the heights as before.")
    except Stopped:
        if area_id:   # the heights are in: the area is kept, without outlines
            _set(state="done", note="Stopped. + outlines goes on from here.")
        else:
            _set(state="idle")
    except Exception as e:   # shown in the page
        if area_id:
            _set(state="done", note="Outlines not finished: " + _why(e) + " + outlines goes on from here.")
        else:
            _set(state="error", error=_why(e))


def download(bbox, name, progress=None):
    """Fetch both grids for the box from Earth Engine and save them. Returns the new area's id."""
    import ee
    import analysis
    bbox = check_bbox(bbox)
    lon0, lat1, dlon, dlat, width, height = ob_grid(bbox)
    glon0, glat1, gstep, gw, gh = g_grid(bbox)
    _, obstacle, ground = analysis.layers()
    # Open Buildings has 4 m pixels in its own (UTM) grid; this grid's 4 m pixels do not line up with
    # them, so reading one value per pixel could skip a building pixel. Read at FINE_M (as the checks
    # do, analysis los_scale) and keep the highest of each 4 m pixel: never lower than Earth Engine.
    fine = (obstacle.unmask(NODATA / SCALE)
            .reproject(crs="EPSG:4326", scale=FINE_M)
            .reduceResolution(reducer=ee.Reducer.max(), maxPixels=64))
    ob_img = fine.multiply(SCALE).round().max(NODATA).toInt32().rename("ob")
    jobs = tiles(width, height)
    total = len(jobs) + 1
    ob = np.full((height, width), NODATA, np.int32)

    def grid(x0, y1, sx, sy, w, h):
        return {"dimensions": {"width": int(w), "height": int(h)},
                "affineTransform": {"scaleX": sx, "shearX": 0, "translateX": x0,
                                    "shearY": 0, "scaleY": -sy, "translateY": y1},
                "crsCode": "EPSG:4326"}

    def fetch(tile):
        if _stop.is_set():
            raise Stopped()
        r, c, h, w = tile
        arr = analysis.ee_call(lambda: ee.data.computePixels({
            "expression": ob_img, "fileFormat": "NUMPY_NDARRAY",
            "grid": grid(lon0 + c * dlon, lat1 - r * dlat, dlon, dlat, w, h)}))
        a = np.asarray(arr["ob"], np.int32)
        if a.shape != (h, w):
            raise ValueError(f"unexpected tile shape {a.shape}")
        ob[r:r + h, c:c + w] = a
        return True

    done = [0]

    def tick(n):
        done[0] = n
        if progress:
            progress(n, total)
        if _stop.is_set():
            raise Stopped()
    if progress:
        progress(0, total)
    analysis.run_parallel(fetch, jobs, analysis.ee_parallel(), done=tick)
    garr = analysis.ee_call(lambda: ee.data.computePixels({
        "expression": ground.unmask(-9999).toFloat().rename("ground"), "fileFormat": "NUMPY_NDARRAY",
        "grid": grid(glon0, glat1, gstep, gstep, gw, gh)}))
    g = np.asarray(garr["ground"], np.float32)
    if g.shape != (gh, gw):
        raise ValueError(f"unexpected ground grid shape {g.shape}")
    g = np.where(g <= -9000, np.nan, g).astype(np.float32)
    if progress:
        progress(total, total)
    return save(bbox, name, ob, g, (lon0, lat1, dlon, dlat), (glon0, glat1, gstep), analysis.GROUND)


def save(bbox, name, ob, g, ob_grid_, g_grid_, ground):
    global _metas
    DIR.mkdir(parents=True, exist_ok=True)
    ob = compact(ob)
    area_id = uuid.uuid4().hex[:12]
    meta = {"id": area_id, "name": name, "bbox": [round(v, 7) for v in bbox], "ground": ground,
            "ob_grid": list(ob_grid_), "g_grid": list(g_grid_), "step_m": STEP_M,
            "km2": round(box_km2(bbox), 1), "created": time.strftime("%Y-%m-%d %H:%M"), "t": time.time(),
            "height_bits": int(ob.dtype.itemsize * 8), "pixels": int(ob.size), "with_data": int((ob != NODATA).sum())}
    tmp = DIR / f"{area_id}.tmp.npz"
    np.savez_compressed(tmp, ob=ob, g=g)
    meta["mb"] = round(tmp.stat().st_size / 1e6, 1)
    tmp.replace(DIR / f"{area_id}.npz")
    (DIR / f"{area_id}.json").write_text(json.dumps(meta))
    with _lock:
        _metas = None
    return area_id


# ---------------------------------------------------------------- check against Earth Engine
def compare(mission_file, area_id=None, rays=40):
    """Local vs Earth Engine on some rays of a mission inside an area: the largest differences."""
    import analysis
    import ee_setup
    ee_setup.init(ee_setup.project()[0])
    text = open(mission_file).read()
    wps = analysis.parse_mission(text)
    pts, _ = analysis.sample_route(wps)
    h0 = analysis.choose_home(text, wps)
    items = [(j, analysis.ray_geom(h0, pts[j])["D"]) for j in range(0, len(pts), max(1, len(pts) // rays))]
    items = [(j, D) for j, D in items if D > 50]
    if area_id:   # only that area: hide the others while comparing
        global usable
        keep = usable
        usable = lambda ground: [m for m in keep(ground) if m["id"] == area_id]   # noqa: E731
    bm, half_w, local = analysis.P["bin_m"], analysis.P["los_half_w"], {}
    for j, D in items:
        end = np.array([pts[j]["lon"]]), np.array([pts[j]["lat"]])
        area, = owner(ray_boxes(h0, *end, half_w + STEP_M), analysis.GROUND)
        if area is not None:
            local[j] = los_bins(load(area), h0, *end, [D], bm, half_w)
    if not local:
        print("No ray of this mission is inside a downloaded area.")
        return
    remote = analysis.query_los_ee(h0, pts, [(j, D) for j, D in items if j in local])
    worst_ob, worst_g, lower = 0.0, 0.0, 0
    for j, (ob, g) in local.items():
        rob, rg = remote[j]
        d = ob - rob
        ok = ~np.isnan(d)
        if ok.any():
            worst_ob = max(worst_ob, float(np.abs(d[ok]).max()))
            lower += int((d[ok] < -1).sum())
        dg = g - rg
        if (~np.isnan(dg)).any():
            worst_g = max(worst_g, float(np.nanmax(np.abs(dg))))
    steps = sum(len(v[0]) for v in local.values())
    print(f"{len(local)} rays, {steps} steps: largest obstacle difference {worst_ob:.1f} m, ground "
          f"{worst_g:.1f} m; {lower} steps more than 1 m lower here than in Earth Engine.")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "list":
        for m in metas():
            print(f"{m['id']}  {m['name']}  {m['km2']} km²  {m.get('mb')} MB  ground {m['ground']}  {m['created']}")
    elif len(sys.argv) > 2 and sys.argv[1] == "compare":
        compare(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    else:
        print(__doc__)
