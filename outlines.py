"""Building outlines for downloaded areas: the sharp shapes the Open Buildings heights don't have.

Open Buildings heights (areas.py) come in 4 m pixels: a roof is a blurred patch that runs over the
street. Google's other dataset, Open Buildings v3, has the outline of each building, drawn from 50 cm
pictures, but no heights. Here the two are put together: each outline in a downloaded area gets one
roof height, from the pixels inside it.

For the map and the height at the mouse only. The route check and the line of sight keep reading the
pixels (areas.py): measured against the Buenos Aires city data, outlines change almost nothing there,
and a missing outline must never take an obstacle away (docs/BUILDING_DATA.md).

One file per area: DATA/areas/<id>.outlines.sqlite, the same tables as city_buildings.sqlite, so city.py
draws it and finds the roof at a point. Heights in it are roofs in metres ABOVE SEA LEVEL (the city
data: above the ground). The area's .json says how many there are ("outlines").
"""
import io
import math
import sqlite3
import threading
import time
import zlib
from contextlib import contextmanager

import numpy as np

import areas
import city

ASSET = "GOOGLE/Research/open-buildings/v3/polygons"   # Africa, Latin America, South and Southeast Asia
CREDIT = "Open Buildings outlines (Google, CC BY 4.0)"
TILE_M = 1200.0    # one request per square of this size...
LIMIT = 5000       # ...split in four when it holds more outlines than Earth Engine sends at once
MIN_TILE_M = 20.0  # never split below this
GRID_M = 2.0       # the pixels are read every 2 m inside an outline
PART = 0.6         # the roof height: this part of the pixels inside the outline are not higher.
# Not the highest: one pixel of the tower next door is enough for that (measured: 15 m too high on
# average). Not the middle one: where Google joined houses, tall ones came out too low more often than
# in the pixels. 0.6 is as close as the pixels on average and less often too low, joined or not.

_lock = threading.Lock()
_low_lock = threading.Lock()   # the zoomed-out squares, see _area_tile()
KEPT_ZOOM = 14     # up to here they hold thousands of buildings each: drawn once, then kept
LOW = f"low{city.TILE_VERSION}"   # their table: another drawing, another table
_open = {}         # area id -> City on its outlines file
_shut_now = set()  # area ids whose file is being replaced or removed, see _shut()


def path(area_id):
    return areas.DIR / f"{area_id}.outlines.sqlite"


# ---------------------------------------------------------------- shapes and heights
def rings(geometry):
    """Outer rings [(n, 2) lon/lat] of a GeoJSON geometry. Holes are left out: any part of the
    building counts, as for the city data."""
    kind = (geometry or {}).get("type")
    if kind == "Polygon":
        parts = [geometry["coordinates"]]
    elif kind == "MultiPolygon":
        parts = geometry["coordinates"]
    elif kind == "GeometryCollection":
        return [r for g in geometry.get("geometries") or [] for r in rings(g)]
    else:
        return []
    out = []
    for p in parts:
        r = np.asarray(p[0], float)[:, :2] if len(p) and len(p[0]) >= 3 else np.zeros((0, 2))
        if len(r) >= 3 and np.isfinite(r).all():
            out.append(r)
    return out


def roofs(area, shapes):
    """One roof height (m above sea level, NaN without data) for each shape (a list of rings), from the
    area's Open Buildings pixels inside it. A small building inside a bigger outline keeps its own."""
    from PIL import Image, ImageDraw
    n = len(shapes)
    if not n:
        return np.zeros(0)
    boxes = np.array([(min(r[:, 0].min() for r in s), min(r[:, 1].min() for r in s),
                       max(r[:, 0].max() for r in s), max(r[:, 1].max() for r in s)) for s in shapes])
    w, so, e, no = boxes[:, 0].min(), boxes[:, 1].min(), boxes[:, 2].max(), boxes[:, 3].max()
    dx = GRID_M / (areas.KX * math.cos(math.radians((so + no) / 2)))
    dy = GRID_M / areas.KY
    W, H = int((e - w) / dx) + 2, int((no - so) / dy) + 2
    img = Image.new("I", (W, H), 0)
    draw = ImageDraw.Draw(img)
    size = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    for i in np.argsort(-size, kind="stable").tolist():   # the small ones last, on top
        for r in shapes[i]:
            draw.polygon(np.column_stack(((r[:, 0] - w) / dx - .5, (no - r[:, 1]) / dy - .5)).ravel().tolist(), fill=i + 1)
    num = np.asarray(img, np.int32)
    row, col = np.nonzero(num)
    who = num[row, col] - 1
    got = area.ob_at(w + (col + .5) * dx, no - (row + .5) * dy)
    ok = np.isfinite(got)
    who, got = who[ok], got[ok]
    order = np.lexsort((got, who))
    who, got = who[order], got[order]
    first, after = np.searchsorted(who, np.arange(n)), np.searchsorted(who, np.arange(n), "right")
    count = after - first
    out = np.full(n, np.nan)
    has = count > 0
    out[has] = got[first[has] + np.round(PART * (count[has] - 1)).astype(np.int64)]
    if not has.all():   # hidden under others, or smaller than the 2 m steps: the pixel at its middle
        i = np.flatnonzero(~has)
        v = area.ob_at((boxes[i, 0] + boxes[i, 2]) / 2, (boxes[i, 1] + boxes[i, 3]) / 2)
        out[i] = np.where(np.isfinite(v), v, np.nan)
    return out


def pack(shape):
    """The rings as city_buildings.sqlite keeps them (build_city.py): parts, their starts, lon/lat x 1e7."""
    starts = np.cumsum([0] + [len(r) for r in shape[:-1]])
    xy = np.round(np.concatenate(shape) * 1e7).astype(np.int32)
    return zlib.compress(np.concatenate(([len(shape)], starts, xy.ravel())).astype(np.int32).tobytes())


# ---------------------------------------------------------------- download
def squares(bbox):
    """The box cut in squares of about TILE_M: [(west, south, east, north)]."""
    w, s, e, n = bbox
    nx = max(1, math.ceil((e - w) * areas.KX * math.cos(math.radians((s + n) / 2)) / TILE_M))
    ny = max(1, math.ceil((n - s) * areas.KY / TILE_M))
    xs, ys = np.linspace(w, e, nx + 1).tolist(), np.linspace(s, n, ny + 1).tolist()
    return [(xs[i], ys[j], xs[i + 1], ys[j + 1]) for j in range(ny) for i in range(nx)]


def fetch(ask, box):
    """The outlines whose middle is inside box, each once: [rings]. ask(box) -> GeoJSON features that
    touch it, LIMIT at most; a full answer may have left some out, so the box is then cut in four."""
    w, s, e, n = box
    got = ask(box)
    if len(got) >= LIMIT:
        if (n - s) * areas.KY < MIN_TILE_M:
            raise ValueError("too many building outlines in one place")
        x, y = (w + e) / 2, (s + n) / 2
        return [r for b in ((w, s, x, y), (x, s, e, y), (w, y, x, n), (x, y, e, n)) for r in fetch(ask, b)]
    out = []
    for f in got:
        shape = rings(f.get("geometry"))
        if shape:
            p = np.concatenate(shape)
            x, y = (p[:, 0].min() + p[:, 0].max()) / 2, (p[:, 1].min() + p[:, 1].max()) / 2
            if w <= x < e and s <= y < n:   # a building on the line between two squares comes with both
                out.append(shape)
    return out


def download(area_id, progress=None, stopped=lambda: False):
    """Fetch the outlines of a downloaded area from Earth Engine, give each its roof height and keep
    them with the area. Returns how many (0: Google has none there, outside its coverage). A large
    area takes many minutes: after Stop, an error or a closed app the next call goes on from there."""
    import ee
    import analysis
    area = areas.load(area_id)
    table = ee.FeatureCollection(ASSET).select(["confidence"])   # leaves out the other columns: less to send

    def within(box):
        return table.filterBounds(ee.Geometry.Rectangle(list(box)))

    def ask(box):
        if stopped():
            raise areas.Stopped()
        return analysis.ee_call(lambda: within(box).limit(LIMIT).getInfo())["features"]

    jobs = squares(area.bbox)
    if progress:
        progress(0, len(jobs))
    if not analysis.ee_call(lambda: within(area.bbox).limit(1).size().getInfo()):
        with Store(area_id) as new:
            return new.finish()
    with Store(area_id) as new:
        todo = [(i, box) for i, box in enumerate(jobs) if i not in new.done]

        def one(job):
            shapes = fetch(ask, job[1])
            new.add(shapes, roofs(area, shapes), job[0])

        def tick(n):
            if progress:
                progress(len(jobs) - len(todo) + n, len(jobs))
            if stopped():
                raise areas.Stopped()
        tick(0)
        analysis.run_parallel(one, todo, analysis.ee_parallel(), done=tick)
        return new.finish()


def unfinished(area_id):
    return areas.DIR / f"{area_id}.outlines.tmp"


class Store:
    """An area's outlines file while it is being made. done: the squares already in it. Closed without
    finish() it stays as it is, and the next one goes on with it."""
    # what the squares in an unfinished file depend on: another version of this does not go on with it
    MADE_BY = f"1 {ASSET} {TILE_M:g} {GRID_M:g} {PART:g}"

    def __init__(self, area_id):
        self.area_id, self.tmp, self.lock = area_id, unfinished(area_id), threading.Lock()
        self.db = self._go_on() or self._new()
        self.count = self.db.execute("SELECT count(*) FROM b").fetchone()[0]
        self.done = {i for i, in self.db.execute("SELECT i FROM done")}

    def _open(self):
        return sqlite3.connect(self.tmp, check_same_thread=False, isolation_level=None)

    def _go_on(self):
        if not self.tmp.is_file():
            return None
        db = self._open()
        try:
            db.execute("PRAGMA synchronous=OFF")   # the journal stays on: a closed app leaves a whole file
            made_by = db.execute("SELECT v FROM meta WHERE k = 'made_by'").fetchone()
            rows = [db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("idx", "b")]
            if made_by == (self.MADE_BY,) and rows[0] == rows[1] and db.execute("PRAGMA quick_check").fetchone() == ("ok",):
                return db
        except sqlite3.Error:   # damaged (power cut): from the beginning
            pass
        db.close()
        return None

    def _new(self):
        for f in (self.tmp, self.tmp.with_name(self.tmp.name + "-journal")):
            f.unlink(missing_ok=True)
        db = self._open()
        db.executescript("""
            PRAGMA synchronous=OFF;
            CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
            CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
            CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
            CREATE TABLE done(i INTEGER PRIMARY KEY);
            CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);""")
        db.execute("INSERT INTO meta VALUES('made_by', ?)", (self.MADE_BY,))
        return db

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.db.close()

    def add(self, shapes, tops, square=None):
        """Outlines with their roofs (m above sea level), from any thread. square: the one they fill."""
        rows = []
        for shape, top in zip(shapes, tops):
            if top == top:   # no height there: nothing to show
                p = np.concatenate(shape)
                rows.append((p[:, 0].min(), p[:, 0].max(), p[:, 1].min(), p[:, 1].max(), round(float(top), 1), pack(shape)))
        with self.lock:
            first, db = self.count + 1, self.db
            db.execute("BEGIN")
            try:
                db.executemany("INSERT INTO idx VALUES(?,?,?,?,?)", ((first + i, *map(float, r[:4])) for i, r in enumerate(rows)))
                db.executemany("INSERT INTO b VALUES(?,?,?)", ((first + i, r[4], r[5]) for i, r in enumerate(rows)))
                if square is not None:
                    db.execute("INSERT INTO done VALUES(?)", (square,))
                db.execute("COMMIT")
            except BaseException:   # disk full: this square is asked for again next time
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            self.count += len(rows)

    def finish(self):
        """Put the file in its place. Returns how many outlines it holds."""
        self.db.executemany("INSERT INTO meta VALUES(?,?)", (
            ("source", CREDIT), ("cell_deg", "0.0025"), ("count", str(self.count)), ("built", time.strftime("%Y-%m-%d %H:%M")),
            ("heights", "m above sea level"), ("build_id", f"{time.time_ns():x}")))
        self.db.execute("DROP TABLE done")
        self.db.close()
        file = path(self.area_id)
        with _shut(self.area_id):
            if self.count:
                areas.replace(self.tmp, file)
            else:
                areas.unlink(file)
                self.tmp.unlink(missing_ok=True)
        mb = file.stat().st_size / 1e6 if self.count else 0
        areas.update(self.area_id, outlines=self.count, outlines_mb=round(mb, 1), outlines_t=time.time())
        return self.count


# ---------------------------------------------------------------- map and mouse
def forget(area_id):
    """Close an area's file (before it is replaced or removed)."""
    with _lock:
        c = _open.pop(area_id, None)
    if c:
        c.close()


@contextmanager
def _shut(area_id):
    """The area's file is closed, and nobody opens it or writes into it meanwhile (Windows cannot replace
    or remove an open file). Squares being drawn from it stop with an sqlite3 error."""
    with _lock:
        _shut_now.add(area_id)
    try:
        forget(area_id)
        with _low_lock:
            yield
    finally:
        with _lock:
            _shut_now.discard(area_id)


def remove(area_id):
    with _shut(area_id):
        areas.unlink(path(area_id))
    unfinished(area_id).unlink(missing_ok=True)


def _city(area_id):
    with _lock:
        if area_id in _shut_now:
            raise sqlite3.OperationalError("these outlines are being replaced or removed")
        if area_id not in _open:
            _open[area_id] = city.City(path(area_id))   # no ground grid: its heights are above sea level
        return _open[area_id]


def having(w, s, e, n):
    """Areas with outlines that touch a box, newest first."""
    return [m for m in areas.metas() if m.get("outlines")
            and m["bbox"][0] <= e and m["bbox"][2] >= w and m["bbox"][1] <= n and m["bbox"][3] >= s]


def stamp():
    """Changes when an area's outlines come or go (the page's map squares are then asked again);
    None = no outlines on this computer."""
    got = [f"{m['id']}-{m.get('outlines_t', 0):.0f}" for m in areas.metas() if m.get("outlines")]
    return f"{zlib.crc32(' '.join(got).encode()):08x}" if got else None


def _area_tile(m, z, x, y):
    """One area's map square. Below city.MIN_ZOOM: the four of the next zoom made smaller. Up to KEPT_ZOOM
    they are kept in the area's file (table LOW): the first zoomed-out one takes many of them."""
    c = _city(m["id"])
    if z > KEPT_ZOOM:
        return city.tile_png(c, z, x, y)
    with _low_lock:   # one at a time: the same squares are wanted by all of them
        return _low(m, c, z, x, y)


def _low(m, c, z, x, y):
    try:
        got = c.conn().execute(f"SELECT png FROM {LOW} WHERE z = ? AND x = ? AND y = ?", (z, x, y)).fetchone()
        if got:
            return got[0]
    except sqlite3.OperationalError:   # none kept yet (a closed file: ProgrammingError, it ends here)
        pass
    png = (city.tile_png(c, z, x, y) if z >= city.MIN_ZOOM
           else city.low_tile(m["bbox"], z, x, y, lambda *at: _low(m, c, *at)))
    try:
        db = sqlite3.connect(f"file:{path(m['id']).as_posix()}?mode=rw", uri=True, timeout=5)   # rw: never a new file
        try:
            with db:
                db.execute(f"CREATE TABLE IF NOT EXISTS {LOW}(z INTEGER, x INTEGER, y INTEGER, png BLOB, PRIMARY KEY(z, x, y)) WITHOUT ROWID")
                db.execute(f"INSERT OR REPLACE INTO {LOW} VALUES(?,?,?,?)", (z, x, y, png))
        finally:
            db.close()
    except sqlite3.Error:   # read-only or full disk: drawn again next time
        pass
    return png


def warm():
    """In the background, at start and after a download: the zoomed-out squares, so that the first look
    from far away does not wait for them (about a minute for a large area, once)."""
    for m in areas.metas():
        if not m.get("outlines"):
            continue
        try:
            todo = list(city.tiles_covering(m["bbox"], (city.MIN_ZOOM, *city.LOW_ZOOMS, KEPT_ZOOM)))
            have = set()
            try:
                have = set(_city(m["id"]).conn().execute(f"SELECT z, x, y FROM {LOW}"))
            except sqlite3.OperationalError:
                pass
            for at in todo:
                if at not in have:
                    t0 = time.monotonic()
                    _area_tile(m, *at)
                    time.sleep(min(1.0, time.monotonic() - t0))   # half of the time for the rest of the app
        except (OSError, sqlite3.Error, ValueError):   # the area is being removed or replaced
            continue


def tile(z, x, y):
    """One map square (PNG): the outlines of every area there, the newest area on top."""
    from PIL import Image
    png = None
    for m in reversed(having(*city.tile_bounds(z, x, y))):
        one = _area_tile(m, z, x, y)
        if png is None:
            png = one
        else:
            under = Image.open(io.BytesIO(png)).convert("RGBA")
            under.alpha_composite(Image.open(io.BytesIO(one)).convert("RGBA"))
            buf = io.BytesIO()
            under.save(buf, "PNG")
            png = buf.getvalue()
    return png or _empty()


def _empty():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGBA", (256, 256), (0, 0, 0, 0)).save(buf, "PNG")
    return buf.getvalue()


def roof_at(lon, lat, near=0.0):
    """The roof (m above sea level) of the outline the map shows at this point, or None."""
    for m in having(lon, lat, lon, lat):
        try:
            h = city.building_at(_city(m["id"]), lon, lat, near)["h"]
        except sqlite3.Error:   # being replaced or removed just now
            continue
        if h is not None:
            return h
    return None
