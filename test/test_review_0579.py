"""0.579: fly-by-home waypoints, loops inside loops, the recording clock, saved checks and memory."""
import libpath  # noqa: F401  (lib/ on the path)
import contextlib
import io
import json
import struct
import tempfile
import types
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    import shapely  # noqa: F401
except ImportError:
    raise unittest.SkipTest("numpy and shapely needed")

import analysis
import app
import areas
import build_city
import los_profiles
import los_settings
import mission_edit
import mission_io as mio
import radio_feed


def wp(n, lat, lon, action="WAYPOINT", p1=0, p2=0, p3=0, flag=0, alt=60):
    return (f'<missionitem no="{n}" action="{action}" lat="{lat}" lon="{lon}" alt="{alt}" parameter1="{p1}" '
            f'parameter2="{p2}" parameter3="{p3}" flag="{flag}"></missionitem>')


def mission(*items, home=None):
    meta = f'<mwp home-x="{home[1]}" home-y="{home[0]}"></mwp>' if home else ""
    return "<mission>" + meta + "".join(items) + "</mission>"


def places(wps):
    return [(w["lat"], w["lon"]) for w in wps]


class FlyByHomeTest(unittest.TestCase):
    """INAV (navigation.c, mapWaypointToLocalPosition): flag 72, or the position 0, 0 = home."""
    A, B, C = wp(1, 10, 20), wp(2, 10.001, 20), wp(4, 10.003, 20, flag=165)
    HOME = (10.01, 20.01)

    def test_checked_at_home_whatever_the_file_says(self):
        for third in (wp(3, 0, 0, flag=72), wp(3, 10.5, 20.5, flag=72), wp(3, 0, 0), wp(3, 0, 0, "LAND")):
            text = mission(self.A, self.B, third, self.C, home=self.HOME)
            self.assertEqual(places(analysis.parse_mission(text))[2], self.HOME)
            arm = {"lat": 10.02, "lon": 20.0, "src": "UAV arm point"}   # home moves: so does the waypoint
            res = analysis.analyze(text, fake=True, home=arm)
            self.assertEqual(places(res["wps"])[2], (10.02, 20.0))
            self.assertEqual([w.get("at_home", False) for w in res["wps"]], [False, False, True, False])
            self.assertTrue(any(p["leg"] == 1 and p["t"] == 1 and p["lat"] == 10.02 for p in res["pts"]))

    def test_home_is_wp1_unless_that_one_is_flown_to_home_itself(self):
        text = mission(self.A, self.B, wp(3, 0, 0, flag=72), self.C)
        self.assertEqual(places(analysis.parse_mission(text))[2], (10, 20))
        first = mission(wp(1, 0, 0, flag=72), self.B, self.C)
        with self.assertRaisesRegex(ValueError, "Set home on map"):
            analysis.parse_mission(first)
        self.assertEqual(places(analysis.parse_mission(first, home={"lat": 1, "lon": 2}))[0], (1, 2))

    def test_editing_and_saving_keep_the_meaning(self):
        text = mission(self.A, self.B, wp(3, 10.5, 20.5, flag=72), self.C, home=self.HOME)
        r = mission_edit.edit(dict(mission=text, op="alt", index=2, alt=75))
        self.assertTrue(r["wps"][2]["at_home"])
        self.assertEqual(mio.items(mio.parse(r["mission"]))[2]["flag"], 72)
        # deleting the last one: flag 165 takes the place of 72, so 0, 0 says "home" now
        r = mission_edit.edit(dict(mission=text, op="delete", index=3))
        last = mio.items(mio.parse(r["mission"]))[-1]
        self.assertEqual((last["flag"], last["lat"], last["lon"]), (165, 0, 0))
        self.assertEqual(places(analysis.parse_mission(r["mission"]))[-1], self.HOME)
        self.assertEqual(mission_edit.export(dict(mission=r["mission"], home_ground=5), "keep")["problems"],
                         ["WP 3: position 0, 0: INAV flies it to home"])
        # moved on the map: a place of its own
        r = mission_edit.edit(dict(mission=text, op="move", index=2, lat=10.002, lon=20.002))
        self.assertNotIn("at_home", r["wps"][2])
        self.assertEqual(places(analysis.parse_mission(r["mission"]))[2], (10.002, 20.002))

    def test_the_way_home_is_said_not_to_be_checked(self):
        rth = wp(3, 0, 0, "RTH", flag=165)
        self.assertTrue(analysis.analyze(mission(self.A, self.B, rth), fake=True)["rth"])
        self.assertFalse(analysis.analyze(mission(self.A, self.B, self.C), fake=True)["rth"])

    def test_a_blank_line_before_the_xml_header(self):
        self.assertEqual(len(analysis.parse_mission('\n <?xml version="1.0"?>\n' + mission(self.A, self.C))), 2)


class JumpTest(unittest.TestCase):
    def path(self, *items):
        wps = analysis.parse_mission(mission(*items))
        return "".join(str(w["wp_index"] + 1) for w in wps)

    def test_a_loop_inside_a_loop_runs_in_full_every_time(self):
        def items(outer):
            return (wp(1, 10, 20), wp(2, 10.001, 20), wp(3, 10.002, 20), wp(4, 0, 0, "JUMP", 2, 1),
                    wp(5, 10.003, 20), wp(6, 0, 0, "JUMP", 1, outer), wp(7, 10.004, 20, flag=165))
        self.assertEqual(self.path(*items(1)), "123234" "123234" "5")
        self.assertEqual(self.path(*items(-1)), "123234" "123234")      # endless: one repeated cycle
        self.assertEqual(self.path(*items(0)), "123234" "5")


def frame(i):
    p = bytes([2]) + struct.pack(">iiHHHB", int((-34.6 + i * 1e-5) * 1e7), int(-58.4e7), 0, 0, 1060, 12)
    return bytes([0xC8, len(p) + 1]) + p + bytes([radio_feed.crc8(p)])


class RecordingClockTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        for p in (patch.object(radio_feed, "REC_DIR", self.d), patch.dict(radio_feed.replay),
                  patch.dict(radio_feed.recording_now)):
            p.start()
            self.addCleanup(p.stop)

    def load(self, times):
        with open(self.d / "flight_x.jsonl", "w") as f:
            f.write(json.dumps({"type": "header", "start": 1000.0}) + "\n")
            for i, t in enumerate(times):
                f.write(json.dumps({"t": round(t, 3), "x": frame(i).hex()}) + "\n")
        radio_feed.load_replay("flight_x.jsonl")
        return [t for t, _ in radio_feed.replay["frames"]], radio_feed.replay["skipped"]

    def test_a_clock_set_back_in_flight_loses_nothing(self):
        for back in (0.05, 5, 240):
            times = [i * 0.1 if i < 3000 else i * 0.1 - back for i in range(6000)]
            got, skipped = self.load(times)
            self.assertEqual((len(got), skipped), (6000, 0))
            self.assertTrue(all(a <= b for a, b in zip(got, got[1:])))
            self.assertAlmostEqual(got[-1], 599.9, delta=0.2 if back > 1 else back + 0.2)

    def test_one_damaged_time_does_not_stretch_the_flight(self):
        times = [i * 0.1 for i in range(100)]
        times[50] = 9e6
        got, skipped = self.load(times)
        self.assertEqual((len(got), skipped), (99, 1))
        self.assertAlmostEqual(got[-1], 9.9)

    def test_new_recordings_go_on_from_the_last_time(self):
        c = radio_feed.Clock()
        self.assertEqual([c(t) for t in (100, 101, 41, 42, 43.5)], [100, 101, 101, 102, 103.5])
        self.assertEqual(c(200), 260)                    # forward is a real pause: kept
        rec = radio_feed.Recorder("test")
        with contextlib.redirect_stdout(io.StringIO()), patch.object(radio_feed, "mission_text", lambda: None), \
                patch.object(radio_feed.time, "time", return_value=5000.0):
            rec.pre.append((70.0, frame(0)))             # 30 s before, by the recording's own clock
            rec.open(100.0)
            name = radio_feed.recording_now["name"]
            rec.close()
        head = json.loads((self.d / name).read_text().splitlines()[0])
        self.assertEqual(head["start"], 4970.0)          # the start by the computer's clock now


class SavedChecksAndDataTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        box = (19.995, 9.995, 20.015, 10.015)
        x, y, dx, dy, w, h = areas.ob_grid(box)
        gx, gy, ds, gw, gh = areas.g_grid(box)
        self.grid = (box, (x, y, dx, dy), (gx, gy, ds), (h, w))
        for p in (patch.object(areas, "DIR", self.d / "areas"), patch.object(areas, "_metas", None),
                  patch.dict(areas._cache, clear=True), patch.object(analysis, "CITY", None),
                  patch.object(los_settings, "get", lambda: los_settings.parse("")),
                  patch.object(analysis, "TIMING", self.d / "timing.json"),
                  patch.object(app, "CACHE", self.d / "missions"), patch.object(app, "DRAFTS", self.d / "missions" / "drafts"),
                  patch.object(app, "args", Namespace(fake_obstacles=False, preset="AUTO", project=None))):
            p.start()
            self.addCleanup(p.stop)
        self.ground = np.full((gh, gw), 20, np.float32)

    def save(self, heights):
        box, ob_grid, g_grid, shape = self.grid
        return areas.save(box, "a", np.full(shape, heights, np.int32), self.ground, ob_grid, g_grid, analysis.GROUND)

    def test_areas_take_two_bytes_per_pixel_unless_the_heights_need_four(self):
        low, high = areas.load(self.save(32766)), areas.load(self.save(32767))
        self.assertEqual((low.ob.dtype, high.ob.dtype), (np.int16, np.int32))
        at = np.array([20.0]), np.array([10.0])
        self.assertEqual((low.ob_at(*at)[0], high.ob_at(*at)[0]), (3276.6, 3276.7))
        # one saved by 0.578 (always four bytes) is loaded in two
        self.assertEqual(areas.compact(np.full((2, 2), areas.NODATA, np.int32)).dtype, np.int16)

    def test_a_saved_mission_keeps_its_last_line_of_sight_and_heights(self):
        self.save(300)
        self.addCleanup(lambda: app.SAVER.submit(int).result())   # the last file is written before the folder goes
        text = mission(wp(1, 10, 20), wp(2, 10.005, 20.004, flag=165))

        def ask(path, home_alt, mode="auto"):
            return app.compute(path, dict(mission=text, preset="AUTO", home=None, page="p", home_alt=home_alt, alt_mode=mode))
        with contextlib.redirect_stdout(io.StringIO()):
            ask("/api/analyze", None)
            ask("/api/los", None)
            (saved,) = app.saved_missions()
            ask("/api/los", 45.0)                        # a height typed later, then Calculate now
            los = los_profiles.unpack(app.linked_los(saved["id"]).data())
            self.assertEqual(los["info"]["alt"]["home_alt"], 45.0)
            # checked again with other heights: still one saved mission, with the last ones
            self.assertEqual(ask("/api/analyze", 45.0, "rel")["home_alt"], 45.0)
        self.assertEqual(len(app.saved_missions()), 1)
        on_disk = app.read_check(app.saved_file(saved["id"]))
        self.assertEqual((on_disk["home_alt"], on_disk["alt_mode"]), (45.0, "rel"))

    def test_a_building_job_always_ends(self):
        q = types.SimpleNamespace(get=lambda timeout: ("done", {}))
        proc = types.SimpleNamespace(start=lambda: None, join=lambda t: None, is_alive=lambda: False)
        ctx = types.SimpleNamespace(Queue=lambda: q, Process=lambda **k: proc)
        out = self.d / "city.sqlite"
        out.write_bytes(b"x")
        full = OSError("No space left on device")
        with patch("multiprocessing.get_context", lambda kind: ctx), patch.object(app, "swap_city", side_effect=full), \
                patch.object(build_city, "OUT", out), patch.object(build_city, "list_from_data", side_effect=full), \
                patch.dict(app.JOB, state="running", lines=[]), contextlib.redirect_stderr(io.StringIO()):
            app._run_job("order", {})
            self.assertEqual((app.JOB["state"], app.JOB["error"]), ("error", "No space left on device"))


if __name__ == "__main__":
    unittest.main()
