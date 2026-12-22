"""Bugs found by reading the whole program again (after 0.600): each test failed before its fix."""
import libpath  # noqa: F401  (lib/ on the path)
import configparser
import contextlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import adsb_feed
import config_file
import config_layout
import radio_feed

try:
    import numpy  # noqa: F401
    import shapely  # noqa: F401
    import analysis
    import app
    import build_city
    import los_settings
except ImportError:
    analysis = None


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


def read(text):
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_string(text)
    return cp


class ConfigIniTest(unittest.TestCase):
    """config.ini as people and their editors write it."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.file = Path(d.name) / "config.ini"
        for module in (adsb_feed, radio_feed) + ((los_settings,) if analysis else ()):
            p = patch.object(module, "CONFIG_FILE", self.file)
            p.start()
            self.addCleanup(p.stop)
        p = patch.dict(radio_feed._config, {"mtime": None, "error": None})
        p.start()
        self.addCleanup(p.stop)

    def test_one_line_is_changed_however_it_is_written(self):
        for was in ("antennas = 1", "antennas: 1", "Antennas = 1", "ANTENNAS : 1", "  antennas=1"):
            text = config_file.with_option(f"# mine\n[video]\n{was}\nquality = low\n[map]\nantennas = 7\n", "video", "antennas", "2")
            cp = read(text)   # a second line for the same option would raise DuplicateOptionError
            self.assertEqual((cp["video"]["antennas"], cp["video"]["quality"], cp["map"]["antennas"]), ("2", "low", "7"), was)
            self.assertTrue(text.startswith("# mine\n"))

    def test_a_new_option_or_section_or_file(self):
        self.assertEqual(config_file.with_option("[map]\na = 1\n", "map", "b", "2"), "[map]\nb = 2\na = 1\n")
        self.assertEqual(config_file.with_option("[map]\na = 1", "video", "b", "2"), "[map]\na = 1\n\n[video]\nb = 2\n")
        self.assertEqual(config_file.with_option("", "video", "b", "2"), "[video]\nb = 2\n")
        self.assertEqual(read(config_file.with_option("[Map]\na = 1\n", "map", "b", "2"))["map"]["b"], "2")   # another section for configparser

    @unittest.skipUnless(analysis, "numpy and shapely needed")
    def test_settings_changed_in_the_page_with_a_colon_in_the_file(self):
        text = config_layout.render().replace("line_of_sight = yes", "Line_of_sight: yes").replace("show_areas = no", "show_areas: no")
        self.assertIn("Line_of_sight: yes", text)
        self.file.write_text(text, encoding="utf-8")
        los_settings.set_option("performance", "line_of_sight", "no")
        radio_feed.set_show_areas(True)
        self.assertIs(los_settings.value("performance", "line_of_sight"), False)
        self.assertIs(radio_feed.config()["show_areas"], True)
        self.assertIsNone(radio_feed._config["error"])

    def test_the_mark_of_notepad_in_front(self):
        text = config_layout.render().replace("altitude_mode = asl", "altitude_mode = keep").replace("airport = SABE", "airport = SAEZ")
        self.file.write_bytes(b"\xef\xbb\xbf" + text.encode())
        self.assertEqual(radio_feed.config()["altitude_mode"], "keep")
        self.assertIsNone(radio_feed._config["error"])
        self.assertEqual(adsb_feed._read_config()["airport"], "SAEZ")
        shown = radio_feed.config_text()   # the page's editor: loads it and saves it
        self.assertFalse(shown["text"].startswith("\ufeff"))
        radio_feed.save_config_text(shown["text"], shown["mtime"])
        radio_feed.set_show_areas(True)
        self.assertIs(radio_feed.config()["show_areas"], True)

    def test_a_letter_that_is_not_utf8_does_not_switch_the_aircraft_off(self):
        self.file.write_bytes("# antena del balcón\n[adsb]\nenabled = yes\nairport = SAEZ\n".encode("latin-1"))
        self.assertEqual((adsb_feed._read_config()["enabled"], adsb_feed._read_config()["airport"]), ("yes", "SAEZ"))
        adsb_feed.set_option("enabled", False)
        self.assertEqual(adsb_feed._read_config()["enabled"], "no")
        self.assertIn("balcón".encode("latin-1"), self.file.read_bytes())   # the rest stays as it was


class FullDisk:
    """open() for radio_feed: a disk that takes `room` more characters."""

    def __init__(self, room):
        self.room, self.opened = room, 0

    def __call__(self, *a, **k):
        self.opened += 1
        disk, f = self, open(*a, **k)

        class File:
            def write(self, text):
                if len(text) > disk.room:
                    raise OSError(28, "No space left on device")
                disk.room -= len(text)
                return f.write(text)

            def close(self):
                f.close()
        return File()


class RecorderTest(unittest.TestCase):
    """A full disk must never stop the telemetry (an exception here ended the reader of the radio)."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        for p in (patch.object(radio_feed, "REC_DIR", self.d), patch.object(radio_feed, "mission_text", lambda: None),
                  patch.object(radio_feed, "config", lambda: {"record_flights": True})):
            p.start()
            self.addCleanup(p.stop)
        self.rec = radio_feed.Recorder("test")

    def fly(self, disk, seconds, t0=0.0, armed=True):
        said = io.StringIO()
        with patch.object(radio_feed, "open", disk, create=True), contextlib.redirect_stdout(said):
            for k in range(round(seconds * 10)):
                self.rec.frame(b"\x01\x02", t0 + k / 10, armed)
        return said.getvalue()

    def test_no_room_for_the_file(self):
        disk = FullDisk(0)
        said = self.fly(disk, 65)
        self.assertEqual(disk.opened, 3)             # at 0, 30 and 60 s: not at every frame
        self.assertEqual(said.count("Cannot record the flight"), 3)
        self.assertEqual(list(self.d.iterdir()), [])  # no empty files
        self.assertIsNone(radio_feed.recording_now["name"])

    def test_it_fills_up_in_flight_and_gets_room_again(self):
        disk = FullDisk(600)
        self.fly(disk, 20)
        self.assertIsNone(self.rec.fh)
        first, = self.d.iterdir()
        kept = [json.loads(x) for x in first.read_text().splitlines()]
        self.assertEqual(kept[0]["type"], "header")
        self.assertGreater(len(kept), 5)              # what fitted is kept
        first.rename(self.d / "first.jsonl")           # (the names go by the second)
        disk.room = 10 ** 6
        self.fly(disk, 25, 20.0)
        second, = (f for f in self.d.iterdir() if f.name != "first.jsonl")
        self.rec.close()
        self.assertGreater(len(second.read_text().splitlines()), 200)   # with the 30 s before it

    def test_full_while_the_seconds_before_arming_are_written(self):
        disk = FullDisk(500)
        self.fly(disk, 20, armed=False)
        self.fly(disk, 1, 20.0)
        self.assertIsNone(self.rec.fh)


@unittest.skipUnless(analysis, "numpy and shapely needed")
class DataTest(unittest.TestCase):
    def test_a_question_nobody_waits_for_is_not_asked(self):
        """Earth Engine hangs: the questions waiting behind the hung ones are dropped, not asked later."""
        import areas
        go, asked = threading.Event(), []

        def layers():
            asked.append(1)
            go.wait(10)
            raise OSError("offline")
        with patch.object(analysis, "layers", layers), patch.object(analysis, "OB_EE_TIMEOUT_S", 0.05), \
                patch.object(areas, "at_point", lambda *a: None), patch.object(analysis, "OB_EE_PAUSE_S", 0), \
                patch.dict("sys.modules", {"ee": object()}):
            for k in range(6):
                with self.assertRaises(ValueError):
                    analysis.ob_at(10 + k, 10)
            go.set()
            analysis._ob_pool.submit(int).result(5)
        self.assertLessEqual(len(asked), analysis._ob_pool._max_workers)

    def test_the_last_words_of_the_import(self):
        """Its result came just after the app had looked, and the process was gone when it looked for that."""
        answers = iter([TimeoutError(), ("error", "not in GPS coordinates")])

        class Queue:
            def get(self, timeout):
                a = next(answers)
                if isinstance(a, Exception):
                    raise a
                return a

        class Process:
            start = join = lambda self, *a: None
            is_alive = lambda self: False
        context = type("Context", (), {"Queue": Queue, "Process": lambda self, **k: Process()})
        with patch("multiprocessing.get_context", lambda kind: context()), patch.dict(app.JOB, {"state": "running", "error": None}):
            app._run_job("order", {"order": []})
            self.assertEqual(app.JOB["error"], "not in GPS coordinates")

    def test_an_import_that_fails_leaves_no_half_file(self):
        with tempfile.TemporaryDirectory() as d, quiet(), patch.object(build_city, "OUT", Path(d) / "city_buildings.sqlite"):
            rows = [{"type": "Feature", "properties": {"height": 9}, "geometry": {"type": "Polygon", "coordinates": [[
                [x, y], [x + 1e-4, y], [x + 1e-4, y + 1e-4], [x, y]]]}} for x, y in ((-58.4, -34.6), (5_640_000, 6_170_000))]
            f = Path(d) / "metres.geojsonl"
            f.write_text("\n".join(map(json.dumps, rows)))
            with self.assertRaises(build_city.ImportError_):
                build_city.build(f, height="height")   # the second one is not in GPS coordinates
            self.assertEqual([p.name for p in Path(d).iterdir()], ["metres.geojsonl"])


if __name__ == "__main__":
    unittest.main()
