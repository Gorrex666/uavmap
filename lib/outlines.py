"""Building outlines for downloaded areas: the sharp shapes the Open Buildings heights don't have.

Open Buildings heights (areas.py) come in 4 m pixels: a roof is a blurred patch that runs over the
street. Google's other dataset, Open Buildings v3, has the outline of each building, drawn from 50 cm
pictures, but no heights. Here the two are put together: each outline in a downloaded area gets one
roof height, from the pixels inside it.

For the map and the height at the mouse only. The route check and the line of sight keep reading the
pixels (areas.py): measured against the Buenos Aires city data, outlines change almost nothing there,
and a missing outline must never take an obstacle away (manuals/BUILDING_DATA.md).

The outlines come from Google's files (ob_files.py, large areas) or from Earth Engine (small ones),
whichever is expected to be done first; the buildings and their heights are the same.

One file per area: DATA/areas/<id>.outlines.sqlite, the same tables as city_buildings.sqlite, so city.py
draws it and finds the roof at a point. Heights in it are roofs in metres ABOVE SEA LEVEL (the city
data: above the ground). The area's .json says how many there are ("outlines").
"""
import http.client
import io
import math
import mmap
import sqlite3
import struct
import threading
import time
import zlib
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing, contextmanager
from typing import NamedTuple

import numpy as np

import areas
import city
import fast

ASSET = "GOOGLE/Research/open-buildings/v3/polygons"   # Africa, Latin America, South and Southeast Asia
CREDIT = "Open Buildings outlines (Google, CC BY 4.0)"
TILE_M = 1200.0    # one Earth Engine request per square of this size...
LIMIT = 5000       # ...split in four when it holds more outlines than Earth Engine sends at once
MIN_TILE_M = 20.0  # never split below this
PART = 0.6         # the roof height: this part of the pixels inside the outline are not higher.
# Not the highest: one pixel of the tower next door is enough for that (measured: 15 m too high on
# average). Not the middle one: where Google joined houses, tall ones came out too low more often than
# in the pixels. 0.6 is as close as the pixels on average and less often too low, joined or not.

# Files or Earth Engine: what is known before the first download
SQUARE_S = 0.6     # s per square from Earth Engine, until this computer has done some (analysis.outline_seconds())
BEST_SPEED = 25e6  # bytes/s of a fast connection: files that take longer even so are not begun
READ_SPEED = 60e6  # bytes/s of a file that is read here (unzipped, its buildings picked out)
SOME = 50_000      # rows written to the database at a time: as Python's numbers they take far more memory

_lock = threading.Lock()
_low_lock = threading.Lock()   # the zoomed-out squares, see _area_tile()
KEPT_ZOOM = 14     # up to here they hold thousands of buildings each: drawn once, then kept
LOW = f"low{city.TILE_VERSION}"   # their table: another drawing, another table
_open = {}         # area id -> City on its outlines file
_shut_now = set()  # area ids whose file is being replaced or removed, see _shut()


def path(area_id):
    return areas.DIR / f"{area_id}.outlines.sqlite"


# ---------------------------------------------------------------- shapes and heights
class Shapes(NamedTuple):
    """Outlines as arrays: how many rings each has, how many points each ring has, all points in a row (lon, lat in
    1e-7 degrees). Outer rings only: any part of the building counts, as for the city data."""
    rings: np.ndarray
    ring: np.ndarray
    xy: np.ndarray


class Made(NamedTuple):
    """Outlines ready for the file: roof (decimetres above sea level), box (min and max lon, min and max lat, 1e-7
    degrees), size and bytes of the shape as table b holds it, one after the other."""
    height: np.ndarray
    box: np.ndarray
    size: np.ndarray
    geom: bytes


def rings(geometry):
    """Outer rings [[lon, lat], ...] of a GeoJSON geometry."""
    kind = (geometry or {}).get("type")
    if kind == "Polygon":
        parts = [geometry["coordinates"]]
    elif kind == "MultiPolygon":
        parts = geometry["coordinates"]
    elif kind == "GeometryCollection":
        return [r for g in geometry.get("geometries") or [] for r in rings(g)]
    else:
        return []
    return [p[0] for p in parts if len(p) and len(p[0]) >= 3]


def shapes_of(features):
    """The Shapes of GeoJSON features (Earth Engine's answer)."""
    each = [r for r in (rings(f.get("geometry")) for f in features) if r]
    flat = [r for one in each for r in one]
    points = [p for r in flat for p in r]
    xy = np.array([p[:2] for p in points], float).reshape(-1, 2)
    if not np.isfinite(xy).all():
        raise ValueError("a building outline without coordinates")
    return Shapes(np.fromiter(map(len, each), np.int32, len(each)), np.fromiter(map(len, flat), np.int32, len(flat)),
                  np.round(xy * 1e7).astype(np.int32))


def read_rows(text, box):
    """Whole lines of Google's files (latitude,longitude,area,confidence,"POLYGON((...))",code): (the Shapes of the
    buildings whose centre is in the box, lines, lines that could not be read)."""
    L = fast.lib()
    if L:
        got, lines, bad = fast.outline_rows(L, text, box)
        return Shapes(*got), lines, bad
    w, s, e, n = box
    each, flat, points, lines, bad = [], [], [], 0, 0
    for line in text.split(b"\n"):
        if not line.strip():
            continue
        lines += 1
        try:
            lat, lon, rest = line.split(b",", 2)
            if not (w <= float(lon) <= e and s <= float(lat) <= n):
                continue
            kind, _, body = rest.decode("ascii").partition("(")
            body = body[:body.rindex(")")].strip()   # without the outermost brackets
            parts = body.replace(")) ,", ")),").replace(")), ", ")),").split(")),") if "MULTI" in kind else [body]
            mine = [[tuple(map(float, p.split()[:2])) for p in part.strip("( )").split(")")[0].split(",")] for part in parts]
            mine = [r for r in mine if len(r) >= 3]
            if not mine or not all(len(p) == 2 and abs(p[0]) <= 180 and abs(p[1]) <= 90 for r in mine for p in r):
                raise ValueError("no outline")
        except ValueError:
            bad += 1
            continue
        each.append(len(mine))
        for r in mine:
            flat.append(len(r))
            points += r
    xy = np.round(np.array(points, float).reshape(-1, 2) * 1e7).astype(np.int32)
    return Shapes(np.array(each, np.int32), np.array(flat, np.int32), xy), lines, bad


def make(area, shapes, box):
    """The shapes whose middle is in the box (west and south edge included, east and north not: a building on the
    line between two squares belongs to one of them) and that have a roof height in the area, as Made.
    The roof comes from the area's 4 m pixels, looked at every 2 m inside the outline and on its edge: the value
    that PART of them do not exceed."""
    if not len(shapes.rings):
        return Made(np.zeros(0, np.int32), np.zeros((0, 4), np.int32), np.zeros(0, np.int32), b"")
    L = fast.lib()
    got = fast.outline_make(L, area, shapes, box, PART, areas.NODATA) if L else _make(area, shapes, box)
    if got is None:
        raise ValueError(areas.CLIPPED)
    height, boxes, size, geom = got
    keep = size > 0
    return Made(height[keep], boxes[keep], size[keep], geom)


def _make(area, shapes, box):
    """uf_outline_make() of native/fast.c in numpy: the same numbers, the same bytes."""
    w, s, e, n = box
    nr, ring, xy = shapes[0].astype(np.intp), shapes[1].astype(np.intp), shapes[2]   # np.repeat needs the index type (32-bit: int32)
    count = len(nr)
    ring_at, whose = np.cumsum(ring) - ring, np.repeat(np.arange(count), nr)
    first_ring = np.cumsum(nr) - nr
    start = ring_at[first_ring]
    low, high = np.minimum.reduceat(xy, start), np.maximum.reduceat(xy, start)
    boxes = np.column_stack((low[:, 0], high[:, 0], low[:, 1], high[:, 1]))
    lon, lat = ((low.astype(float) + high) / 2e7).T
    mine = (lon >= w) & (lon < e) & (lat >= s) & (lat < n)
    at = np.column_stack((np.floor((xy[:, 0] / 1e7 - area.lon0) / (area.dlon / 2) - 0.5),
                          np.floor((area.lat1 - xy[:, 1] / 1e7) / (area.dlat / 2) - 0.5))).astype(np.int64)
    who, col, row = covered(at, ring, ring_at, whose)
    col, row = col >> 1, row >> 1          # the 4 m pixel of each 2 m point
    ok = mine[who] & (row >= 0) & (row < area.ob.shape[0]) & (col >= 0) & (col < area.ob.shape[1])
    who, got = who[ok], area.values(row[ok], col[ok])
    ok = got != areas.NODATA
    who, got = who[ok], got[ok]
    got = got[np.lexsort((got, who))]
    m = np.bincount(who.astype(np.intp), minlength=count)
    first, has = np.cumsum(m) - m, m > 0
    height, size, geom = np.zeros(count, np.int32), np.zeros(count, np.int32), []
    height[has] = got[first[has] + np.rint(PART * (m[has] - 1)).astype(np.int64)]
    for i in np.flatnonzero(has).tolist():
        sizes = ring[first_ring[i]:first_ring[i] + nr[i]]
        points = xy[start[i]:start[i] + sizes.sum()]
        head = np.concatenate(([nr[i]], np.cumsum(sizes) - sizes)).astype(np.int32)
        geom.append(zlib.compress(head.tobytes() + points.astype(np.int32).tobytes(), 0))   # 0: as the library does
        size[i] = len(geom[-1])
    return height, boxes, size, b"".join(geom)


def covered(at, ring, ring_at, whose):
    """The points of a grid that rings cover, their edge too, each once per outline: (outline, column, row).
    at: the corners (column, row) of all rings. The rule of Pillow's polygon(): along each row from one crossing of
    the outline to the next, rounded inwards."""
    n, own = len(at), np.repeat(np.arange(len(ring)), ring)
    after = np.arange(1, n + 1)
    after[ring_at + ring - 1] = ring_at     # the last corner goes back to the first
    a, b = at, at[after]
    lowest = np.maximum.reduceat(at[:, 1], ring_at)[own]
    y0, y1 = np.minimum(a[:, 1], b[:, 1]), np.maximum(a[:, 1], b[:, 1])
    flat = y0 == y1
    spans = [(own[flat], y0[flat], np.minimum(a[flat, 0], b[flat, 0]), np.maximum(a[flat, 0], b[flat, 0]))]
    side = np.flatnonzero(~flat)
    if len(side):
        many = ((y1 - y0)[side] + 1).astype(np.intp)   # the index type, as in _make()
        k = np.repeat(side, many)
        y = y0[k] + np.arange(len(k)) - np.repeat(np.cumsum(many) - many, many)
        x = a[k, 0] + (y - a[k, 1]) * ((b[k, 0] - a[k, 0]) / (b[k, 1] - a[k, 1]))
        twice = (1 + ((y == y1[k]) & (y < lowest[k]))).astype(np.intp)   # a side that ends here: where the next one begins, or a tip
        k, y, x = np.repeat(own[k], twice), np.repeat(y, twice), np.repeat(x, twice)
        order = np.lexsort((x, y, k))
        k, y, x = k[order], y[order], x[order]
        x0, x1 = np.floor(x[::2] + 0.5).astype(np.int64), -np.floor(0.5 - x[1::2]).astype(np.int64)
        ok = x1 >= x0
        spans.append((k[::2][ok], y[::2][ok], x0[ok], x1[ok]))
    k, y, x0, x1 = (np.concatenate(v) for v in zip(*spans))
    many = (x1 - x0 + 1).astype(np.intp)
    i = np.repeat(np.arange(len(k)), many)
    x = x0[i] + np.arange(len(i)) - np.repeat(np.cumsum(many) - many, many)
    k, y = whose[k[i]], y[i]
    order = np.lexsort((x, y, k))
    k, y, x = k[order], y[order], x[order]
    new = np.ones(len(k), bool)
    new[1:] = (k[1:] != k[:-1]) | (y[1:] != y[:-1]) | (x[1:] != x[:-1])
    return k[new], x[new], y[new]


# ---------------------------------------------------------------- download
def squares(bbox):
    """The box cut in squares of about TILE_M: [(west, south, east, north)]."""
    w, s, e, n = bbox
    nx = max(1, math.ceil((e - w) * areas.KX * math.cos(math.radians((s + n) / 2)) / TILE_M))
    ny = max(1, math.ceil((n - s) * areas.KY / TILE_M))
    xs, ys = np.linspace(w, e, nx + 1).tolist(), np.linspace(s, n, ny + 1).tolist()
    return [(xs[i], ys[j], xs[i + 1], ys[j + 1]) for j in range(ny) for i in range(nx)]


def quarters(box):
    w, s, e, n = box
    if (n - s) * areas.KY < MIN_TILE_M:
        raise ValueError("too many building outlines in one place")
    x, y = (w + e) / 2, (s + n) / 2
    return [(w, s, x, y), (x, s, e, y), (w, y, x, n), (x, y, e, n)]


def fetch(ask, box):
    """Earth Engine's outlines that touch a box, as Shapes: make() keeps those whose middle is in the box, so each
    building comes once. ask(box) -> GeoJSON features, LIMIT at most. None: a full answer, it may have left some out;
    the box is then cut in four."""
    got = ask(box)
    return shapes_of(got) if len(got) < LIMIT else None


def fetch_all(ask, todo, across, use, workers):
    """Every square of todo [(number, box)], several at a time; use(box, Shapes) -> Made, in the thread that fetched
    it. Yields (number, Made) as squares are complete. A full square is cut in four, and those are asked for at
    once; one whose neighbours (two or more known) were all full is cut before asking. across: squares per row.
    After an error or Stop nothing more is asked for, but what is on its way still comes; then it is raised."""
    wrong, seen, full, parts, left = None, set(), set(), {i: [] for i, _ in todo}, {}
    waiting, coming = deque(todo), {}

    def one(box):
        shapes = fetch(ask, box)
        return None if shapes is None else use(box, shapes)
    with ThreadPoolExecutor(workers) as ex:
        try:
            cut = deque()                   # pieces of full squares go first: a square is then complete soon
            while coming or not wrong and (waiting or cut):
                while not wrong and len(coming) < workers and (cut or waiting):
                    if cut:
                        i, box = cut.popleft()
                    else:
                        i, box = waiting.popleft()
                        left[i] = 1
                        near = seen.intersection((i - 1, i + 1, i - across, i + across))
                        if len(near) > 1 and near <= full:
                            left[i] = 4
                            cut.extend((i, b) for b in quarters(box))
                            continue
                    coming[ex.submit(one, box)] = i, box
                for job in wait(coming, return_when=FIRST_COMPLETED).done:
                    i, box = coming.pop(job)
                    try:
                        got = job.result()
                        if got is None:
                            cut.extend((i, b) for b in quarters(box))
                    except Exception as e:
                        wrong = wrong or e
                        continue
                    seen.add(i)
                    if got is None:
                        full.add(i)
                        left[i] += 3
                        continue
                    parts[i].append(got)
                    left[i] -= 1
                    if not left[i]:
                        yield i, join(parts.pop(i))
            if wrong:
                raise wrong
        finally:
            ex.shutdown(wait=True, cancel_futures=True)


def download(area_id, progress=None, stopped=lambda: False, ee_ok=True):
    """Get the outlines of a downloaded area, give each its roof height and keep them with the area. Returns how
    many (0: Google has none there, outside its coverage). After Stop, an error or a closed app the next call goes
    on from there. ee_ok: Earth Engine works; without it there are still Google's files."""
    area, t0 = areas.load(area_id), time.monotonic()
    try:
        n, source = from_files(area_id, area, progress, stopped, ee_ok), "Google's files"
    except areas.Stopped:
        raise
    except (OSError, ValueError, MemoryError, http.client.HTTPException) as e:
        if not ee_ok:
            raise
        print(f"Building outlines: not from Google's files ({str(e)[:200]}), asking Earth Engine", flush=True)
        n = None
    if n is None:
        n, source = from_earth_engine(area_id, area, progress, stopped), "Earth Engine"
    print(f"Building outlines: {n:,} from {source} in {time.monotonic() - t0:.0f} s", flush=True)
    return n


def files_sooner(files, left):
    """Will Google's files (ob_files.Files) be done before Earth Engine with `left` squares? Files that turn out to
    come too slowly stop by themselves (hurry). No file at all: Earth Engine is asked, with one request, if it is true."""
    import analysis
    sooner = left * (analysis.outline_seconds() or SQUARE_S)
    files.hurry = max(20.0, 1.2 * sooner)
    return bool(files.files) and files.to_come / BEST_SPEED + files.size / READ_SPEED <= sooner


@contextmanager
def ahead(bbox):
    """Meanwhile Google's files for the box are on their way, if download() will use them: the heights of a new area
    take minutes, and most of that is Earth Engine thinking. What came is kept; download() gets the rest."""
    import ob_files
    stop = threading.Event()

    def run():
        try:
            files = ob_files.Files(bbox, stop.is_set)
            if files_sooner(files, len(squares(bbox))):
                files.bring()
        except (areas.Stopped, ob_files.Slow, OSError, ValueError, http.client.HTTPException):
            pass   # download() asks again, and says so when it does not work then either
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def from_files(area_id, area, progress, stopped, ee_ok):
    """download() from Google's files. None: Earth Engine will be done sooner."""
    import analysis
    import ob_files
    files = ob_files.Files(area.bbox, stopped)
    if ee_ok:
        with Store(area_id) as before:      # what a stopped download from Earth Engine has already
            left = len(squares(area.bbox)) - len(before.done)
        if not files_sooner(files, left):
            return None
    elif not files.files:                   # no buildings there, or Google moved its files: Earth Engine would know
        raise ValueError("Google has no file of building outlines for this place.")
    box, size = ob_files.grown(area.bbox, 200), files.size   # a building's centre is not far from its middle
    threads, lines, bad, read = analysis.threads(), 0, 0, 0

    def work(text):
        shapes, lines, bad = read_rows(text, box)
        return make(area, shapes, area.bbox), lines, bad

    def tell():
        if progress:
            progress(round((size - files.to_come) / 1e6), round(size / 1e6), "MB")
    try:
        with Store(area_id, "files") as new, ThreadPoolExecutor(threads) as ex:
            jobs = deque()

            def take():
                nonlocal lines, bad, read
                made, a, b = jobs.popleft().result()
                new.add(made, read)
                lines, bad, read = lines + a, bad + b, read + 1
            tell()
            with closing(files.text()) as texts:
                for text in texts:          # unzipped in this thread, the buildings picked out in the others
                    jobs.append(ex.submit(work, text))
                    while len(jobs) > 2 * threads or jobs and jobs[0].done():
                        take()
                    tell()
            while jobs:
                take()
            if bad > lines / 100:
                raise ValueError(f"{bad:,} of {lines:,} lines are not as expected")
            if progress:
                progress(0, 0, "save")
            n = new.finish()
    except ob_files.Slow as e:
        print(f"Building outlines: {e} from Google's files, Earth Engine will be faster", flush=True)
        files.remove()
        return None
    files.finish()
    return n


def from_earth_engine(area_id, area, progress, stopped):
    """download() with one request per square."""
    import ee
    import analysis
    table = ee.FeatureCollection(ASSET).select(["confidence"])   # leaves out the other columns: less to send
    limit = analysis.EE_TABLE_LIMIT

    def within(box):
        return table.filterBounds(ee.Geometry.Rectangle(list(box)))

    def ask(box):
        if stopped():
            raise areas.Stopped()
        return analysis.ee_call(lambda: within(box).limit(LIMIT).getInfo(), limit=limit)["features"]

    jobs = squares(area.bbox)
    if progress:
        progress(0, len(jobs))
    if not analysis.ee_call(lambda: within(area.bbox).limit(1).size().getInfo()):
        with Store(area_id) as new:
            return new.finish()
    across = len({b[0] for b in jobs})      # squares per row
    with Store(area_id) as new:
        todo, t0 = [(i, box) for i, box in enumerate(jobs) if i not in new.done], time.monotonic()

        def tick(n):
            if progress:
                progress(len(jobs) - len(todo) + n, len(jobs))
        tick(0)
        with closing(fetch_all(ask, todo, across, lambda box, shapes: make(area, shapes, box), limit.top())) as squares_:
            for n, (i, made) in enumerate(squares_, 1):
                new.add(made, i)            # Stop: ask() raises it, and the squares on their way are kept
                tick(n)
        if len(todo) >= 10:
            analysis.outline_seconds(time.monotonic() - t0, len(todo))
        if progress:
            progress(0, 0, "save")
        return new.finish()


def join(made):
    if len(made) == 1:
        return made[0]
    return Made(*(np.concatenate([m[k] for m in made]) for k in range(3)), b"".join(m.geom for m in made))


def unfinished(area_id):
    return areas.DIR / f"{area_id}.outlines.tmp"


class Store:
    """An area's outlines while they come in: <id>.outlines.tmp, one row per square (or piece of a file), as it
    came. finish() makes the area's file of them, in order of place. done: the squares already in it. Closed without
    finish() it stays as it is, and the next one goes on with it (source "files": a file of its own, from the
    beginning each time: Google's files themselves are kept)."""
    # what the squares in an unfinished file depend on: another version of this does not go on with it
    MADE_BY = f"2 {ASSET} {TILE_M:g} {PART:g}"

    def __init__(self, area_id, source="squares"):
        self.area_id, self.lock, self.source = area_id, threading.Lock(), source
        self.tmp = unfinished(area_id) if source == "squares" else areas.DIR / f"{area_id}.outlines.files.tmp"
        self.db = source == "squares" and self._go_on() or self._new(source)
        self.done = {i for i, in self.db.execute("SELECT i FROM part")}
        self.count = self.db.execute("SELECT coalesce(sum(n), 0) FROM part").fetchone()[0]

    def _open(self):
        return sqlite3.connect(self.tmp, check_same_thread=False, isolation_level=None)

    def _go_on(self):
        if not self.tmp.is_file():
            return None
        db = self._open()
        try:
            db.execute("PRAGMA synchronous=OFF")   # the journal stays on: a closed app leaves a whole file
            made_by = db.execute("SELECT v FROM meta WHERE k = 'made_by'").fetchone()
            if made_by == (self.MADE_BY + " squares",) and db.execute("PRAGMA quick_check").fetchone() == ("ok",):
                return db
        except sqlite3.Error:   # damaged (power cut): from the beginning
            pass
        db.close()
        return None

    def _new(self, source):
        for f in (self.tmp, self.tmp.with_name(self.tmp.name + "-journal")):
            areas.unlink(f)
        db = self._open()
        db.executescript("""
            PRAGMA synchronous=OFF;
            CREATE TABLE part(i INTEGER PRIMARY KEY, n INTEGER, height BLOB, box BLOB, size BLOB, geom BLOB);
            CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);""")
        db.execute("INSERT INTO meta VALUES('made_by', ?)", (f"{self.MADE_BY} {source}",))
        return db

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.db.close()
        if self.source == "files":
            areas.unlink(self.tmp)

    def add(self, made, i):
        """The outlines of square i, from any thread."""
        row = i, len(made.size), made.height.tobytes(), made.box.tobytes(), made.size.tobytes(), made.geom
        with self.lock:
            self.db.execute("INSERT INTO part VALUES(?,?,?,?,?,?)", row)   # disk full: asked for again next time
            self.count += row[1]

    def finish(self):
        """Make the file and put it in its place. Returns how many outlines it holds."""
        file, new = path(self.area_id), areas.DIR / f"{self.area_id}.outlines.new.tmp"
        try:
            if self.count:
                self._build(new)
            self.db.close()
            with _shut(self.area_id):
                if self.count:
                    areas.replace(new, file)
                else:
                    areas.unlink(file)
                areas.unlink(self.tmp)
                areas.unlink(unfinished(self.area_id))
        finally:
            areas.unlink(new)
        mb = file.stat().st_size / 1e6 if self.count else 0
        areas.update(self.area_id, outlines=self.count, outlines_mb=round(mb, 1), outlines_t=time.time())
        return self.count

    def _build(self, new):
        """The tables of city_buildings.sqlite (build_city.py), neighbours next to each other: a map square then
        reads a few places of the file, not thousands."""
        parts = self.db.execute("SELECT height, box, size FROM part ORDER BY i").fetchall()
        height, box, size = (np.concatenate([np.frombuffer(p[k], np.int32) for p in parts]) for k in range(3))
        del parts                            # 24 bytes per outline
        box, end = box.reshape(-1, 4), np.cumsum(size, dtype=np.int64)
        order = by_place((box[:, 0] + box[:, 1].astype(np.int64)) / 2, (box[:, 2] + box[:, 3].astype(np.int64)) / 2)
        raw = new.with_name(new.name + ".raw.tmp")   # the shapes as they came, to pick them from in any order
        areas.unlink(new)
        db = sqlite3.connect(new, isolation_level=None)
        try:
            with open(raw, "w+b") as f:
                for geom, in self.db.execute("SELECT geom FROM part ORDER BY i"):
                    f.write(geom)
                f.flush()
                db.executescript("""
                    PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-32768;
                    CREATE VIRTUAL TABLE idx USING rtree(id, minx, maxx, miny, maxy);
                    CREATE TABLE b(id INTEGER PRIMARY KEY, h REAL, geom BLOB);
                    CREATE TABLE cover(cx INTEGER, cy INTEGER, PRIMARY KEY(cx, cy)) WITHOUT ROWID;
                    CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
                    BEGIN;""")
                with shapes_in(f, int(end[-1])) as shapes:
                    for k in range(0, len(order), SOME):
                        o = order[k:k + SOME]
                        at = zip((height[o] / 10).tolist(), (end[o] - size[o]).tolist(), end[o].tolist())
                        db.executemany("INSERT INTO b VALUES(?,?,?)", ((i, h, shapes[a:b]) for i, (h, a, b) in enumerate(at, k + 1)))
            fill_index(db, box[order])
            db.executemany("INSERT INTO meta VALUES(?,?)", (
                ("source", CREDIT), ("cell_deg", "0.0025"), ("count", str(self.count)), ("built", time.strftime("%Y-%m-%d %H:%M")),
                ("heights", "m above sea level"), ("build_id", f"{time.time_ns():x}")))
            db.execute("COMMIT")
        finally:
            db.close()
            areas.unlink(raw)


class _Reader:
    """f[a:b] of a file, read piece by piece."""
    def __init__(self, f):
        self.f = f

    def __getitem__(self, at):
        self.f.seek(at.start)
        return self.f.read(at.stop - at.start)


@contextmanager
def shapes_in(f, size):
    """Bytes [a:b] of an open file. Mapped, the fast way; a large one on 32-bit is read: its addresses are scarce."""
    if areas.BITS32 and size > 100e6:
        yield _Reader(f)
        return
    with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        yield m


def by_place(x, y):
    """An order in which neighbours are near each other (a Z curve)."""
    def spread(v):
        v = ((v - v.min()) / max(v.max() - v.min(), 1) * 65535).astype(np.uint64)
        for shift, mask in ((16, 0x0000FFFF0000FFFF), (8, 0x00FF00FF00FF00FF), (4, 0x0F0F0F0F0F0F0F0F), (2, 0x3333333333333333),
                            (1, 0x5555555555555555)):
            v = (v | v << np.uint64(shift)) & np.uint64(mask)
        return v
    return np.argsort(spread(x) | spread(y) << np.uint64(1), kind="stable")


def fill_index(db, box):
    """Fill the empty R-tree idx with the boxes (min and max lon, min and max lat in 1e-7 degrees) of the ids 1, 2, ...,
    neighbours next to each other. Written as SQLite keeps it (sqlite.org/rtree.html, "shadow tables"; its own
    rtreecheck() is in the tests): full nodes, bottom to top, 5 times faster than one INSERT per building."""
    width = db.execute("SELECT length(data) FROM idx_node WHERE nodeno = 1").fetchone()[0]
    room = (width - 4) // 24
    cells = np.zeros(len(box), [("id", ">i8"), ("box", ">f4", 4)])
    cells["id"] = np.arange(1, len(box) + 1)
    for k in range(4):                      # 4-byte numbers: rounded outwards, so that the box holds the building
        deg = box[:, k] / 1e7
        near = deg.astype(np.float32)
        cells["box"][:, k] = np.where(near < deg, np.nextafter(near, np.float32(np.inf)), near) if k % 2 else \
            np.where(near > deg, np.nextafter(near, np.float32(-np.inf)), near)
    depth, number = 0, 2                    # node 1 is the root
    while True:
        first = np.arange(0, len(cells), room)
        count = np.diff(np.append(first, len(cells))).astype(np.intp)
        top = len(first) == 1
        ids = np.array([1]) if top else np.arange(number, number + len(first))
        number += len(first)
        data = memoryview(cells).cast("B")
        db.executemany("INSERT OR REPLACE INTO idx_node VALUES(?,?)", (   # its depth (the root's counts), how many, they, zeros
            (n, (struct.pack(">HH", depth if top else 0, c) + data[24 * a:24 * (a + c)]).ljust(width, b"\0"))
            for n, a, c in zip(ids.tolist(), first.tolist(), count.tolist())))
        above = np.repeat(ids, count)
        for k in range(0, len(cells), SOME):
            db.executemany(f"INSERT INTO {'idx_parent' if depth else 'idx_rowid'} VALUES(?,?)",
                           zip(cells["id"][k:k + SOME].tolist(), above[k:k + SOME].tolist()))
        if top:
            return
        b = cells["box"].astype(np.float32)
        cells = np.zeros(len(first), cells.dtype)
        cells["id"] = ids
        for k in range(4):
            cells["box"][:, k] = (np.maximum if k % 2 else np.minimum).reduceat(b[:, k], first)
        depth += 1


# ---------------------------------------------------------------- map and mouse
def forget(area_id):
    """Close an area's file (before it is replaced or removed)."""
    with _lock:
        c = _open.pop(area_id, None)
    with _under_lock:
        for k in [k for k in _under if k[0] == area_id]:
            del _under[k]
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
    areas.unlink(unfinished(area_id))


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


# ---------------------------------------------------------------- under the city data
# Where the page shows the city data above the outlines (config.ini [map] building_layers), the outlines it
# stands for are left out, as build_city.merge() leaves out a lower dataset's buildings: in a coverage square
# that the city covers with all 8 around it, all of them (the page cuts those squares out anyway); at the edge
# of its coverage, those that overlap a city building. The others fill the gaps at the edge (until 0.600 the
# page only cut out whole squares, so both were drawn there, one over the other).
class Hidden:
    """The outlines left out: database ids (sorted), for the city data `tag` names (its own map squares)."""
    def __init__(self, ids, tag):
        self.ids, self.tag = ids, tag

    def has(self, ids):
        return np.isin(np.asarray(ids, np.int64), self.ids)


_under, _under_lock = {}, threading.Lock()
EDGE_BLOCK = 0.02   # degrees (about 2 km): the city buildings at the edge are read a block at a time
WIDE = 4            # outlines over more coverage squares than this, across or up, are looked at one by one


def under_city(m, town):
    """Hidden for area m under the city data town (city.City); None: nothing of it is left out. Worked out
    once per area, outlines and city data (a few seconds for a large area along the city's edge)."""
    key = (m["id"], m.get("outlines_t", 0), town.stamp)
    with _under_lock:
        if key not in _under:
            ids = overlapping(_city(m["id"]), town)
            for k in [k for k in _under if k[0] == m["id"]]:
                del _under[k]
            _under[key] = Hidden(ids, f"{zlib.crc32(town.stamp.encode()):08x}") if len(ids) else None
        return _under[key]


def overlapping(oc, town):
    """The ids (sorted) of the outlines in oc (an area's, city.City) that the city data `town` stands for."""
    none = np.zeros(0, np.int64)
    w, s, e, n = town.bbox
    if w is None:
        return none
    rows = oc.conn().execute("SELECT id, minx, maxx, miny, maxy FROM idx "
                             "WHERE maxx >= ? AND minx <= ? AND maxy >= ? AND miny <= ?", (w, e, s, n)).fetchall()
    grid, x0, y0, cell = town.cover_grid()
    if not rows or not grid.size:
        return none
    a = np.array(rows, float)
    ids = a[:, 0].astype(np.int64)
    # the coverage squares each outline's box touches, as build_city._cells(): lowest and highest coverage
    cx0, cx1 = (np.floor(a[:, 1:3] / cell).astype(np.int64) - x0).T
    cy0, cy1 = (np.floor(a[:, 3:5] / cell).astype(np.int64) - y0).T
    rows_, cols = grid.shape

    def cover(x, y):
        v = np.zeros(len(x), np.int8)
        ok = (x >= 0) & (x < cols) & (y >= 0) & (y < rows_)
        v[ok] = grid[y[ok], x[ok]]
        return v

    lo, hi = np.full(len(ids), 2, np.int8), np.zeros(len(ids), np.int8)
    wide = (cx1 - cx0 >= WIDE) | (cy1 - cy0 >= WIDE)
    for i in range(WIDE):
        for j in range(WIDE):
            on = ~wide & (cx0 + i <= cx1) & (cy0 + j <= cy1)
            v = cover(cx0 + i, cy0 + j)
            lo = np.where(on, np.minimum(lo, v), lo)
            hi = np.where(on, np.maximum(hi, v), hi)
    for k in np.flatnonzero(wide).tolist():
        xs, ys = np.meshgrid(np.arange(cx0[k], cx1[k] + 1), np.arange(cy0[k], cy1[k] + 1))
        v = cover(xs.ravel(), ys.ravel())
        lo[k], hi[k] = v.min(), v.max()
    hide = lo == 2
    edge = np.flatnonzero((hi >= 1) & ~hide)
    if len(edge):
        hide[edge[_over_buildings(oc, town, ids[edge], a[edge, 1:])]] = True
    return np.sort(ids[hide])


def _over_buildings(oc, town, ids, box):
    """Which of these outlines (ids, boxes minx, maxx, miny, maxy) overlap a building of town."""
    import shapely
    w, s, e, n = town.bbox
    local = city.Local((s + n) / 2, (w + e) / 2)   # one flat frame: overlapping or not does not depend on it
    out = np.zeros(len(ids), bool)
    block = np.floor(box[:, [0, 2]] / EDGE_BLOCK).astype(np.int64)
    order = np.lexsort((block[:, 1], block[:, 0]))
    first = np.flatnonzero(np.r_[True, (np.diff(block[order], axis=0) != 0).any(axis=1)])
    seen = {}
    for g in np.split(order, first[1:]):
        b = box[g]
        near = town.buildings(b[:, 0].min(), b[:, 2].min(), b[:, 1].max(), b[:, 3].max(), local, seen)
        if not near:
            continue
        mine = oc.decode(ids[g].tolist(), local)
        at = np.array([k for k, i in enumerate(ids[g].tolist()) if i in mine], np.intp)
        if not len(at):
            continue
        polys = np.array([mine[i][0] for i in ids[g][at].tolist()], object)
        theirs = np.array([p for p, _ in near.values()], object)
        i, j = shapely.STRtree(theirs).query(polys, predicate="intersects")
        try:
            over = shapely.area(shapely.intersection(polys[i], theirs[j])) > 0
        except shapely.errors.GEOSException:   # an outline that crosses itself
            over = shapely.area(shapely.intersection(shapely.make_valid(polys[i]), shapely.make_valid(theirs[j]))) > 0
        out[g[at[i[over]]]] = True
    return out


def _area_tile(m, z, x, y, hide=None):
    """One area's map square. Below city.MIN_ZOOM: the four of the next zoom made smaller. Up to KEPT_ZOOM
    they are kept in the area's file (table LOW; without what hide leaves out: LOW_<its tag>): the first
    zoomed-out one takes many of them."""
    c = _city(m["id"])
    if z > KEPT_ZOOM:
        return city.tile_png(c, z, x, y, hide)
    with _low_lock:   # one at a time: the same squares are wanted by all of them
        return _low(m, c, z, x, y, hide)


def _low_table(hide):
    return LOW if hide is None else f"{LOW}_{hide.tag}"


def _low(m, c, z, x, y, hide=None):
    table = _low_table(hide)
    try:
        got = c.conn().execute(f"SELECT png FROM {table} WHERE z = ? AND x = ? AND y = ?", (z, x, y)).fetchone()
        if got:
            return got[0]
    except sqlite3.OperationalError:   # none kept yet (a closed file: ProgrammingError, it ends here)
        pass
    png = (city.tile_png(c, z, x, y, hide) if z >= city.MIN_ZOOM
           else city.low_tile(m["bbox"], z, x, y, lambda *at: _low(m, c, *at, hide)))
    try:
        db = sqlite3.connect(f"file:{path(m['id']).as_posix()}?mode=rw", uri=True, timeout=5)   # rw: never a new file
        try:
            with db:
                if hide is not None and not db.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (table,)).fetchone():
                    for old, in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name GLOB ?",
                                           (f"{LOW}_*",)).fetchall():   # those of other city data
                        db.execute(f"DROP TABLE {old}")
                db.execute(f"CREATE TABLE IF NOT EXISTS {table}(z INTEGER, x INTEGER, y INTEGER, png BLOB, PRIMARY KEY(z, x, y)) WITHOUT ROWID")
                db.execute(f"INSERT OR REPLACE INTO {table} VALUES(?,?,?,?)", (z, x, y, png))
        finally:
            db.close()
    except sqlite3.Error:   # read-only or full disk: drawn again next time
        pass
    return png


def warm():
    """In the background, at start and after a download: the zoomed-out squares, so that the first look
    from far away does not wait for them (about a minute for a large area, once). With city data: first
    those without what it stands for (what the page asks for), then the others."""
    import analysis
    town = analysis.CITY
    for m in areas.metas():
        if not m.get("outlines"):
            continue
        try:
            todo = list(city.tiles_covering(m["bbox"], (city.MIN_ZOOM, *city.LOW_ZOOMS, KEPT_ZOOM)))
            for hide in ([under_city(m, town)] if town else []) + [None]:
                have = set()
                try:
                    have = set(_city(m["id"]).conn().execute(f"SELECT z, x, y FROM {_low_table(hide)}"))
                except sqlite3.OperationalError:
                    pass
                for at in todo:
                    if at not in have:
                        t0 = time.monotonic()
                        _area_tile(m, *at, hide)
                        time.sleep(min(1.0, time.monotonic() - t0))   # half of the time for the rest of the app
        except (OSError, sqlite3.Error, ValueError):   # the area is being removed or replaced
            continue


def tile(z, x, y, under=None):
    """One map square (PNG): the outlines of every area there, the newest area on top. under: the city data
    (city.City) the page shows above them: what it stands for is left out (under_city())."""
    from PIL import Image
    png = None
    for m in reversed(having(*city.tile_bounds(z, x, y))):
        one = _area_tile(m, z, x, y, under_city(m, under) if under is not None else None)
        if png is None:
            png = one
        else:
            below = Image.open(io.BytesIO(png)).convert("RGBA")
            below.alpha_composite(Image.open(io.BytesIO(one)).convert("RGBA"))
            buf = io.BytesIO()
            below.save(buf, "PNG")
            png = buf.getvalue()
    return png or _empty()


def _empty():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGBA", (256, 256), (0, 0, 0, 0)).save(buf, "PNG")
    return buf.getvalue()


def roof_at(lon, lat, near=0.0, under=None):
    """The roof (m above sea level) of the outline the map shows at this point, or None. under: as in tile()."""
    for m in having(lon, lat, lon, lat):
        try:
            hide = under_city(m, under) if under is not None else None
            h = city.building_at(_city(m["id"]), lon, lat, near, hide)["h"]
        except sqlite3.Error:   # being replaced or removed just now
            continue
        if h is not None:
            return h
    return None
