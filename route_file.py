"""A route check's samples (every 2 m) as arrays, and the file and answer to the page made of them.

Until 0.586 every sample was a dict, and the answer was JSON text: 16 MB for a 96 km route, slow to write,
to send and to read. Now:
    4 bytes     length of the JSON text that follows (padded with spaces: the arrays start at a multiple of 8)
    JSON        the check without its samples, and "points": how many
    float64     t, d, lat, lon, ob, ground, ob_line, city_h, suspect: each for all samples; nan = no data
    int32       leg; then uint8 cov
all little-endian. The page reads it in checkFile() (static/app.js). Saved in missions/ as <name>.check; checks
saved before (<name>.json) open as before.
"""
import json

import numpy as np


def strip_points(lat, lon):
    """Each sample covers the route from halfway to its neighbours: (points (lon, lat) of all samples in a
    row, 1 to 3 each; sample i's are first[i] to first[i + 1])."""
    n = len(lat)
    here = np.column_stack((lon, lat))
    to = np.diff(lon)
    x = lon[:-1] + np.where(np.abs(to) > 180, (to + 180) % 360 - 180, to) / 2
    x = np.where(np.abs(x) > 180, (x + 180) % 360 - 180, x)
    half = np.column_stack((x, (lat[:-1] + lat[1:]) / 2))   # halfway to the next sample
    left, right = np.zeros(n, bool), np.zeros(n, bool)
    left[1:] = (half != here[1:]).any(1)
    right[:-1] = (half != here[:-1]).any(1)
    first = np.concatenate(([0], np.cumsum(1 + left.astype(np.int32) + right)))
    out = np.empty((first[-1], 2))
    out[first[:-1][left]] = half[left[1:]]
    out[first[:-1] + left] = here
    out[(first[:-1] + left + 1)[right]] = half[right[:-1]]
    return out, first.astype(np.int32)


class Points:
    """The samples column by column; points[i] gives one as a dict (None: no data), as they were before."""
    FLOATS = ("t", "d", "lat", "lon", "ob", "ground", "ob_line", "city_h", "suspect")

    def __init__(self, leg, t, d, lat, lon):
        n = len(d)
        self.leg, self.t, self.d, self.lat, self.lon = leg, t, d, lat, lon
        self.ob, self.ground, self.ob_line, self.city_h, self.suspect = (np.full(n, np.nan) for _ in range(5))
        self.cov = np.zeros(n, np.uint8)
        self._strips = None

    @classmethod
    def of(cls, rows):
        """From a check saved before (a list of dicts)."""
        def column(k):
            return np.array([np.nan if p.get(k) is None else p[k] for p in rows], float)
        out = cls(np.array([p["leg"] for p in rows], int), *(column(k) for k in cls.FLOATS[:4]))
        for k in cls.FLOATS[4:]:
            setattr(out, k, column(k))
        out.cov = np.array([p.get("cov") or 0 for p in rows], np.uint8)
        return out

    @property
    def strips(self):
        if self._strips is None:
            self._strips = strip_points(self.lat, self.lon)
        return self._strips

    def strip(self, i):
        """One sample's strip as a list of [lon, lat]."""
        xy, first = self.strips
        return xy[first[i]:first[i + 1]].tolist()

    def __len__(self):
        return len(self.d)

    def __getitem__(self, i):
        if not -len(self) <= i < len(self):
            raise IndexError(i)
        i %= len(self)

        def value(k):
            v = getattr(self, k)[i].item()
            return None if v != v else v
        return {"leg": int(self.leg[i]), "t": value("t"), "d": value("d"), "lat": value("lat"), "lon": value("lon"),
                "strip": self.strip(i), "ob": value("ob"), "ground": value("ground"), "ob_line": value("ob_line"),
                "cov": int(self.cov[i]), "city_h": value("city_h"), "suspect": value("suspect")}

    def __iter__(self):
        return (self[i] for i in range(len(self)))

    def __eq__(self, other):
        return isinstance(other, Points) and len(self) == len(other) and all(
            np.array_equal(getattr(self, k), getattr(other, k), equal_nan=k in self.FLOATS) for k in (*self.FLOATS, "leg", "cov"))


def plain(check):
    """A check with its samples as a list of dicts (tests and tools)."""
    return {**check, "pts": list(check["pts"])}


def pack(check):
    """The pieces (bytes-like) of the file and of the answer to the page."""
    p = check["pts"]
    text = json.dumps({**{k: v for k, v in check.items() if k != "pts"}, "points": len(p)}, separators=(",", ":")).encode()
    text += b" " * (-(4 + len(text)) % 8)
    columns = [np.ascontiguousarray(getattr(p, k), "<f8") for k in p.FLOATS]
    return [len(text).to_bytes(4, "little") + text, *(memoryview(c).cast("B") for c in columns if len(c)),
            np.asarray(p.leg, "<i4").tobytes() + np.asarray(p.cov, np.uint8).tobytes()]


def unpack(data):
    """The check from its bytes."""
    size = int.from_bytes(data[:4], "little")
    check, at = json.loads(data[4:4 + size]), 4 + size
    n = check.pop("points")
    if len(data) != at + n * (8 * len(Points.FLOATS) + 5):
        raise ValueError("damaged route check file")
    columns = np.frombuffer(data, "<f8", n * len(Points.FLOATS), at).reshape(-1, n) if n else np.zeros((len(Points.FLOATS), 0))
    at += columns.nbytes
    leg = np.frombuffer(data, "<i4", n, at)
    p = Points(leg, *columns[:4])
    for k, c in zip(Points.FLOATS[4:], columns[4:]):
        setattr(p, k, c)
    p.cov = np.frombuffer(data, np.uint8, n, at + leg.nbytes)
    check["pts"] = p
    return check
