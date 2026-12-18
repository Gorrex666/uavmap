"""The samples of a route check as columns (route_file.py): the same values as the dicts of before, and the bytes
the page reads (static/app.js checkFile(), test/test_check_file.js)."""
import libpath  # noqa: F401  (lib/ on the path)
import json
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import numpy as np
except ImportError:
    raise unittest.SkipTest("numpy needed")

import route_file


def made_up(n, seed=1):
    rnd = random.Random(seed)
    p = route_file.Points(np.sort(np.array([rnd.randrange(4) for _ in range(n)], int)), *(np.array([rnd.random() for _ in range(n)]) for _ in range(4)))
    p.d = np.cumsum(p.d)
    for k in p.FLOATS[4:]:
        setattr(p, k, np.array([math.nan if rnd.random() < .3 else rnd.uniform(-5, 90) for _ in range(n)]))
    p.cov = np.array([rnd.randrange(3) for _ in range(n)], np.uint8)
    return p


def strips(pts):
    """Up to 0.586: every sample's strip, one by one."""
    out = []
    wrap = lambda v: (v + 180) % 360 - 180 if abs(v) > 180 else v   # noqa: E731
    half = [[wrap(a["lon"] + wrap(b["lon"] - a["lon"]) / 2), (a["lat"] + b["lat"]) / 2] for a, b in zip(pts, pts[1:])]
    for i, p in enumerate(pts):
        here = [p["lon"], p["lat"]]
        out.append([c for c in half[i - 1:i] if i and c != here] + [here] + [c for c in half[i:i + 1] if c != here])
    return out


class RouteFileTest(unittest.TestCase):
    def test_there_and_back(self):
        for n in (0, 1, 2, 7, 500):
            check = {"pts": made_up(n, n), "total": 12.5, "text": "ñ <mission>", "wps": [{"lat": 1}]}
            data = b"".join(route_file.pack(check))
            back = route_file.unpack(data)
            self.assertEqual(back, check)
            self.assertEqual(json.loads(json.dumps(route_file.plain(back))), route_file.plain(check))   # nothing but plain values
            self.assertEqual(int.from_bytes(data[:4], "little") % 8, 4)                             # the arrays start at a multiple of 8
            if n:
                for bad in (data[:-1], data + b"0"):
                    with self.assertRaises(ValueError):
                        route_file.unpack(bad)
                self.assertEqual(route_file.Points.of(list(check["pts"])), check["pts"])

    def test_no_data_is_none_and_never_zero(self):
        p = made_up(3)
        p.ob[:], p.ground[:] = [0.0, math.nan, 4.0], [math.nan, 0.0, math.nan]
        self.assertEqual([q["ob"] for q in p], [0.0, None, 4.0])
        self.assertEqual([q["ground"] for q in p], [None, 0.0, None])
        self.assertEqual(p[-1]["ob"], 4.0)
        with self.assertRaises(IndexError):
            p[3]

    def test_strips(self):
        lon = [-58.4, -58.39, -58.39, -58.38, 179.9999, -179.9999, -179.9998]   # two alike; over the date line
        lat = [-34.6, -34.6, -34.6, -34.61, 10.0, 10.0, 10.001]
        for at in (range(0, 4), range(4, 7), range(3, 4)):
            a = [np.array([v[i] for i in at]) for v in (lat, lon)]
            p = route_file.Points(np.zeros(len(at), int), np.zeros(len(at)), np.zeros(len(at)), *a)
            self.assertEqual([q["strip"] for q in p], strips(list(p)))


if __name__ == "__main__":
    unittest.main()
