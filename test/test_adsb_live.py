import io
import json
import unittest
from http.client import IncompleteRead
from urllib.error import HTTPError
from unittest.mock import Mock, patch

import adsb_feed
import adsb_live


class AdsbLiveTest(unittest.TestCase):
    def setUp(self):
        self.settings = adsb_feed.DEFAULTS.copy()
        self.center = (0, 0)
        self.now = 1_800_000_000
        self.row = dict(hex="abc012", lat=0, lon=0.01, seen_pos=1,
                        alt_baro=1000, track=90, t="C172")

    def test_normalize_selects_newest_valid_in_range(self):
        rows = [
            dict(self.row, seen_pos=2, alt_baro=2000),
            dict(self.row, hex="ABC012"),
            dict(self.row, hex="000001", lat=1),
            dict(self.row, hex="000002", alt_baro=10000),
            dict(self.row, hex="000003", alt_baro="ground"),
            dict(self.row, hex="000004", seen_pos=20),
            dict(self.row, hex="000005", seen_pos=None),
            dict(self.row, hex="000006", lat=True),
        ]
        aircraft, = adsb_live.normalize(dict(now=self.now * 1000, ac=rows),
                                       self.center, self.settings, self.now + 1)
        self.assertEqual(aircraft["id"], "abc012")
        self.assertAlmostEqual(aircraft["altitude_m"], 304.8)
        self.assertEqual(aircraft["initial_age_ms"], 2000)
        self.assertEqual(aircraft["icon_type"], "light")
        self.assertAlmostEqual(aircraft["bearing"], 90)
        self.assertIsNone(aircraft["speed_mps"])
        fast, = adsb_live.normalize(dict(now=self.now, ac=[dict(self.row, gs=100)]),
                                    self.center, self.settings, self.now)
        self.assertAlmostEqual(fast["speed_mps"], 51.4444)
        for bad in (-5, "fast", True, 5000):
            slow, = adsb_live.normalize(dict(now=self.now, ac=[dict(self.row, gs=bad)]),
                                        self.center, self.settings, self.now)
            self.assertIsNone(slow["speed_mps"])

    def test_newest_report_outside_display_filters_suppresses_older_report(self):
        older = dict(self.row, seen_pos=4)
        for changes in ({"alt_baro": "ground"}, {"alt_baro": 10000}, {"lat": 1}):
            newest = dict(self.row, hex=self.row["hex"].upper(), seen_pos=0, **changes)
            for rows in ([older, newest], [newest, older]):
                with self.subTest(rows=rows):
                    self.assertEqual(adsb_live.normalize(
                        dict(now=self.now, ac=rows), self.center, self.settings, self.now), [])

    def test_fetch_uses_fixed_https_endpoint_and_nautical_miles(self):
        body = io.BytesIO(json.dumps(dict(now=self.now, ac=[self.row])).encode())
        with patch.object(adsb_live, "urlopen", return_value=body) as urlopen, \
             patch.object(adsb_live.time, "time", return_value=self.now):
            aircraft, _ = adsb_live.fetch(self.center, self.settings)
        self.assertEqual(len(aircraft), 1)
        request, = urlopen.call_args.args
        self.assertEqual(request.full_url,
                         "https://opendata.adsb.fi/api/v3/lat/0.000000/lon/0.000000/dist/6")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 3)

    def test_rate_limit_preserves_cache_until_position_expires(self):
        error = HTTPError(adsb_live.API, 429, "rate limit", {"Retry-After": "120"}, None)
        feed = adsb_live.LiveFeed(self.center)
        feed.aircraft = adsb_live.normalize(dict(now=self.now, ac=[self.row]),
                                          self.center, self.settings, self.now)
        feed.received, feed.fetched_center = 10, self.center
        stop = Mock()
        stop.is_set.side_effect = [False, True]
        with patch.object(adsb_feed, "config", return_value=self.settings), \
             patch.object(adsb_live, "fetch", side_effect=error), \
             patch.object(adsb_live.time, "monotonic", return_value=15) as clock:
            feed.run(stop)
            stop.wait.assert_called_once_with(120)
            snapshot = feed.snapshot()
            self.assertEqual(snapshot["status"], "rate_limited")
            self.assertEqual(snapshot["aircraft"][0]["quality"], "stale")
            self.assertEqual(snapshot["aircraft"][0]["stale_in_ms"], 0)
            self.assertEqual(snapshot["aircraft"][0]["expire_in_ms"], 9000)
            self.assertEqual(snapshot["aircraft"][0]["age_ms"], 6000)
            clock.return_value = 24
            self.assertEqual(feed.snapshot()["aircraft"], [])

    def test_truncated_response_recovers_on_next_poll(self):
        feed = adsb_live.LiveFeed(self.center)
        stop = Mock()
        stop.is_set.side_effect = [False, False, True]
        states = []
        stop.wait.side_effect = lambda delay: states.append(feed.snapshot()["status"])
        with patch.object(adsb_feed, "config", return_value=self.settings), \
             patch.object(adsb_live, "fetch", side_effect=[IncompleteRead(b""), ([], 1)]):
            feed.run(stop)
            self.assertEqual(states, ["unavailable", "connected"])
            self.assertEqual(feed.snapshot()["center"], self.center)

    def test_disabled_live_feed_sends_no_requests(self):
        self.settings["enabled"] = "off"
        feed = adsb_live.LiveFeed(self.center)
        stop = Mock()
        stop.is_set.side_effect = [False, True]
        with patch.object(adsb_feed, "config", return_value=self.settings), \
             patch.object(adsb_live, "fetch") as fetch:
            feed.run(stop)
            fetch.assert_not_called()
            self.assertFalse(feed.snapshot()["active"])


class AirportModeTest(unittest.TestCase):
    def setUp(self):
        self.settings = adsb_feed.DEFAULTS.copy()
        self.now = 1_800_000_000

    def run_once(self, feed, **fetch):
        stop = Mock()
        stop.is_set.side_effect = [False, True]
        with patch.object(adsb_feed, "config", return_value=self.settings), \
             patch.object(adsb_live, "fetch", **fetch) as mock:
            feed.run(stop)
            return mock, feed.snapshot()

    def test_airport_lookup(self):
        self.assertEqual(adsb_feed.airport("SABE"), adsb_feed.airport("AEP"))
        self.assertEqual(adsb_feed.airport("saez"), adsb_feed.airport("EZE"))
        lat, lon, name = adsb_feed.airport(" aep ")
        self.assertAlmostEqual(lat, -34.559, places=2)
        self.assertAlmostEqual(lon, -58.416, places=2)
        self.assertIn("Aeroparque", name)
        self.assertIsNotNone(adsb_feed.airport("EZE"))
        for code in ("ZZZ", "AE", "ZZZZ", "SABEX", "", None, "A1P", "SA-E"):
            self.assertIsNone(adsb_feed.airport(code))

    def test_default_mode_queries_around_the_configured_airport(self):
        fetch, snapshot = self.run_once(adsb_live.LiveFeed(), return_value=([], 1))
        center = fetch.call_args.args[0]
        self.assertEqual(center, adsb_feed.airport("AEP")[:2])
        self.assertEqual(snapshot["status"], "connected")
        self.assertEqual(snapshot["airport"]["code"], "SABE")
        self.assertEqual(tuple(snapshot["center"]), center)

    def test_unknown_airport_sends_no_requests(self):
        self.settings["airport"] = "ZZZ"
        fetch, snapshot = self.run_once(adsb_live.LiveFeed())
        fetch.assert_not_called()
        self.assertEqual(snapshot["status"], "unknown_airport")
        self.assertEqual(snapshot["aircraft"], [])
        self.assertIsNone(snapshot["center"])

    def test_changing_the_airport_drops_positions_from_the_old_one(self):
        row = dict(hex="abc012", lat=-34.56, lon=-58.41, seen_pos=0, alt_baro=1000, t="C172")
        feed = adsb_live.LiveFeed()
        with patch.object(adsb_live.time, "time", return_value=self.now):
            aircraft = adsb_live.normalize(dict(now=self.now, ac=[row]),
                                           adsb_feed.airport("AEP")[:2], self.settings, self.now)
        self.assertEqual(len(aircraft), 1)
        _, snapshot = self.run_once(feed, return_value=(aircraft, adsb_live.time.monotonic()))
        self.assertEqual(len(snapshot["aircraft"]), 1)
        self.settings["airport"] = "SAEZ"
        with patch.object(adsb_feed, "config", return_value=self.settings):
            self.assertEqual(feed.snapshot()["aircraft"], [])
