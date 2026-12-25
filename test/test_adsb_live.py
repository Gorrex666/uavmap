import libpath  # noqa: F401  (lib/ on the path)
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

    def test_expired_reference_cannot_hide_current_aircraft(self):
        self.settings["max_altitude_m"] = "1000"
        fresh = dict(self.row, alt_baro=3200)
        old = dict(self.row, hex="000002", seen_pos=50, alt_geom=1200)
        with patch.object(adsb_feed, "geoid_near", return_value=0):
            results = [adsb_live.normalize(dict(now=self.now, ac=rows), self.center, self.settings, self.now)
                       for rows in ([fresh], [fresh, old])]
        self.assertEqual(len(results[0]), 1)
        self.assertEqual(*results)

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
        # through a proxy: urlopen, as before
        body = json.dumps(dict(now=self.now, ac=[self.row])).encode()
        response = Mock(headers={}, read=Mock(return_value=body))
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with patch.object(adsb_live, "getproxies", return_value={"https": "http://proxy:3128"}), \
             patch.object(adsb_live, "proxy_bypass", return_value=False), \
             patch.object(adsb_live, "urlopen", return_value=response) as urlopen, \
             patch.object(adsb_live.time, "time", return_value=self.now):
            aircraft, _ = adsb_live.fetch(self.center, self.settings)
        self.assertEqual(len(aircraft), 1)
        request, = urlopen.call_args.args
        self.assertEqual(request.full_url,
                         "https://opendata.adsb.fi/api/v3/lat/0.000000/lon/0.000000/dist/6")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 3)

    def test_direct_fetch_keeps_one_https_connection_open(self):
        body = json.dumps(dict(now=self.now, ac=[self.row])).encode()
        made = []

        class Conn:
            def __init__(self, host, timeout):
                made.append((host, timeout))
                self.sock, self.asked = None, []

            def request(self, method, path, headers):
                self.asked.append(path)
                self.headers = headers

            def getresponse(self):
                return Mock(status=200, will_close=False, headers={}, read=Mock(return_value=body))

            def close(self):
                pass
        link = adsb_live.Link()
        with patch.object(adsb_live, "getproxies", return_value={}), \
             patch.object(adsb_live, "HTTPSConnection", Conn), \
             patch.dict(adsb_live._links, {"adsb.fi": link}):
            for _ in range(3):
                adsb_live.fetch_raw(self.center, self.settings, "adsb.fi")
        self.assertEqual(made, [("opendata.adsb.fi", 3)])            # one connection for three requests
        self.assertEqual(link.conn.asked, ["/api/v3/lat/0.000000/lon/0.000000/dist/6"] * 3)
        self.assertEqual(link.conn.headers["Accept-Encoding"], "gzip")

    def test_a_closed_idle_connection_is_opened_again_once(self):
        from http.client import RemoteDisconnected
        body = json.dumps(dict(now=self.now, ac=[])).encode()
        answers = [body, RemoteDisconnected("closed"), body]
        made = []

        class Conn:
            def __init__(self, host, timeout):
                made.append(host)
                self.sock = None

            def request(self, *a, **k):
                pass

            def getresponse(self):
                got = answers.pop(0)
                if isinstance(got, Exception):
                    raise got
                return Mock(status=200, will_close=False, headers={}, read=Mock(return_value=got))

            def close(self):
                pass
        link = adsb_live.Link()
        with patch.object(adsb_live, "getproxies", return_value={}), \
             patch.object(adsb_live, "HTTPSConnection", Conn):
            link.get("https://example.org/x", 3)
            link.get("https://example.org/x", 3)    # the idle connection was closed: a new one
        self.assertEqual(len(made), 2)
        self.assertEqual(answers, [])

    def test_http_errors_keep_their_retry_after(self):
        class Conn:
            def __init__(self, host, timeout):
                self.sock = None

            def request(self, *a, **k):
                pass

            def getresponse(self):
                return Mock(status=429, reason="Too Many", will_close=True, headers={"Retry-After": "60"},
                            read=Mock(return_value=b""))

            def close(self):
                pass
        with patch.object(adsb_live, "getproxies", return_value={}), \
             patch.object(adsb_live, "HTTPSConnection", Conn):
            with self.assertRaises(HTTPError) as caught:
                adsb_live.Link().get("https://example.org/x", 3)
        self.addCleanup(caught.exception.close)
        self.assertEqual(caught.exception.code, 429)
        self.assertEqual(caught.exception.headers.get("Retry-After"), "60")

    def test_gzip_answers_are_unpacked_and_size_limited(self):
        import gzip
        data = json.dumps(dict(now=self.now, ac=[])).encode()
        self.assertEqual(adsb_live.unpack(gzip.compress(data), "gzip"), data)
        self.assertEqual(adsb_live.unpack(data, None), data)
        with self.assertRaises(ValueError):   # a small gzip that unpacks to more than the limit
            adsb_live.unpack(gzip.compress(b" " * (adsb_live.MAX_BYTES + 10)), "gzip")
        with self.assertRaises(ValueError):
            adsb_live.unpack(b"not gzip", "gzip")

    def test_rate_limit_preserves_cache_until_position_expires(self):
        error = HTTPError(adsb_live.API, 429, "rate limit", {"Retry-After": "120"}, None)
        self.settings["live_refresh_ms"] = "5000"   # a 5 s setup: dims past 8 s
        feed = adsb_live.LiveFeed(self.center)
        feed.aircraft = adsb_live.normalize(dict(now=self.now, ac=[self.row]),
                                          self.center, self.settings, self.now)
        feed.received, feed.fetched_center = 10, self.center
        stop = Mock()
        stop.is_set.side_effect = [False, True]
        with patch.object(adsb_feed, "config", return_value=self.settings), \
             patch.object(adsb_live, "fetch_raw", side_effect=error), \
             patch.object(adsb_live.time, "monotonic", return_value=15) as clock:
            feed.poll("adsb.fi", stop)
            stop.wait.assert_called_once_with(120)
            snapshot = feed.snapshot()
            self.assertEqual(snapshot["status"], "rate_limited")
            # 6 s old: still normal (the next answer is due every 5 s, plus 3 s margin)
            self.assertEqual(snapshot["aircraft"][0]["quality"], "fresh")
            self.assertEqual(snapshot["aircraft"][0]["stale_in_ms"], 2000)
            self.assertEqual(snapshot["aircraft"][0]["age_ms"], 6000)
            clock.return_value = 18   # 9 s old: an answer was missed, dim it
            snapshot = feed.snapshot()
            self.assertEqual(snapshot["aircraft"][0]["quality"], "stale")
            self.assertEqual(snapshot["aircraft"][0]["stale_in_ms"], 0)
            self.assertEqual(snapshot["aircraft"][0]["expire_in_ms"], 6000)
            clock.return_value = 24
            self.assertEqual(feed.snapshot()["aircraft"], [])

    def test_truncated_response_recovers_on_next_poll(self):
        feed = adsb_live.LiveFeed(self.center)
        stop = Mock()
        stop.is_set.side_effect = [False, False, True]
        states = []
        stop.wait.side_effect = lambda delay: states.append(feed.snapshot()["status"])
        with patch.object(adsb_feed, "config", return_value=self.settings), \
             patch.object(adsb_live, "fetch_raw",
                          side_effect=[IncompleteRead(b""), (dict(now=self.now, ac=[]), self.now)]):
            feed.poll("adsb.fi", stop)
            self.assertEqual(states, ["unavailable", "connected"])
            self.assertEqual(feed.snapshot()["center"], self.center)

    def test_disabled_live_feed_sends_no_requests(self):
        self.settings["enabled"] = "off"
        feed = adsb_live.LiveFeed(self.center)
        stop = Mock()
        stop.is_set.side_effect = [False, True]
        with patch.object(adsb_feed, "config", return_value=self.settings), \
             patch.object(adsb_live, "fetch_raw") as fetch:
            feed.poll("adsb.fi", stop)
            feed.poll("airplanes.live", Mock(is_set=Mock(side_effect=[False, True])))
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
             patch.object(adsb_live, "fetch_raw", **fetch) as mock:
            feed.poll("adsb.fi", stop)
            return mock, feed.snapshot()

    def test_airport_lookup(self):
        self.assertEqual(adsb_feed.airport("SABE"), adsb_feed.airport("AEP"))
        self.assertEqual(adsb_feed.airport("saez"), adsb_feed.airport("EZE"))
        lat, lon, name, geoid = adsb_feed.airport(" aep ")
        self.assertAlmostEqual(geoid, 16.2, places=1)   # EGM96 at Aeroparque
        self.assertAlmostEqual(lat, -34.559, places=2)
        self.assertAlmostEqual(lon, -58.416, places=2)
        self.assertIn("Aeroparque", name)
        self.assertIsNotNone(adsb_feed.airport("EZE"))
        for code in ("ZZZ", "AE", "ZZZZ", "SABEX", "", None, "A1P", "SA-E"):
            self.assertIsNone(adsb_feed.airport(code))

    def test_default_mode_queries_around_the_configured_airport(self):
        now = adsb_live.time.time()
        fetch, snapshot = self.run_once(adsb_live.LiveFeed(), return_value=(dict(now=now, ac=[]), now))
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
        now = adsb_live.time.time()
        _, snapshot = self.run_once(feed, return_value=(dict(now=now, ac=[row]), now))
        self.assertEqual(len(snapshot["aircraft"]), 1)
        self.settings["airport"] = "SAEZ"
        with patch.object(adsb_feed, "config", return_value=self.settings):
            self.assertEqual(feed.snapshot()["aircraft"], [])


class HiddenCountTest(unittest.TestCase):
    def test_counts_why_aircraft_were_left_out(self):
        # shaped like a real adsb.fi answer around SABE (2 Dec 2026)
        now = 1_796_213_060
        rows = [
            dict(hex="e80337", alt_baro="ground", gs=15.5, lat=-34.556488, lon=-58.419071, seen_pos=1.8),
            dict(hex="e80415", alt_baro="ground", gs=0.0, lat=-34.556506, lon=-58.415308, seen_pos=0.1),
            dict(hex="e0664b", alt_baro=13125, gs=365.6, track=314.89, lat=-34.48, lon=-58.42, seen_pos=0.4),
            dict(hex="e49524", alt_baro=2400, gs=155.9, track=124.81, lat=-34.479567, lon=-58.558159, seen_pos=0.3),
            dict(hex="e0240a", alt_baro=1000, lat=-34.56, lon=-58.42, seen_pos=47.3),
            dict(hex="abc012", alt_baro=1500, gs=120, track=90, lat=-34.55, lon=-58.40, seen_pos=0.2),
        ]
        hidden = {}
        shown = adsb_live.normalize(dict(now=now, ac=rows), adsb_feed.airport("SABE")[:2],
                                    adsb_feed.DEFAULTS.copy(), now, hidden)
        self.assertEqual([a["id"] for a in shown], ["abc012"])
        self.assertEqual(hidden, {"ground": 2, "altitude": 1, "distance": 1, "old": 1})

    def test_snapshot_reports_hidden_counts(self):
        feed = adsb_live.LiveFeed((0, 0))
        stop = Mock()
        stop.is_set.side_effect = [False, True]
        now = adsb_live.time.time()
        ground = [dict(hex=f"abc01{i}", alt_baro="ground", lat=0, lon=0.001, seen_pos=0.5) for i in range(3)]
        with patch.object(adsb_feed, "config", return_value=adsb_feed.DEFAULTS.copy()), \
             patch.object(adsb_live, "fetch_raw", return_value=(dict(now=now, ac=ground), now)):
            feed.poll("adsb.fi", stop)
            self.assertEqual(feed.snapshot()["hidden"], {"ground": 3})


class AltitudeTest(unittest.TestCase):
    """Labels are metres above sea level, like the rest of the map."""
    now = 1_796_213_060
    center = (-34.559419, -58.415536)   # SABE, geoid 16.2 m above the ellipsoid

    def run_rows(self, rows):
        settings = dict(adsb_feed.DEFAULTS, display_radius_km="100", max_altitude_m="10000",
                        hide_ground_aircraft="no")
        base = dict(lat=-34.55, lon=-58.40, seen_pos=0.2, gs=150, track=120)
        shown = adsb_live.normalize(dict(now=self.now, ac=[dict(base, **r) for r in rows]),
                                    self.center, settings, self.now)
        return {a["id"]: a for a in shown}

    def test_gnss_altitude_minus_geoid_is_asl(self):
        # real SABE answer: B38M e0b2c5 alt_baro 3800 ft, alt_geom 3975 ft
        a = self.run_rows([dict(hex="e0b2c5", alt_baro=3800, alt_geom=3975)])["e0b2c5"]
        self.assertEqual(a["altitude_source"], "gnss")
        self.assertAlmostEqual(a["altitude_m"], 3975 * 0.3048 - 16.2, places=1)

    def test_low_pressure_altitude_near_the_runway_is_not_negative(self):
        # high pressure day: pressure altitude -150 ft while really ~15 m above the river
        a = self.run_rows([dict(hex="e00001", alt_baro=-150, alt_geom=100)])["e00001"]
        self.assertGreater(a["altitude_m"], 0)

    def test_baro_only_aircraft_get_the_offset_seen_on_others(self):
        shown = self.run_rows([dict(hex="e00001", alt_baro=2400, alt_geom=2550),
                               dict(hex="e00002", alt_baro=3800, alt_geom=3975),
                               dict(hex="e00003", alt_baro=1000)])
        offsets = sorted([2550 * 0.3048 - 16.2 - 2400 * 0.3048, 3975 * 0.3048 - 16.2 - 3800 * 0.3048])
        self.assertEqual(shown["e00003"]["altitude_source"], "baro_corrected")
        self.assertAlmostEqual(shown["e00003"]["altitude_m"], 1000 * 0.3048 + offsets[1], places=1)
        alone = self.run_rows([dict(hex="e00003", alt_baro=1000)])["e00003"]
        self.assertEqual(alone["altitude_source"], "baro")
        self.assertAlmostEqual(alone["altitude_m"], 304.8)

    def test_ground_and_missing_altitudes(self):
        shown = self.run_rows([dict(hex="e80337", alt_baro="ground", alt_geom=None),
                               dict(hex="e00009"),
                               dict(hex="e0000a", alt_geom=500)])
        self.assertTrue(shown["e80337"]["on_ground"])
        self.assertIsNone(shown["e80337"]["altitude_m"])
        self.assertNotIn("e00009", shown)
        self.assertAlmostEqual(shown["e0000a"]["altitude_m"], 500 * 0.3048 - 16.2, places=1)

    def test_geoid_near_a_fixed_point_uses_the_closest_airport(self):
        self.assertAlmostEqual(adsb_feed.geoid_near(-34.6, -58.4), 16.2, places=1)
        self.assertAlmostEqual(adsb_feed.geoid_near(60.3, 24.9), 17.9, places=1)


class ThresholdTest(unittest.TestCase):
    def test_live_positions_dim_only_when_an_answer_is_late(self):
        settings = adsb_feed.DEFAULTS.copy()
        self.assertEqual(adsb_live.thresholds(settings), (5000, 15000))   # asked every 1.3 s
        settings["live_refresh_ms"] = "5000"
        self.assertEqual(adsb_live.thresholds(settings), (8000, 15000))
        settings["live_refresh_ms"] = "15000"
        self.assertEqual(adsb_live.thresholds(settings), (18000, 18000))
        settings.update(live_refresh_ms="500", stale_after_ms="9000", expire_after_ms="30000")   # 500: raised to 1000
        self.assertEqual(adsb_live.thresholds(settings), (9000, 30000))


class RequestRateTest(unittest.TestCase):
    def poll_once(self, configured, answer_s):
        """The wait after one request that took answer_s seconds."""
        settings = dict(adsb_feed.DEFAULTS, live_refresh_ms=configured, sources="adsb.fi, airplanes.live")
        feed = adsb_live.LiveFeed((0, 0))
        stop = Mock()
        stop.is_set.side_effect = [False, True]
        clock = [100.0]

        def answer(*_):
            clock[0] += answer_s
            return dict(now=1, ac=[]), 1
        with patch.object(adsb_feed, "config", return_value=settings), \
             patch.object(adsb_live.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(adsb_live, "fetch_raw", side_effect=answer):
            feed.poll("airplanes.live", stop)
        return stop.wait.call_args.args[0], feed

    def test_never_more_than_one_request_a_second(self):
        # adsb.fi and airplanes.live: 1 request per second each, one at a time
        self.assertAlmostEqual(self.poll_once(adsb_feed.DEFAULTS["live_refresh_ms"], 0.3)[0], 1.0)   # 1.3 s apart
        for configured, expected in (("1000", 1.0), ("200", 1.0), ("0", 1.0), ("2500", 2.5)):
            self.assertAlmostEqual(self.poll_once(configured, 0)[0], expected, msg=configured)

    def test_the_interval_counts_from_the_start_of_each_request(self):
        # a 0.6 s answer: the next request 0.4 s later, so still one a second (was 1.6 s)
        self.assertAlmostEqual(self.poll_once("1000", 0.6)[0], 0.4)
        # an answer slower than the interval: the next request at once (still one at a time)
        self.assertEqual(self.poll_once("1000", 1.7)[0], 0)
        wait, feed = self.poll_once("2500", 0.6)
        self.assertAlmostEqual(wait, 1.9)
        self.assertEqual(feed.answer_ms["airplanes.live"], 600)

    def test_the_second_network_starts_half_an_interval_later(self):
        stop = Mock()
        stop.is_set.return_value = True
        with patch.object(adsb_feed, "config", return_value=dict(adsb_feed.DEFAULTS)):
            adsb_live.LiveFeed((0, 0)).poll("airplanes.live", stop, 0.5)
        stop.wait.assert_called_once_with(0.65)


class TwoSourcesTest(unittest.TestCase):
    def test_both_networks_are_polled_and_merged(self):
        now = adsb_live.time.time()
        row = dict(hex="abc012", lat=0, lon=0.01, alt_baro=1000, track=90)
        answers = {"adsb.fi": [dict(row, seen_pos=3), dict(row, hex="abc013", seen_pos=1)],
                   "airplanes.live": [dict(row, seen_pos=0.5, lon=0.02)]}
        feed = adsb_live.LiveFeed((0, 0))
        asked = []
        def fake(center, settings, provider):
            asked.append(provider)
            return dict(now=now, ac=answers[provider]), now
        with patch.object(adsb_feed, "config", return_value=dict(adsb_feed.DEFAULTS, sources="adsb.fi, airplanes.live")), \
             patch.object(adsb_live, "fetch_raw", side_effect=fake):
            for name in ("adsb.fi", "airplanes.live"):
                feed.poll(name, Mock(is_set=Mock(side_effect=[False, True])))
            snap = feed.snapshot()
        self.assertEqual(asked, ["adsb.fi", "airplanes.live"])
        by_id = {a["id"]: a for a in snap["aircraft"]}
        self.assertEqual(sorted(by_id), ["abc012", "abc013"])   # abc012 once
        self.assertEqual(by_id["abc012"]["lon"], 0.02)           # the newer report
        self.assertEqual(snap["sources"], {"adsb.fi": "connected", "airplanes.live": "connected"})
        self.assertEqual(snap["status"], "connected")
        self.assertTrue(snap["live"])

    def test_one_network_down_still_shows_the_other(self):
        now = adsb_live.time.time()
        feed = adsb_live.LiveFeed((0, 0))
        row = dict(hex="abc012", lat=0, lon=0.01, alt_baro=1000, seen_pos=0.2)
        with patch.object(adsb_feed, "config", return_value=dict(adsb_feed.DEFAULTS, sources="adsb.fi, airplanes.live")), \
             patch.object(adsb_live, "fetch_raw", side_effect=[OSError("down"), (dict(now=now, ac=[row]), now)]):
            feed.poll("adsb.fi", Mock(is_set=Mock(side_effect=[False, True])))
            feed.poll("airplanes.live", Mock(is_set=Mock(side_effect=[False, True])))
            snap = feed.snapshot()
        self.assertEqual([a["id"] for a in snap["aircraft"]], ["abc012"])
        self.assertEqual(snap["sources"], {"adsb.fi": "unavailable", "airplanes.live": "connected"})
        self.assertEqual(snap["status"], "connected")

    def test_a_network_left_out_of_sources_is_not_asked(self):
        settings = dict(adsb_feed.DEFAULTS, sources="adsb.fi")
        feed = adsb_live.LiveFeed((0, 0))
        with patch.object(adsb_feed, "config", return_value=settings), \
             patch.object(adsb_live, "fetch_raw") as fetch:
            feed.poll("airplanes.live", Mock(is_set=Mock(side_effect=[False, True])))
            fetch.assert_not_called()
            self.assertEqual(feed.snapshot()["sources"], {"adsb.fi": "waiting"})


class CountsAndRadiusTest(unittest.TestCase):
    def test_the_status_box_gets_what_each_network_sends(self):
        now = adsb_live.time.time()
        row = dict(lat=0, lon=0.01, alt_baro=1000, track=90, seen_pos=0.5)
        answers = {"adsb.fi": [dict(row, hex="aaa001"), dict(row, hex="aaa002")],
                   "airplanes.live": [dict(row, hex="aaa002")],
                   "adsb.lol": [dict(row, hex="aaa002"), dict(row, hex="aaa003"),
                                dict(row, hex="aaa004", alt_baro=40000)]}   # too high: hidden, not counted
        feed = adsb_live.LiveFeed((0, 0))
        three = dict(adsb_feed.DEFAULTS, sources="adsb.fi, airplanes.live, adsb.lol")
        with patch.object(adsb_feed, "config", return_value=three), \
             patch.object(adsb_live, "fetch_raw", side_effect=lambda c, s, n: (dict(now=now, ac=answers[n]), now)):
            for name in answers:
                feed.poll(name, Mock(is_set=Mock(side_effect=[False, True])))
            snap = feed.snapshot()
        self.assertEqual(len(snap["aircraft"]), 3)
        self.assertEqual(snap["source_counts"], {"adsb.fi": {"shown": 2, "only": 1},
                                                 "airplanes.live": {"shown": 1, "only": 0},
                                                 "adsb.lol": {"shown": 2, "only": 1}})

    def test_never_asks_for_less_than_is_drawn(self):
        settings = dict(adsb_feed.DEFAULTS, fetch_radius_km="10", display_radius_km="100")
        asked = []
        link = Mock(get=Mock(side_effect=lambda url, timeout, extra=None: asked.append(url) or json.dumps(dict(now=1, ac=[])).encode()))
        with patch.dict(adsb_live._links, {"adsb.fi": link}):
            adsb_live.fetch_raw((0, 0), settings, "adsb.fi")
        self.assertTrue(asked[0].endswith("/dist/54"), asked[0])   # 100 km = 54 NM, not 10 km


class TooOftenTest(unittest.TestCase):
    """adsb.fi, Dec 2026: requests exactly a second apart got a 429 every few seconds, then 30 s of nothing."""

    def run_polls(self, outcomes, settings=None, provider="adsb.fi"):
        settings = dict(adsb_feed.DEFAULTS, **(settings or {}))
        feed = adsb_live.LiveFeed((0, 0))
        clock, waits, notes = [100.0], [], []

        def wait(seconds):
            waits.append(round(seconds, 3))
            notes.append(feed.notes.get(provider))
            clock[0] += seconds

        def answer(*_):
            got = outcomes[len(waits)]
            if got == 200:
                return dict(now=1, ac=[]), 1
            raise HTTPError("u", got, "no", {}, None)
        stop = Mock(is_set=Mock(side_effect=lambda: len(waits) >= len(outcomes)), wait=wait)
        with patch.object(adsb_feed, "config", return_value=settings), \
             patch.object(adsb_live.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(adsb_live, "fetch_raw", side_effect=answer):
            feed.poll(provider, stop)
        return waits, notes

    def test_a_429_waits_a_few_seconds_and_then_asks_a_little_less_often(self):
        waits, notes = self.run_polls([200, 429, 200, 200, 429, 200])
        self.assertEqual(waits, [1.3, 5, 1.55, 1.55, 5, 1.8])
        self.assertLess(5 + 1.8, adsb_live.thresholds(adsb_feed.DEFAULTS)[1] / 1000)   # the aircraft stay on the map
        self.assertIsNone(notes[0])
        self.assertEqual(notes[1], "asked too often, next try in 5 s, then every 1.6 s")
        self.assertIn("every 1.6 s", notes[2])

    def test_it_waits_longer_while_the_network_goes_on_refusing(self):
        waits, _ = self.run_polls([429] * 9 + [200])
        self.assertEqual(waits[:-1], [5, 10, 20, 40, 80, 160, 320, 320, 320])
        self.assertTrue(1.3 < waits[-1] <= 1.3 + adsb_live.SLOWEST_S, waits[-1])

    def test_it_asks_as_often_as_before_after_a_while_without_a_429(self):
        waits, notes = self.run_polls([429] + [200] * 400)
        self.assertEqual((waits[1], waits[-1]), (1.55, 1.3))
        self.assertIsNone(notes[-1])

    def test_a_network_with_a_daily_allowance_waits_as_before(self):
        self.assertGreaterEqual(self.run_polls([429], provider="adsb.lol")[0][0], 30)

    def test_the_old_default_in_a_saved_config_gets_the_new_one_a_chosen_value_stays(self):
        import configparser
        import config_layout
        old = config_layout.render().replace(config_layout.MARK, "# uavmap settings (layout 17).")
        for saved, expect in (("1000", "1300"), ("5000", "5000"), ("1500", "1500")):
            cp = configparser.ConfigParser(interpolation=None)
            cp.read_string(config_layout.migrate(old.replace("\nlive_refresh_ms = 1300", f"\nlive_refresh_ms = {saved}")))
            self.assertEqual(cp["adsb"]["live_refresh_ms"], expect)
        self.assertIsNone(config_layout.migrate(config_layout.render()))   # once: 1000 chosen after that stays


class SourcesDefaultUpgradeTest(unittest.TestCase):
    def test_the_old_default_gets_the_third_network_a_chosen_list_stays(self):
        import config_layout
        old = config_layout.render().replace(config_layout.MARK, "# uavmap settings (layout 9).")
        # airplanes.live closed its free API (Aug 2026); OpenSky added: every old default becomes the new one
        new = "adsb.fi, adsb.lol, opensky"
        for line, expect in (("sources = adsb.fi, airplanes.live", new),
                             ("sources = adsb.fi, airplanes.live, adsb.lol", new),
                             ("sources = adsb.fi, adsb.lol", new),
                             ("sources = adsb.fi", "adsb.fi"),
                             ("sources = airplanes.live, adsb.fi", "airplanes.live, adsb.fi")):
            text = old.replace("sources = adsb.fi, adsb.lol, opensky", line)
            import configparser
            cp = configparser.ConfigParser(interpolation=None)
            cp.read_string(config_layout.migrate(text))
            self.assertEqual(cp["adsb"]["sources"], expect)


class QuotaAndRefusalTest(unittest.TestCase):
    """Late 2026: airplanes.live answers feeders only (403); adsb.lol: 500 requests a day per IP."""

    def poll(self, provider, settings, outcome, headers=None):
        feed = adsb_live.LiveFeed((0, 0))
        stop = Mock(is_set=Mock(side_effect=[False, True]))
        link = adsb_live.Link()
        link.headers = headers
        with patch.object(adsb_feed, "config", return_value=settings), \
             patch.dict(adsb_live._links, {provider: link}), \
             patch.object(adsb_live, "fetch_raw", side_effect=[outcome]):
            feed.poll(provider, stop)
            return feed, stop.wait.call_args[0][0], feed.snapshot()

    def test_a_403_is_refused_and_asked_again_after_30_min(self):
        settings = dict(adsb_feed.DEFAULTS, sources="adsb.fi, airplanes.live")
        error = HTTPError("u", 403, "Forbidden", {}, None)
        feed, wait, snap = self.poll("airplanes.live", settings, error)
        self.assertEqual(wait, 1800)
        self.assertEqual(snap["sources"]["airplanes.live"], "refused")
        self.assertIn("feeders", snap["source_notes"]["airplanes.live"])

    def test_adsb_lol_is_paced_to_500_a_day_without_a_key(self):
        settings = dict(adsb_feed.DEFAULTS)
        now = adsb_live.time.time()
        _, wait, snap = self.poll("adsb.lol", settings, (dict(now=now, ac=[]), now))
        self.assertAlmostEqual(wait, 86400 / 450, delta=2)          # about every 3 min, not every second
        self.assertIn("500 requests a day", snap["source_notes"]["adsb.lol"])
        self.assertEqual(adsb_live.budget("adsb.fi", settings), (0, None))   # adsb.fi: 1 a second as before
        keyed = dict(settings, adsblol_api_key="k")
        self.assertAlmostEqual(adsb_live.budget("adsb.lol", keyed)[0], 86400 / (7200 * 0.9))

    def test_its_headers_spread_what_is_left_until_the_reset(self):
        headers = {"x-ratelimit-limit": "500, 500;w=86400", "x-ratelimit-remaining": "90",
                   "x-ratelimit-reset": "3600"}
        pace, limit = adsb_live.budget("adsb.lol", adsb_feed.DEFAULTS, headers)
        self.assertEqual(limit, 500)
        self.assertAlmostEqual(pace, 3600 / 81)

    def test_a_spent_allowance_waits_for_the_reset(self):
        headers = {"x-ratelimit-limit": "500", "x-ratelimit-remaining": "0", "x-ratelimit-reset": "7200"}
        error = HTTPError("u", 429, "Too Many", headers, None)
        _, wait, snap = self.poll("adsb.lol", dict(adsb_feed.DEFAULTS), error, headers)
        self.assertEqual(wait, 7200)                                  # not a 429 every 30 s all day
        self.assertEqual(snap["sources"]["adsb.lol"], "rate_limited")
        self.assertIn("used up", snap["source_notes"]["adsb.lol"])

    def test_the_key_goes_to_adsb_lol_only_and_never_to_the_page(self):
        sent = {}

        def get(url, timeout, extra=None):
            sent[url.split("/")[2]] = extra
            return json.dumps(dict(now=1_800_000_000, ac=[])).encode()
        settings = dict(adsb_feed.DEFAULTS, adsblol_api_key=" secret ")
        for name in ("adsb.lol", "adsb.fi"):
            link = adsb_live.Link()
            link.get = get
            with patch.dict(adsb_live._links, {name: link}):
                adsb_live.fetch_raw((0, 0), settings, name)
        self.assertEqual(sent, {"api.adsb.lol": {"x-api-key": "secret"}, "opendata.adsb.fi": None})
        state = adsb_feed.overlay_state(settings, "x", active=True)
        self.assertNotIn("adsblol_api_key", state["settings"])

    def test_repeated_errors_wait_longer(self):
        feed = adsb_live.LiveFeed((0, 0))
        waits = []
        stop = Mock(is_set=Mock(side_effect=[False] * 4 + [True]), wait=Mock(side_effect=waits.append))
        with patch.object(adsb_feed, "config", return_value=dict(adsb_feed.DEFAULTS)), \
             patch.object(adsb_live, "fetch_raw", side_effect=OSError("down")):
            feed.poll("adsb.fi", stop)
        self.assertEqual(waits, [5, 10, 20, 40])


class OldAnswerTest(unittest.TestCase):
    def test_an_answer_older_than_expiry_is_left_out_not_counted_as_hidden(self):
        now = adsb_live.time.time()
        row = dict(lat=0, lon=0.01, alt_baro=1000, seen_pos=0.5)
        feed = adsb_live.LiveFeed((0, 0))
        feed.answers["adsb.lol"] = (dict(now=now - 120, ac=[dict(row, hex="bbb001")]), now - 120, (0, 0))
        settings = dict(adsb_feed.DEFAULTS)
        with patch.object(adsb_feed, "config", return_value=settings), \
             patch.object(adsb_live, "fetch_raw", return_value=(dict(now=now, ac=[dict(row, hex="aaa001")]), now)):
            feed.poll("adsb.fi", Mock(is_set=Mock(side_effect=[False, True])))
            snap = feed.snapshot()
        self.assertEqual([a["id"] for a in snap["aircraft"]], ["aaa001"])
        self.assertEqual(snap["hidden"], {})
        self.assertEqual(snap["source_counts"], {"adsb.fi": {"shown": 1, "only": 1}, "adsb.lol": None,
                                                 "opensky": None})


class OpenSkyTest(unittest.TestCase):
    """OpenSky Network without an account: arrays in metres and m/s, 400 credits a day."""
    NOW = 1_800_000_000

    def state(self, **change):
        s = ["e06a1b", "ARG1234 ", "Argentina", self.NOW - 4, self.NOW - 1, -58.40, -34.55, 600.0, False,
             60.0, 135.0, -2.5, None, 640.0, "1234", False, 0, 3]
        for i, v in change.items():
            s[int(i[1:])] = v
        return s

    def test_its_rows_become_readsb_rows(self):
        out = adsb_live.from_opensky({"time": self.NOW, "states": [
            self.state(), self.state(_0="e06a1c", _8=True), self.state(_0="e06a1d", _6=None),
            self.state(_0="e06a1e", _16=2, _17=8)]})
        self.assertEqual(adsb_live.payload_time(out), self.NOW)
        a, ground, heli = out["ac"]                   # the one without a position is dropped
        self.assertEqual((a["hex"], a["lat"], a["lon"], a["seen_pos"]), ("e06a1b", -34.55, -58.40, 4))
        self.assertAlmostEqual(a["alt_baro"] * 0.3048, 600)
        self.assertAlmostEqual(a["alt_geom"] * 0.3048, 640)
        self.assertAlmostEqual(a["gs"] * 0.514444, 60)
        self.assertEqual((a["track"], a["category"], a["flight"]), (135.0, "A2", "ARG1234 "))
        self.assertEqual(ground["alt_baro"], "ground")
        self.assertNotIn("alt_geom", ground)
        self.assertEqual((heli["category"], heli["type"]), ("A7", "mlat"))
        self.assertEqual(adsb_live.from_opensky({"time": self.NOW, "states": None})["ac"], [])
        with self.assertRaises(ValueError):
            adsb_live.from_opensky({"states": []})

    def test_its_aircraft_are_drawn_like_the_others(self):
        payload = adsb_live.from_opensky({"time": self.NOW, "states": [self.state()]})
        settings = dict(adsb_feed.DEFAULTS, display_radius_km="20")
        shown = adsb_live.normalize(payload, (-34.5592, -58.4156), settings, self.NOW + 0.5)
        self.assertEqual([a["id"] for a in shown], ["e06a1b"])
        self.assertAlmostEqual(shown[0]["speed_mps"], 60, places=3)
        self.assertEqual(shown[0]["altitude_source"], "gnss")

    def test_it_is_asked_for_a_box_of_at_most_one_credit(self):
        asked = []
        link = adsb_live.Link()
        link.get = lambda url, timeout, extra=None: (asked.append((url, extra)),
                                                     json.dumps({"time": self.NOW, "states": []}).encode())[1]
        with patch.dict(adsb_live._links, {"opensky": link}):
            payload, _ = adsb_live.fetch_raw((-34.5592, -58.4156), dict(adsb_feed.DEFAULTS), "opensky")
        self.assertEqual(payload, {"now": self.NOW, "ac": []})
        url, extra = asked[0]
        self.assertTrue(url.startswith("https://opensky-network.org/api/states/all?lamin=-34.6490&"), url)
        self.assertIn("&extended=1", url)
        self.assertIsNone(extra)                      # no key, no account
        lamin, lomin, lamax, lomax = adsb_live.box((-34.5, -58.4), 2000)   # 250 nm and more: still 1 credit
        self.assertLessEqual((lamax - lamin) * (lomax - lomin), 25.0001)

    def test_it_spreads_what_is_left_until_midnight_utc(self):
        headers = {"X-Rate-Limit-Remaining": "300"}.items()
        headers = {k.lower(): v for k, v in headers}
        with patch.object(adsb_live.time, "time", return_value=86400 * 20000 + 64800):   # 18:00 UTC
            pace, limit = adsb_live.budget("opensky", adsb_feed.DEFAULTS, headers)
        self.assertEqual(limit, 400)
        self.assertAlmostEqual(pace, 21600 / 270)                         # 6 h left, 300 credits
        self.assertEqual(adsb_live.budget("opensky", adsb_feed.DEFAULTS,
                                          {"x-rate-limit-remaining": "399999"})[0], 10)   # never under 10 s

    def test_a_429_waits_as_long_as_it_says(self):
        headers = {"x-rate-limit-retry-after-seconds": "5000"}
        error = HTTPError("u", 429, "Too Many", headers, None)
        _, wait, snap = QuotaAndRefusalTest.poll(None, "opensky", dict(adsb_feed.DEFAULTS), error, headers)
        self.assertEqual(wait, 5000)
        self.assertEqual(snap["sources"]["opensky"], "rate_limited")
        note = snap["source_notes"]["opensky"]
        self.assertIn("400 requests a day used up", note)
        self.assertNotIn("key", note)                 # OpenSky has no key here

    def test_all_networks_poll_in_parallel(self):
        started = []
        with patch.object(adsb_live.LiveFeed, "poll", lambda self, name, stop, phase: started.append((name, phase))):
            adsb_live.LiveFeed((0, 0)).run(Mock())
        self.assertEqual(sorted(n for n, _ in started), ["adsb.fi", "adsb.lol", "airplanes.live", "opensky"])
        self.assertEqual(sorted(p for _, p in started), [0, 0.25, 0.5, 0.75])
