"""A line of sight as bytes (los_profiles.py, "v": 4): written and read back, sent from memory while its
file is written, then from the file; the text of checks saved up to 0.579 still opens."""
import libpath  # noqa: F401  (lib/ on the path)
import gzip
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from argparse import Namespace
from contextlib import redirect_stdout
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed") from None

import analysis
import app
import fast
import los_profiles
import los_settings
import route_file

MISSION = (Path(__file__).resolve().parent.parent / "demo" / "demo_flight.mission").read_text()
GAP = los_profiles.GAP


def made_up(text, fake=False, **k):
    return REAL_LOS(text, True, **k)   # made-up heights, saved as if real


REAL_LOS, REAL_ANALYZE = analysis.line_of_sight, analysis.analyze


def block(city, ob, mx, steps):
    """heights in metres, every ray in all three tables"""
    n = len(steps)
    return los_profiles.encode([np.array(v, float) for v in (city, ob, mx)], steps, [5.0 * s - 1 for s in steps],
                               np.zeros(n), np.zeros(n, np.int8))


class FormatTest(unittest.TestCase):
    def result(self, *parts):
        return {"v": 4, "rays": [0, 3, 7], "home_pt": {"lat": 1.5, "lon": 2, "src": "ñandú"}, "suspect": None, "info": {"a": 1},
                "prof": los_profiles.Profiles(5.0, parts)}

    def test_written_and_read_back(self):
        nan = np.nan
        a = block([10, 20.04, nan, 5, 6], [10, 20.04, nan, 5, 7], [10, 20.04, nan, 5, 7], [3, 2])
        b = block([1, 2, 3], [1, 2, 3], [1, 9, 3], [3])
        r = self.result(([3, 7], a), ([9], b))
        pieces = los_profiles.pack(r)
        data = b"".join(pieces)
        head = int.from_bytes(data[:4], "little")
        self.assertEqual((4 + head) % 8, 0)   # the arrays start where the page can read them in place
        got = los_profiles.unpack(data)
        self.assertEqual({k: v for k, v in got.items() if k != "prof"}, {k: v for k, v in r.items() if k != "prof"})
        self.assertEqual(got["prof"], r["prof"])
        t = {k: {j: v.tolist() for j, v in got["prof"][k].items()} for k in los_profiles.TABLES}
        self.assertEqual(t["city"], {3: [100, 200, GAP], 7: [50, 60], 9: [10, 20, 30]})
        self.assertEqual(t["ob"], {3: [100, 200, GAP], 7: [50, 70], 9: [10, 20, 30]})
        self.assertEqual(t["max"], {3: [100, 200, GAP], 7: [50, 70], 9: [10, 90, 30]})
        # a table's ray is only there when it differs from "city"
        self.assertEqual([len(h) for h in a.h], [5, 2, 2])
        with self.assertRaises(ValueError):
            los_profiles.unpack(data[:-2] + b"\0\0\0\0")

    def test_heights_over_3276_m_take_four_bytes(self):
        low, high = block([1, 2], [1, 2], [1, 2], [2]), block([3276.7, 6000, np.nan], *[[3276.7, 6000, np.nan]] * 2, [3])
        self.assertEqual((low.h[0].dtype, high.h[0].dtype), (np.int16, np.int32))
        self.assertEqual(block([3276.7], [0], [0], [1]).h[0].dtype, np.int16)
        got = los_profiles.unpack(b"".join(los_profiles.pack(self.result(([0], low), ([3], high)))))
        self.assertEqual([got["prof"]["city"][j].tolist() for j in (0, 3)], [[10, 20], [32767, 60000, los_profiles.GAP32]])

    def test_some_rays_taken_out_of_a_block(self):
        b = block(range(9), [0, 1, 2, 9, 9, 5, 6, 7, 8], range(9), [3, 2, 4])
        c = b.take([1, 2])
        whole, part = (los_profiles.Profiles(5.0, [(range(len(x.steps)), x)]) for x in (b, c))
        for name in los_profiles.TABLES:
            self.assertEqual([v.tolist() for v in part[name].values()], [v.tolist() for v in whole[name].values()][1:])
        self.assertEqual(c.sizes().tolist(), b.sizes().tolist()[1:])

    def highs(self, data):
        """The highest of every 16 steps in the bytes, per table, or None without them."""
        n = int.from_bytes(data[:4], "little")
        s = json.loads(data[4:4 + n])["steps"]
        at = 4 + n + 12 * s["rays"] + (s["rays"] + 3) // 4 * 4 + sum(s["total"]) * (4 if s["wide"] else 2)
        own = np.frombuffer(data, "u1", s["rays"], 4 + n + 12 * s["rays"])
        if "high" not in s:
            return own, None
        return own, np.split(np.frombuffer(data, "<i4" if s["wide"] else "<i2", offset=at), np.cumsum(s["high"])[:2])

    def test_the_highest_of_every_16_steps_goes_along(self):
        rnd = np.random.default_rng(1)
        for size, dtype in ((300, np.int16), (6000, np.int32)):
            parts, first = [], 0
            for _ in range(3):
                steps = rnd.permutation([1, 2, 15, 16, 17, 31, 32, 33, 100, 7])
                city_, other = (rnd.uniform(-50, size, steps.sum()) for _ in range(2))
                city_[rnd.random(len(city_)) < 0.01] = np.nan
                keep = np.repeat(rnd.random(len(steps)) < 0.5, steps)
                parts.append((range(first, first + len(steps)), block(city_, np.where(keep, city_, other), np.fmax(city_, other), steps)))
                first += len(steps)
            self.assertEqual(parts[0][1].h[0].dtype, dtype)
            r = self.result(*parts)
            data = b"".join(los_profiles.pack(r))
            own, highs = self.highs(data)
            self.assertEqual(los_profiles.unpack(data)["prof"], r["prof"])
            self.assertEqual(highs is None, fast.lib() is None)
            for t, table in enumerate(highs or ()):
                want, gaps = [], []
                for _, b in parts:
                    n, at = b.where(t)
                    for ray in np.flatnonzero(b.has(t)):
                        h = b.h[t][at[ray]:at[ray] + n[ray]].tolist()
                        want += [max(h[max(k - 1, 0):k + 16]) for k in range(0, len(h), 16)]
                    gaps += [bool(b.has(t)[ray]) and min(b.h[t][at[ray]:at[ray] + n[ray]]) in (GAP, los_profiles.GAP32) for ray in range(len(n))]
                self.assertEqual(table.tolist(), want)
                self.assertEqual(((own & 16 << t) > 0).tolist(), gaps)
            with patch.object(los_profiles.fast, "lib", lambda: None):   # without the library: the page looks at every step
                plain = b"".join(los_profiles.pack(r))
            self.assertIsNone(self.highs(plain)[1])
            self.assertEqual(los_profiles.unpack(plain)["prof"], r["prof"])

    def test_no_rays(self):
        got = los_profiles.unpack(b"".join(los_profiles.pack(self.result())))
        self.assertEqual(got["prof"]["city"], {})


class SavedLosTest(unittest.TestCase):
    """compute() gives the line of sight at once; its file is written meanwhile, then used."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.cache = Path(d.name) / "missions"
        self.calls = 0

        def counted(*a, **k):
            self.calls += 1
            return made_up(*a, **k)
        for p in (patch.object(app, "CACHE", self.cache), patch.object(app, "DRAFTS", self.cache / "drafts"),
                  patch.object(app, "args", Namespace(fake_obstacles=False, preset="AUTO", project=None,
                                                      port=0, no_los=False)),
                  patch.object(app, "EE", {"project": None, "problem": None}),
                  patch.object(app, "ee_changed", lambda: False),
                  patch.object(analysis, "CITY", None),
                  patch.object(los_settings, "get", lambda: los_settings.parse("")),
                  patch.object(analysis, "line_of_sight", counted),
                  patch.object(analysis, "analyze",
                               lambda text, fake=False, home=None, mission=1: REAL_ANALYZE(text, True, home, mission))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.saved)   # nothing is being written when the folder goes

    def saved(self):
        app.SAVER.submit(int).result()

    def body(self, extra=None):
        return dict({"mission": MISSION, "preset": "AUTO"}, **(extra or {}))

    def test_from_memory_until_the_file_is_there(self):
        hold = threading.Event()
        app.SAVER.submit(hold.wait)
        first = app.compute("/api/los", self.body())
        self.assertIsInstance(first, app.NewLos)
        self.assertIs(app.compute("/api/los", self.body()), first)   # asked again: not worked out again
        hold.set()
        self.saved()
        self.assertEqual(app.unsaved, {})
        again = app.compute("/api/los", self.body())
        self.assertIsInstance(again, app.LosFile)
        self.assertEqual((again.path.name, self.calls), (first.stem + ".los.gz", 1))
        self.assertEqual(again.data(), first.data())
        self.assertGreater(len(los_profiles.unpack(again.data())["rays"]), 100)
        self.assertEqual([f.name for f in self.cache.glob("*.tmp")], [])
        draft = app.compute("/api/los", self.body({"draft": True, "home": {"lat": -34.57, "lon": -58.41}}))
        self.saved()
        self.assertTrue((self.cache / "drafts" / (draft.stem + ".los.gz")).is_file())
        links = sorted(f.read_text() for f in self.cache.glob("*.los-link"))   # route check -> its line of sight
        self.assertEqual(links, sorted([first.stem, draft.stem]))

    def test_a_draft_opened_while_it_is_written_becomes_a_mission(self):
        hold = threading.Event()
        app.SAVER.submit(hold.wait)
        draft = app.compute("/api/los", self.body({"draft": True}))
        app.read_los(draft.stem, promote=True)
        hold.set()
        self.saved()
        self.assertTrue((self.cache / (draft.stem + ".los.gz")).is_file())

    def test_a_full_disk_does_not_lose_the_result(self):
        with patch.object(app.gzip, "open", side_effect=OSError("No space left on device")), \
                redirect_stdout(io.StringIO()) as said:
            los = app.compute("/api/los", self.body())
            self.saved()
        self.assertIn("not saved", said.getvalue())
        self.assertGreater(len(los.data()), 10_000)
        self.assertEqual(app.unsaved, {})

    def ask(self, path, data=None, gz=True):
        req = urllib.request.Request(self.url + path, data=json.dumps(data).encode() if data else None,
                                     headers={"Content-Type": "application/json", "Accept-Encoding": "gzip" if gz else "identity"})
        with self.opener.open(req, timeout=60) as r:
            raw = r.read()
            self.assertEqual(int(r.headers["Content-Length"]), len(raw))
            raw = gzip.decompress(raw) if r.headers.get("Content-Encoding") == "gzip" else raw
            return raw if r.headers["Content-Type"] == app.BINARY else json.loads(raw)

    def serve(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        app.args.port = server.server_port
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)   # cleanups run last first: stop, then close the socket
        self.addCleanup(server.shutdown)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.url = f"http://127.0.0.1:{server.server_port}"

    def test_the_server_sends_it_and_a_saved_mission_has_it(self):
        self.serve()
        new = self.ask("/api/los", self.body())                      # from memory
        self.saved()
        self.assertEqual(self.ask("/api/los", self.body()), new)     # from the file, gzipped
        self.assertEqual(self.ask("/api/los", self.body(), gz=False), new)
        self.assertEqual(self.calls, 1)
        check = route_file.unpack(self.ask("/api/analyze", self.body()))
        (file,) = self.cache.glob("*.check")
        stem = file.stem
        self.assertEqual(route_file.unpack(file.read_bytes()), check)
        opened = route_file.unpack(self.ask(f"/api/mission/{stem}"))
        self.assertEqual((opened["wps"], opened["has_los"]), (check["wps"], True))
        self.assertEqual(self.ask(f"/api/mission_los/{stem}"), new)
        # a check saved up to 0.579: gzipped text, sent as it is for the page to read
        (link,) = self.cache.glob("*.los-link")
        (self.cache / (link.read_text() + ".los.gz")).unlink()
        old = {"v": 3, "rays": [0], "prof": {"city": {"0": [[0, 100], [20]]}, "ob": {"0": 0}, "max": {"0": 0}}}
        with gzip.open(self.cache / f"{stem}.los.json.gz", "wt") as f:
            json.dump(old, f)
        self.assertEqual(self.ask(f"/api/mission_los/{stem}"), old)
        (self.cache / f"{stem}.los.json.gz").unlink()
        self.assertFalse(route_file.unpack(self.ask(f"/api/mission/{stem}"))["has_los"])
        for path in (f"/api/mission_los/{stem}", "/api/mission_los/..%2Fx"):
            with self.assertRaises(urllib.error.HTTPError):
                self.ask(path)


if __name__ == "__main__":
    unittest.main()
