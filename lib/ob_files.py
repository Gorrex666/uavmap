"""Google's Open Buildings outlines as plain files: no account, no Earth Engine, no daily limit.

Earth Engine sends at most 5,000 outlines per request: hundreds of requests for a large area. Google also
publishes the same data set (Open Buildings v3) as files, one for each S2 cell of level 6 (about 140 km wide;
greater Buenos Aires: 650 MB), the ones its own download notebook uses. They are read here from beginning to
end while they come in, and outlines.py keeps the buildings of the area.

A file comes in pieces of PIECE bytes, PARALLEL at a time, into DATA/areas/google/<cell>.csv.gz. After Stop, an
error or a closed app the next download goes on with the pieces that are already there. A complete file is kept
KEEP_DAYS days, so that the next area nearby needs no download (not when the disk is nearly full).
"""
import http.client
import json
import math
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import numpy as np

import areas

URL = "https://storage.googleapis.com/open-buildings-data/v3/polygons_s2_level_6_gzip_no_header/{}_buildings.csv.gz"
LEVEL = 6
PIECE = 8 << 20            # larger: fewer new connections, but more to ask again when one is cut off
PARALLEL = 6
WAITS = (1, 3, 8, 20)      # s before a piece is asked for again
TIMEOUT_S = 30
FIRST_WAITS, FIRST_TIMEOUT_S = (1,), 8   # the same for the first request: without an answer Earth Engine is asked soon
KEEP_DAYS = 7
FREE_GB = 5                # a file is not kept when less than this is free on the disk
TEXT = 4 << 20             # text handed out at a time, about this much


class Slow(Exception):
    """This connection needs longer for the files than Earth Engine would (Files.hurry)."""


# ---------------------------------------------------------------- which files
def cells(lon, lat, level=LEVEL):
    """The S2 cell of each point, as the files are named ("95bd"). S2: the sphere on a cube's six sides, each cut
    in four again and again, numbered along a Hilbert curve (s2geometry.io). Compared with Google's own library."""
    lon, lat = (np.radians(np.atleast_1d(np.asarray(v, float))) for v in (lon, lat))
    p = np.stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))
    n = np.arange(p.shape[1])
    axis = np.argmax(np.abs(p), 0)
    face = axis + 3 * (p[axis, n] < 0)
    x, y, z = p
    with np.errstate(divide="ignore", invalid="ignore"):
        u = np.choose(face, (y / x, -x / y, -x / z, z / x, z / y, -y / z))
        v = np.choose(face, (z / x, z / y, -y / z, y / x, -x / y, -x / z))
    side = 1 << level
    i, j = (np.clip(np.floor(side * np.where(t >= 0, 0.5 * np.sqrt(1 + 3 * np.abs(t)), 1 - 0.5 * np.sqrt(1 + 3 * np.abs(t)))), 0, side - 1)
            .astype(np.int64) for t in (u, v))
    turn, place = face & 1, np.zeros(len(n), np.int64)
    where = np.array([[0, 1, 3, 2], [0, 3, 1, 2], [2, 3, 1, 0], [2, 1, 3, 0]])
    for k in range(level - 1, -1, -1):
        q = where[turn, (i >> k & 1) * 2 + (j >> k & 1)]
        place = place << 2 | q
        turn = turn ^ np.array([1, 0, 0, 3])[q]
    digits = (3 + 2 * level + 1 + 3) // 4
    number = (face << (2 * level + 1) | place << 1 | 1) << (4 * digits - 4 - 2 * level)
    return [f"{int(v):0{digits}x}".rstrip("0") for v in number]


def tokens(bbox, margin_m=500.0):
    """The files that can hold a building of the box. They go by the building's centre, so the box is taken a
    little larger; a cell is far larger than the largest area: it cannot lie inside without crossing the edge."""
    w, s, e, n = grown(bbox, margin_m)
    k = max(2, int(max((e - w) * areas.KX, (n - s) * areas.KY) / 25))
    a, b = np.linspace(w, e, k), np.linspace(s, n, k)
    lon = np.concatenate((a, a, np.full(k, w), np.full(k, e)))
    lat = np.concatenate((np.full(k, s), np.full(k, n), b, b))
    return sorted(set(cells(lon, lat)))


def grown(bbox, margin_m):
    w, s, e, n = bbox
    dx, dy = margin_m / (areas.KX * math.cos(math.radians((s + n) / 2))), margin_m / areas.KY
    return w - dx, s - dy, e + dx, n + dy


def folder():
    return areas.DIR / "google"


# ---------------------------------------------------------------- getting them
def ask(url, first, last, stopped=lambda: False, got=lambda n: None, timeout=None):
    """Bytes first..last of a file: (bytes, size of the whole file, its version). got(n): n more bytes came."""
    request = urllib.request.Request(url, headers={"Range": f"bytes={first}-{last}", "User-Agent": "uavmap"})
    with urllib.request.urlopen(request, timeout=timeout or TIMEOUT_S) as answer:
        about = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", answer.headers.get("Content-Range") or "")
        if answer.status != 206 or not about or int(about[1]) != first:
            raise ValueError("Google's server did not send the part that was asked for")
        out, want = [], int(about[2]) - first + 1
        while want > 0:
            if stopped():
                raise areas.Stopped()
            some = answer.read(min(want, 1 << 16))
            if not some:
                raise OSError("the connection was cut off")
            out.append(some)
            want -= len(some)
            got(len(some))
    return b"".join(out), int(about[3]), answer.headers.get("ETag") or ""


class File:
    """One file, complete or on its way. done: the pieces that are here."""

    def __init__(self, token):
        self.token, self.url = token, URL.format(token)
        self.path, self.note = folder() / f"{token}.csv.gz", folder() / f"{token}.json"
        self.size, self.version, self.done = None, "", set()
        try:
            about = json.loads(self.note.read_text())
            if about["piece"] == PIECE and self.path.stat().st_size == about["size"]:
                self.size, self.version, self.done = about["size"], about["version"], set(about["done"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def pieces(self):
        return math.ceil(self.size / PIECE)

    def length(self, i):
        return min(PIECE, self.size - i * PIECE)

    def left(self):
        """Bytes still to come."""
        return self.size - sum(map(self.length, self.done))

    def complete(self):
        return self.size is not None and len(self.done) == self.pieces()

    def look(self, stopped):
        """Ask Google for its size. False: there is no such file (no buildings there)."""
        if self.complete():
            return True
        try:
            _, size, version = again(lambda: ask(self.url, 0, 0, timeout=FIRST_TIMEOUT_S), stopped, FIRST_WAITS)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False
            raise
        if (size, version) != (self.size, self.version):   # new, or Google changed it: from the beginning
            self.size, self.version, self.done = size, version, set()
        return True

    def room(self):
        """Make an empty file of that size, unless a part of it is here already."""
        if self.done:
            return
        folder().mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(folder()).free < self.size + 5e8:
            raise OSError(f"not enough disk space for Google's file ({self.size / 1e6:,.0f} MB)")
        areas.unlink(self.note)
        with open(self.path, "wb") as f:
            f.truncate(self.size)
        self.save()

    def save(self):
        tmp = self.note.with_name(self.note.name + ".tmp")
        tmp.write_text(json.dumps({"size": self.size, "version": self.version, "piece": PIECE, "done": sorted(self.done)}))
        areas.replace(tmp, self.note)

    def remove(self):
        for f in (self.note, self.path):
            areas.unlink(f)


def again(fn, stopped, waits=WAITS):
    """fn(), tried again after a bad connection."""
    for wait in waits + (None,):
        try:
            return fn()
        except (OSError, http.client.HTTPException) as e:   # URLError and time-outs are OSErrors
            if wait is None or isinstance(e, urllib.error.HTTPError) and e.code not in (408, 429, 500, 502, 503, 504):
                raise
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if stopped():
                raise areas.Stopped()
            time.sleep(0.1)


class Files:
    """The files of a box: text() gives their lines while they come in."""

    def __init__(self, bbox, stopped=lambda: False):
        self.user_stopped, self.off = stopped, threading.Event()
        self.files = [f for f in map(File, tokens(bbox)) if f.look(stopped)]
        self.size = sum(f.size for f in self.files)
        self.to_come = self.was_to_come = sum(f.left() for f in self.files)
        self.lock = threading.Condition()
        self.hurry = None            # s: text() raises Slow when what is still to come would take longer than this
        self.t0 = None

    def stopped(self):
        return self.off.is_set() or self.user_stopped()

    def speed(self):
        """Bytes per second so far, None in the first seconds."""
        s = time.monotonic() - self.t0 if self.t0 else 0
        return (self.was_to_come - self.to_come) / s if s >= 4 else None

    def _got(self, n):
        with self.lock:
            self.to_come -= n

    def _piece(self, file, i):
        came = [0]

        def got(n):
            came[0] += n
            self._got(n)

        def once():
            self._got(-came[0])      # what a cut connection had brought is asked for again
            came[0] = 0
            first = i * PIECE
            data, size, version = ask(file.url, first, first + file.length(i) - 1, self.stopped, got)
            if (size, version) != (file.size, file.version) or len(data) != file.length(i):
                raise OSError("Google changed the file meanwhile: try again")
            return data
        data = again(once, self.stopped)
        with self.lock:
            with open(file.path, "r+b") as f:
                f.seek(i * PIECE)
                f.write(data)
            file.done.add(i)
            file.save()
            self.lock.notify_all()

    def _wait(self, file, i, jobs):
        """Until piece i is here; an error of the download is raised here."""
        with self.lock:
            while i not in file.done:
                if self.user_stopped():
                    raise areas.Stopped()
                job = jobs.get(i)
                if job is not None and job.done() and job.exception():
                    raise job.exception()
                speed = self.speed()
                if self.hurry is not None and speed is not None and self.to_come > speed * self.hurry:
                    raise Slow(f"{speed / 1e6:.1f} MB/s")
                self.lock.wait(0.2)

    @contextmanager
    def _coming(self):
        """The missing pieces are on their way: [(file, {piece: its job})]."""
        for f in self.files:
            f.room()
        self.t0 = time.monotonic()
        with ThreadPoolExecutor(PARALLEL) as ex:
            try:
                yield [(f, {i: ex.submit(self._piece, f, i) for i in range(f.pieces()) if i not in f.done}) for f in self.files]
            finally:
                self.off.set()       # an error, Stop: the pieces on their way end too
                ex.shutdown(wait=True, cancel_futures=True)

    def text(self):
        """Whole lines, about TEXT bytes at a time, in the files' order."""
        with self._coming() as files:
            for file, jobs in files:
                yield from self._lines(file, jobs)

    def bring(self):
        """Only get the pieces: text() of a later Files reads them."""
        with self._coming() as files:
            for file, jobs in files:
                for i in sorted(jobs):
                    self._wait(file, i, jobs)

    def _lines(self, file, coming):
        unzip, rest, inside = zlib.decompressobj(31), b"", False
        try:
            with open(file.path, "rb", buffering=0) as f:   # no buffer: it would hold bytes of a piece from before it came
                for i in range(file.pieces()):
                    self._wait(file, i, coming)
                    f.seek(i * PIECE)
                    data, want = b"", file.length(i)
                    while len(data) < want:
                        some = f.read(want - len(data))
                        if not some:
                            raise zlib.error("a part of it is gone")
                        data += some
                    while data:
                        if unzip.eof:    # a .gz file may be several, one after the other
                            unzip = zlib.decompressobj(31)
                        inside = True
                        text = unzip.decompress(data, TEXT)
                        data = unzip.unconsumed_tail or unzip.unused_data
                        while not data and not unzip.eof:   # all read, but not all of it given yet
                            more = unzip.decompress(b"", TEXT)
                            if not more:
                                break
                            text += more
                        cut = text.rfind(b"\n") + 1
                        if cut:
                            yield rest + text[:cut]
                            rest = text[cut:]
                        else:
                            rest += text
                        if self.user_stopped():
                            raise areas.Stopped()
            if inside and not unzip.eof:
                raise zlib.error("it ends too early")
        except zlib.error as e:          # damaged on the disk: not used again
            file.remove()
            raise OSError(f"Google's file {file.path.name} is damaged: {e}") from e
        if rest:
            yield rest + b"\n"

    def finish(self):
        """All read: kept for the next area nearby, or removed when the disk is nearly full."""
        if shutil.disk_usage(areas.DIR).free < FREE_GB * 1e9:
            self.remove()
        for f in self.files:         # KEEP_DAYS count from now
            if f.note.is_file():
                os.utime(f.note)

    def remove(self):
        for f in self.files:
            f.remove()


def tidy():
    """At start: files not used for KEEP_DAYS days go."""
    if not folder().is_dir():
        return
    for f in folder().iterdir():
        try:
            note = f.with_name(f.name.split(".")[0] + ".json")
            if time.time() - (note if note.is_file() else f).stat().st_mtime > KEEP_DAYS * 86400:
                f.unlink(missing_ok=True)
        except OSError:
            pass
