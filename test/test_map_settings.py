"""config.ini [map]: the page's "Map shows" menu and "Downloaded areas on the map" switch."""
import libpath  # noqa: F401  (lib/ on the path)
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import radio_feed


class MapSettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "config.ini"
        for p in (patch.object(radio_feed, "CONFIG_FILE", self.file),
                  patch.dict(radio_feed._config, {"mtime": None})):
            p.start()
            self.addCleanup(p.stop)

    def read(self):
        radio_feed._config["mtime"] = None   # read the file again (same-second writes keep the mtime)
        return radio_feed.config()

    def test_show_areas_is_off_by_default_and_saved_by_the_switch(self):
        self.assertIs(self.read()["show_areas"], False)
        self.assertIn("\nshow_areas = no\n", self.file.read_text())
        before = self.file.read_text()
        radio_feed.set_show_areas(True)
        self.assertIs(self.read()["show_areas"], True)
        after = self.file.read_text()
        # only that one line changed: comments (README) and every other setting stay
        self.assertEqual(before.replace("\nshow_areas = no\n", "\nshow_areas = yes\n"), after)
        self.assertIn("# show_areas = no", after)          # the README's note is not touched
        radio_feed.set_show_areas(False)
        self.assertIs(self.read()["show_areas"], False)
        for bad in ("yes", 1, None):
            with self.assertRaises(ValueError):
                radio_feed.set_show_areas(bad)

    def test_an_old_file_without_the_line_gets_it_in_map(self):
        self.file.write_text("[map]\nbuilding_layers = city\n")
        radio_feed.set_show_areas(True)
        self.assertIs(self.read()["show_areas"], True)
        self.assertEqual(self.read()["building_layers"], ["city"])
        radio_feed.set_building_layers("openbuildings, city")
        v = self.read()
        self.assertEqual((v["building_layers"], v["show_areas"]), (["openbuildings", "city"], True))


if __name__ == "__main__":
    unittest.main()
