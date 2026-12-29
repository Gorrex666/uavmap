"""The computer's clock is corrected while the app runs (a laptop gets internet, in flight too): telemetry
goes on, an old position still shows as old, live aircraft stay, and Earth Engine is asked again."""
import libpath  # noqa: F401  (lib/ on the path)
import json
import sys
import time
import unittest
from email.utils import formatdate
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import adsb_feed  # noqa: E402
import adsb_live  # noqa: E402
import feed  # noqa: E402


class Clock:
    """time.time() that can be set; everything else of the module as it is."""
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


class ClockTest(unittest.TestCase):
    def setUp(self):
        self.wall = Clock()
        p = patch.object(time, "time", self.wall)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: feed.reset("usb"))
        feed.reset("udp")

    def next_update(self, seen, flight, sent):
        with feed.lock:
            return feed.stream_wait(seen, flight, sent)

    def test_updates_go_on_after_the_clock_is_set_back(self):
        feed.position(-34.6, -58.4, 50)
        changed, seen, flight = self.next_update(-1, -1, float("-inf"))
        self.assertTrue(changed)
        sent = time.monotonic()
        for step in (-3600, +7200, -60):
            self.wall.now += step
            feed.position(-34.6, -58.4, 51)
            t0 = time.monotonic()
            changed, seen, flight = self.next_update(seen, flight, sent)
            self.assertTrue(changed, step)
            self.assertLess(time.monotonic() - t0, 1)
            sent = time.monotonic()

    def test_the_age_of_a_position_does_not_depend_on_the_clock(self):
        with patch.object(feed.time, "monotonic", return_value=100.0) as mono:
            with feed.lock:
                self.assertIsNone(json.loads(feed.snapshot())["pos_age"])
            feed.position(-34.6, -58.4, 50, link_time=self.wall.now)
            mono.return_value = 112.5
            self.wall.now -= 3600
            feed.publish(volt_v=22.0)   # something else goes on coming in
            with feed.lock:
                got = json.loads(feed.snapshot(stream_hz=5))
            self.assertEqual((got["pos_age"], got["link_age"], got["stream_hz"]), (12.5, 12.5, 5))
            feed.reset("usb")
            with feed.lock:
                self.assertIsNone(json.loads(feed.snapshot())["pos_age"])

    # ------------------------------------------------------------ live aircraft
    def aircraft(self, fast_s, age_s=0.4, date=True, cached_s=0):
        """What is shown of one aircraft when this computer's clock is fast_s seconds fast."""
        real = self.wall.now
        self.wall.now = real + fast_s
        body = json.dumps({"now": real * 1000, "ac": [{"hex": "e49f01", "lat": -34.56, "lon": -58.41, "seen_pos": age_s,
                                                       "alt_baro": 2000, "gs": 150, "track": 90}]}).encode()
        headers = {"Date": formatdate(real - cached_s, usegmt=True)} if date else {}
        if cached_s:
            headers["Age"] = str(cached_s)
        link = adsb_live._links["adsb.fi"]
        with patch.object(link, "get", return_value=body), patch.object(link, "headers", headers), \
             patch.object(adsb_live, "_clock", adsb_live.Clock()):
            payload, received = adsb_live.fetch_raw((-34.5592, -58.4156), dict(adsb_feed.DEFAULTS))
        merged = adsb_live.merge([(payload, received)], self.wall.now)
        shown = adsb_live.normalize(merged, (-34.5592, -58.4156), dict(adsb_feed.DEFAULTS), self.wall.now)
        self.wall.now = real
        return [a["initial_age_ms"] for a in shown]

    def test_aircraft_stay_when_the_clock_is_wrong(self):
        for fast in (0, 1, 30, 4000, -30, -4000):
            with self.subTest(fast=fast):
                ages = self.aircraft(fast)
                self.assertEqual(len(ages), 1)
                self.assertLess(abs(ages[0] - 400), 1500)   # the Date header has whole seconds
        self.assertEqual(len(self.aircraft(30, cached_s=8)), 1)
        self.assertEqual(self.aircraft(30, age_s=60), [])   # a really old position is still left out
        self.assertEqual(self.aircraft(30, date=False), [])   # without a Date there is nothing to compare with
        for odd in (None, {}, {"Date": "yesterday"}, {"Date": ""}):
            self.assertIsNone(adsb_live.clock_bounds(odd, self.wall.now, self.wall.now))
            self.assertEqual(adsb_live.Clock().ahead("adsb.fi", odd, self.wall.now, self.wall.now), 0)

    def flight(self, fast_s, every_s, seconds=60):
        """How far (m) each new report of an aircraft at 100 m/s lands from where the one before had it by then:
        the jump at each update. The network as adsb.fi: new positions every 2 s, "now" = when they are from."""
        real, link, jumps, last = self.wall.now, adsb_live._links["adsb.fi"], [], None
        mono, start = [1000.0], real
        with patch.object(adsb_live, "_clock", adsb_live.Clock()), patch.object(time, "monotonic", lambda: mono[0]):
            while real < start + seconds:
                snap = real // 2 * 2

                def get(url, timeout, extra=None):
                    self.wall.now += 0.2   # the way there and back
                    return json.dumps({"now": snap * 1000, "ac": [{
                        "hex": "e49f01", "lat": -34.56 + 100 * (snap - start) / 111195, "lon": -58.41, "seen_pos": 0,
                        "alt_baro": 2000, "gs": 194.4, "track": 0}]}).encode()
                self.wall.now = real + fast_s
                with patch.object(link, "get", get), patch.object(link, "headers", {"Date": formatdate(real + 0.1, usegmt=True)}):
                    payload, received = adsb_live.fetch_raw((-34.5592, -58.4156), dict(adsb_feed.DEFAULTS))
                (row,) = adsb_live.merge([(payload, received)], received)["ac"]
                at, metres = received - row["seen_pos"], (row["lat"] + 34.56) * 111195
                if last and metres != last[1]:
                    jumps.append((real - start, abs(metres - last[1] - 100 * (at - last[0]))))
                last = at, metres
                real += every_s
                mono[0] += every_s
        self.wall.now = start
        return [j for when, j in jumps if when > 15]   # the first answers teach it the clock

    def test_aircraft_do_not_jump_at_each_update_when_the_clock_is_a_little_wrong(self):
        # 0.606 to 0.610: a clock 2 s behind, asked every 1.3 s: 65 m at every update
        for fast in (0, -0.6, -2, -2.9, 1.5, 2.9, -40):
            for every in (1.0, 1.3, 1.55, 2.0, 2.7):
                with self.subTest(fast=fast, every=every):
                    jumps = self.flight(fast, every)
                    self.assertGreater(len(jumps), 10)
                    self.assertLess(max(jumps), 12)

    def test_the_clock_is_learned_again_after_it_was_set(self):
        clock, mono = adsb_live.Clock(), [0.0]

        def ask(real, fast, name="adsb.fi"):
            mono[0] += 1.3
            return clock.ahead(name, {"Date": formatdate(real + 0.1, usegmt=True)}, real + fast, real + fast + 0.2)
        with patch.object(time, "monotonic", lambda: mono[0]):
            for i in range(30):
                found = ask(1000 + 1.3 * i, -2)
            self.assertAlmostEqual(found, -2, delta=0.25)
            self.assertAlmostEqual(ask(1040.5, -2, "opensky"), -2, delta=0.25)   # its first answer: what adsb.fi's tell
            for i in range(30):
                found = ask(1050 + 1.3 * i, 0)
            self.assertAlmostEqual(found, 0, delta=0.05)

    def test_a_network_with_a_wrong_clock_does_not_move_the_others(self):
        clock = adsb_live.Clock()
        for i in range(20):
            real = 1000 + 1.3 * i
            good = clock.ahead("adsb.fi", {"Date": formatdate(real + 0.1, usegmt=True)}, real, real + 0.2)
            bad = clock.ahead("opensky", {"Date": formatdate(real + 60, usegmt=True)}, real, real + 0.2)
        self.assertEqual(good, 0)
        self.assertAlmostEqual(bad, -60, delta=0.5)


if __name__ == "__main__":
    unittest.main()
