"""Line-of-sight results as text (analysis.RawJSON, los_json_chunks) and sent from their saved
file (app.LosFile): the page gets the same JSON as before, the app no longer holds it as Python
lists (a 25 km route took 4.7 GB, a 50 km one had the app killed)."""
import gzip
import json
import tempfile
import threading
import unittest
import urllib.request
from argparse import Namespace
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

try:
    import numpy  # noqa: F401
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed") from None

import analysis
import app
import los_settings

MISSION = (Path(__file__).resolve().parent.parent / "demo" / "demo_flight.mission").read_text()


def same_parts(result):
    """What must not change between two runs (timings in info do)."""
    return {k: v for k, v in result.items() if k != "info"}


class LosTextTest(unittest.TestCase):
    def setUp(self):
        for p in (patch.object(analysis, "CITY", None),
                  patch.object(los_settings, "get", lambda: los_settings.parse(""))):
            p.start()
            self.addCleanup(p.stop)

    def test_the_text_is_the_json_the_lists_gave(self):
        res = analysis.line_of_sight(MISSION, fake=True)
        real = analysis.build_profiles_many
        with patch.object(analysis, "build_profiles_many", lambda *a, **k: real(*a, **dict(k, as_json=False))):
            lists = analysis.line_of_sight(MISSION, fake=True)
        self.assertTrue(all(isinstance(v, analysis.RawJSON) for v in res["prof"]["city"].values()))
        text = "".join(analysis.los_json_chunks(res))
        sent = json.loads(text)
        self.assertEqual(sent["v"], 3)
        for table in sent["prof"].values():   # "v": 3 profiles: the v2 runs, half the numbers
            for j, x in table.items():
                table[j] = analysis.v3_to_v2(x)
        self.assertEqual(same_parts(sent), same_parts(json.loads(json.dumps(lists))))
        self.assertEqual(json.loads(text)["info"].keys(), lists["info"].keys())
        # "max" and "ob" as 0 where they equal "city" (no city data here: every ray)
        for src in ("max", "ob"):
            self.assertEqual(set(json.loads(text)["prof"][src].values()), {0}, src)

    def test_chunks_of_plain_values_and_an_empty_result(self):
        r = {"v": 2, "rays": [1], "prof": {"city": {1: [[0, 5], [3, 3]]}, "ob": {}, "max": {1: 0}}, "info": {"a": 1}}
        self.assertEqual(json.loads("".join(analysis.los_json_chunks(r))), json.loads(json.dumps(r)))
        self.assertEqual(json.loads("".join(analysis.los_json_chunks({"prof": {}}))), {"prof": {}})


class SavedLosTest(unittest.TestCase):
    """compute() saves the line of sight and returns its file; the handler sends it as it is."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.cache = Path(d.name) / "missions"
        real = analysis.line_of_sight
        real_analyze = analysis.analyze
        self.calls = 0

        def counted(text, fake=False, **k):
            self.calls += 1
            return real(text, True, **k)   # made-up heights, saved as if real
        for p in (patch.object(app, "CACHE", self.cache), patch.object(app, "DRAFTS", self.cache / "drafts"),
                  patch.object(app, "args", Namespace(fake_obstacles=False, preset="AUTO", project=None,
                                                      port=0, no_los=False)),
                  patch.object(app, "EE", {"project": None, "problem": None}),
                  patch.object(app, "ee_changed", lambda: False),
                  patch.object(analysis, "CITY", None),
                  patch.object(los_settings, "get", lambda: los_settings.parse("")),
                  patch.object(analysis, "line_of_sight", counted),
                  patch.object(analysis, "analyze",
                               lambda text, fake=False, home=None, mission=1: real_analyze(text, True, home, mission))):
            p.start()
            self.addCleanup(p.stop)

    def body(self, extra=None):
        return dict({"mission": MISSION, "preset": "AUTO"}, **(extra or {}))

    def test_saved_once_then_sent_from_the_file(self):
        first = app.compute("/api/los", self.body())
        self.assertIsInstance(first, app.LosFile)
        self.assertTrue(first.path.name.endswith(".los.json.gz"))
        got = json.loads("".join(app.los_text(first)))
        self.assertGreater(len(got["rays"]), 100)
        again = app.compute("/api/los", self.body())
        self.assertEqual((again.path, self.calls), (first.path, 1))   # from the file, not worked out again
        draft = app.compute("/api/los", self.body({"draft": True, "home": {"lat": -34.57, "lon": -58.41}}))
        self.assertEqual(draft.path.parent, self.cache / "drafts")
        links = sorted(f.read_text() for f in self.cache.glob("*.los-link"))   # route check -> its line of sight
        self.assertEqual(links, sorted([first.path.name.split(".")[0], draft.path.name.split(".")[0]]))

    def test_the_server_sends_it_gzipped_plain_and_with_a_saved_mission(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        app.args.port = server.server_port
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)   # cleanups run last first: stop, then close the socket
        self.addCleanup(server.shutdown)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        url = f"http://127.0.0.1:{server.server_port}"

        def ask(path, data=None, gz=True):
            req = urllib.request.Request(url + path, data=json.dumps(data).encode() if data else None,
                                         headers={"Content-Type": "application/json",
                                                  "Accept-Encoding": "gzip" if gz else "identity"})
            with opener.open(req, timeout=60) as r:
                raw = r.read()
                return json.loads(gzip.decompress(raw) if r.headers.get("Content-Encoding") == "gzip" else raw)
        new = ask("/api/los", self.body())                      # worked out, saved, sent from the file
        cached = ask("/api/los", self.body(), gz=False)          # from the file, decompressed for this page
        self.assertEqual(same_parts(new), same_parts(cached))
        self.assertEqual(self.calls, 1)
        check = ask("/api/analyze", self.body())
        stem = next(f.name[:-len(".json")] for f in self.cache.glob("*.json")
                    if not f.name.endswith((".meta.json", ".los.json")))
        opened = ask(f"/api/mission/{stem}")                     # a saved mission with its line of sight
        self.assertEqual(opened["wps"], check["wps"])
        self.assertEqual(same_parts(opened["los"]), same_parts(new))


if __name__ == "__main__":
    unittest.main()
