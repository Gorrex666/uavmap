"""Two ADS-B networks in parallel: merge by aircraft address, newest position wins."""
import libpath  # noqa: F401  (lib/ on the path)
import unittest

import adsb_feed
import adsb_live

CENTER = (-34.5589, -58.4164)   # SABE


def row(ident, seen, lat=-34.56, lon=-58.42, alt=2000):
    return {"hex": ident, "lat": lat, "lon": lon, "seen_pos": seen, "alt_baro": alt, "alt_geom": alt + 300}


class SourcesTest(unittest.TestCase):
    def settings(self, **extra):
        return {**adsb_feed.DEFAULTS, **extra}

    def test_sources_setting(self):
        self.assertEqual(adsb_live.sources(self.settings()), ["adsb.fi", "adsb.lol", "opensky"])
        self.assertEqual(adsb_live.sources({"sources": " Airplanes.live "}), ["airplanes.live"])
        self.assertEqual(adsb_live.sources({"sources": "nonsense"}), ["adsb.fi"])
        self.assertEqual(adsb_live.sources({"sources": "adsb.fi, adsb.fi"}), ["adsb.fi"])

    def test_urls(self):
        fi = adsb_live.PROVIDERS["adsb.fi"].format(lat=-34.5, lon=-58.4, nm=6)
        al = adsb_live.PROVIDERS["airplanes.live"].format(lat=-34.5, lon=-58.4, nm=6)
        self.assertEqual(fi, "https://opendata.adsb.fi/api/v3/lat/-34.500000/lon/-58.400000/dist/6")
        self.assertEqual(al, "https://api.airplanes.live/v2/point/-34.500000/-58.400000/6")
        lol = adsb_live.PROVIDERS["adsb.lol"].format(lat=-34.5, lon=-58.4, nm=6)
        self.assertEqual(lol, "https://api.adsb.lol/v2/lat/-34.500000/lon/-58.400000/dist/6")

    def test_duplicate_is_shown_once_with_the_newest_position(self):
        now = 1_000_000.0
        fi = {"now": now * 1000, "ac": [row("e07583", 4.0, lat=-34.560), row("e8063e", 1.0)]}
        al = {"now": now, "ac": [row("E07583", 0.5, lat=-34.561), row("e0658e", 2.0)]}
        merged = adsb_live.merge([(fi, now), (al, now)], now)
        by_hex = {r["hex"].lower(): r for r in merged["ac"]}
        self.assertEqual(sorted(by_hex), ["e0658e", "e07583", "e8063e"])
        self.assertEqual(by_hex["e07583"]["lat"], -34.561)   # airplanes.live had it newer
        hidden = {}
        shown = adsb_live.normalize(merged, CENTER, self.settings(), now, hidden)
        self.assertEqual(sorted(a["id"] for a in shown), ["e0658e", "e07583", "e8063e"])
        self.assertEqual(hidden, {})

    def test_an_older_answer_ages_its_rows(self):
        now = 2_000_000.0
        old = {"now": now - 8, "ac": [row("aaaaaa", 1.0)]}     # answered 8 s ago
        new = {"now": now, "ac": [row("aaaaaa", 3.0)]}
        merged = adsb_live.merge([(old, now - 8), (new, now)], now)
        self.assertEqual(merged["ac"][0]["seen_pos"], 3.0)      # 1 + 8 = 9 s is older than 3 s
        alone = adsb_live.merge([(old, now - 8)], now)
        self.assertEqual(alone["ac"][0]["seen_pos"], 9.0)
        hidden = {}
        adsb_live.normalize(adsb_live.merge([({"now": now - 30, "ac": [row("bbbbbb", 1)]}, now - 30)], now),
                            CENTER, self.settings(), now, hidden)
        self.assertEqual(hidden, {"old": 1})                     # a network that stopped ages out

    def test_incomplete_new_report_preserves_other_providers_valid_position(self):
        now = 3_000_000.0
        good = {"now": now, "ac": [row("e07583", 2)]}
        for changes in ({"lat": None}, {"lon": 195}, {"seen_pos": -1}, {"alt_baro": None, "alt_geom": None}):
            bad = {"now": now, "ac": [dict(row("E07583", 0), **changes)]}
            for answers in ([(good, now), (bad, now)], [(bad, now), (good, now)]):
                with self.subTest(changes=changes):
                    merged = adsb_live.merge(answers, now)
                    shown = adsb_live.normalize(merged, CENTER, self.settings(), now)
                    self.assertEqual([(a["id"], a["initial_age_ms"]) for a in shown], [("e07583", 2000)])

    def test_hidden_counts_are_not_doubled(self):
        now = 3_000_000.0
        ground = {"hex": "e07583", "lat": -34.559, "lon": -58.412, "seen_pos": 1.0, "alt_baro": "ground"}
        a = {"now": now, "ac": [ground]}
        b = {"now": now, "ac": [dict(ground, seen_pos=2.0)]}
        hidden = {}
        adsb_live.normalize(adsb_live.merge([(a, now), (b, now)], now), CENTER, self.settings(), now, hidden)
        self.assertEqual(hidden, {"ground": 1})


if __name__ == "__main__":
    unittest.main()
