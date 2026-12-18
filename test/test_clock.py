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
        with patch.object(link, "get", return_value=body), patch.object(link, "headers", headers):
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
            self.assertEqual(adsb_live.clock_ahead(odd, self.wall.now), 0)


if __name__ == "__main__":
    unittest.main()
