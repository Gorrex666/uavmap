"""Aircraft icons: grouped by size like FlightRadar24, every type gets a real icon."""
import libpath  # noqa: F401  (lib/ on the path)
import re
import unittest
from pathlib import Path

import adsb_feed
import aircraft_database

GROUPS = ("helicopter", "light", "twin_prop", "four_prop", "small_jet", "airliner", "heavy", "quad_jet",
          "glider", "balloon", "drone", "ground_vehicle", "unknown")


class IconTest(unittest.TestCase):
    def test_examples(self):
        for code, want in {"R44": "helicopter", "C172": "light", "C208": "light", "BE20": "twin_prop",
                           "AT76": "twin_prop", "DHC7": "four_prop", "C130": "four_prop", "C560": "small_jet",
                           "GLF6": "small_jet", "A320": "airliner", "B38M": "airliner", "A332": "heavy",
                           "B789": "heavy", "B744": "quad_jet", "A388": "quad_jet"}.items():
            self.assertEqual(adsb_feed.classify_aircraft(code), want, code)

    def test_size_category_when_the_type_is_unknown(self):
        c = adsb_feed.classify_aircraft
        self.assertEqual(c(None, "A1"), "light")
        self.assertEqual(c("", "A3"), "airliner")
        self.assertEqual(c("ZZZZ", "A5"), "heavy")
        self.assertEqual(c(None, "A7"), "helicopter")
        self.assertEqual(c(None, "B1"), "glider")
        self.assertEqual(c(None, "B2"), "balloon")
        self.assertEqual(c(None, "B6"), "drone")
        self.assertEqual(c(None, "C1"), "ground_vehicle")
        self.assertEqual(c("C172", "C2"), "ground_vehicle")   # a vehicle says so itself
        self.assertEqual(c(None, None), "unknown")

    def test_every_database_type_gets_a_drawn_group(self):
        groups = {adsb_feed.classify_aircraft(code) for code in aircraft_database.AIRCRAFT}
        self.assertLessEqual(groups, set(GROUPS))

    def test_every_group_has_a_drawing_and_a_size(self):
        js = Path(__file__).resolve().parent.parent.joinpath("static", "adsb_icons.js").read_text()
        drawn = set(re.findall(r"\n    (\w+): `", js))
        for g in GROUPS:
            self.assertIn(g, drawn, g)
            self.assertIn(g + "_size_px", adsb_feed.DEFAULTS, g)

    def test_line_parts_are_not_painted_with_the_outline(self):
        root = Path(__file__).resolve().parent.parent / "static"
        css = (root / "adsb.css").read_text()
        self.assertIn(".adsb-symbol svg .line", css)
        for js in ("adsb_icons.js", "adsb.js"):
            self.assertNotIn('stroke="#898778"', (root / js).read_text())
            self.assertNotIn('stroke="currentColor"', (root / js).read_text())


if __name__ == "__main__":
    unittest.main()
