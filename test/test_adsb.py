import libpath  # noqa: F401  (lib/ on the path)
import configparser
import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import adsb_diagnostics
import adsb_feed


class AdsbTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        self.config = self.data / "config.ini"
        for override in (patch.object(adsb_feed, "CONFIG_FILE", self.config),
                         patch.object(adsb_diagnostics, "DATA", self.data)):
            override.start()
            self.addCleanup(override.stop)
        adsb_feed.clear()
        self.addCleanup(adsb_feed.clear)
        self.addCleanup(adsb_diagnostics.diagnostics.close)

    def test_config_template_matches_defaults(self):
        template = Path(__file__).resolve().parents[1] / "config.ini.example"
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(template, encoding="utf-8")
        import config_layout
        # config.ini.example is the file the app writes; its [adsb] values are the code's defaults
        self.assertEqual(template.read_text(encoding="utf-8"), config_layout.render())
        self.assertEqual(dict(parser["adsb"]),
                         {k: v for k, v in adsb_feed.DEFAULTS.items() if k in parser["adsb"]})
        self.assertFalse(self.config.exists())

    def test_config_reload_and_disable(self):
        self.config.write_text("[adsb]\nicon_scale = 1.5\nicon_color = #ffffff\n", encoding="utf-8")
        snapshot = adsb_feed.snapshot(demo=True)
        self.assertTrue(snapshot["active"])
        self.assertEqual(snapshot["settings"]["icon_color"], "#ffffff")
        self.assertEqual(snapshot["settings"]["icon_scale"], "1.5")
        self.config.write_text("[adsb]\nenabled = off\n", encoding="utf-8")
        self.assertFalse(adsb_feed.snapshot(demo=True)["active"])
        self.config.write_text("[adsb\n", encoding="utf-8")
        self.assertFalse(adsb_feed.snapshot(demo=True)["active"])

    def test_demo_isolation_and_classification(self):
        adsb_feed.publish_demo()
        offline = adsb_feed.snapshot()
        self.assertFalse(offline["demo"])
        self.assertFalse(offline["active"])
        self.assertEqual(offline["aircraft"], [])
        demo = adsb_feed.snapshot(demo=True)
        self.assertEqual(demo["source"], "simulation")
        self.assertEqual(demo["status"], "fresh")
        self.assertEqual([a["icon_type"] for a in demo["aircraft"]],
                         ["helicopter", "light", "airliner"])
        self.assertEqual(adsb_feed.classify_aircraft(" c172 "), "light")
        self.assertEqual(adsb_feed.classify_aircraft(None), "unknown")
        self.assertEqual(adsb_feed.classify_aircraft("ZZZZ"), "unknown")

    def test_simulated_sample_ages_without_polling_refreshing_it(self):
        with patch.object(adsb_feed.time, "monotonic", return_value=100) as clock:
            adsb_feed.publish_demo()
            for age, status in [(4, "fresh"), (5, "stale"), (15, "expired")]:
                with self.subTest(age=age):
                    clock.return_value = 100 + age
                    snapshot = adsb_feed.snapshot(demo=True)
                    self.assertEqual(snapshot["status"], status)
                    self.assertEqual(bool(snapshot["aircraft"]), status != "expired")
        self.assertEqual(adsb_feed.data_quality(5000, {
            "stale_after_ms": "nan", "expire_after_ms": "-1",
        }), "expired")

    def test_diagnostics_are_opt_in_and_record_snapshot_timing(self):
        adsb_feed.publish_demo()
        adsb_feed.snapshot(demo=True)
        self.assertFalse((self.data / "logs").exists())
        self.config.write_text(
            "[adsb]\ndiagnostic_logging = on\ndiagnostic_flush_ms = 0\n", encoding="utf-8")
        adsb_feed.snapshot()
        self.assertFalse((self.data / "logs").exists())
        snapshot = adsb_feed.snapshot(demo=True)
        self.assertNotIn("diagnostic_directory", snapshot["settings"])
        self.config.unlink()
        adsb_feed.snapshot(demo=True)
        self.assertIsNone(adsb_diagnostics.diagnostics.file)
        path, = (self.data / "logs" / "adsb").glob("*.csv")
        with path.open(newline="", encoding="utf-8") as file:
            row, = csv.DictReader(file)
        self.assertEqual((row["event"], row["source"], row["status"]),
                         ("snapshot", "simulation", "fresh"))
        self.assertGreaterEqual(float(row["position_age_ms"]), 0)
        self.assertGreaterEqual(float(row["duration_ms"]), 0)

    def test_diagnostic_failure_does_not_interrupt_the_demo(self):
        (self.data / "blocked").touch()
        self.config.write_text(
            "[adsb]\ndiagnostic_logging = on\ndiagnostic_directory = blocked\n", encoding="utf-8")
        adsb_feed.publish_demo()
        with self.assertLogs("adsb_diagnostics", "WARNING"):
            self.assertEqual(adsb_feed.snapshot(demo=True)["status"], "fresh")

    def test_button_saves_enabled_only_in_the_adsb_section(self):
        self.config.write_text("# my notes\n[other]\nenabled = yes\n\n[adsb]\n# keep me\n"
                               "enabled = yes\nairport = EZE\n", encoding="utf-8")
        adsb_feed.set_enabled(False)
        text = self.config.read_text(encoding="utf-8")
        self.assertIn("# my notes", text)
        self.assertIn("# keep me", text)
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(text)
        self.assertEqual(parser["other"]["enabled"], "yes")
        self.assertEqual(parser["adsb"]["enabled"], "no")
        self.assertEqual(parser["adsb"]["airport"], "EZE")
        self.assertFalse(adsb_feed.enabled())
        adsb_feed.set_enabled(True)
        self.assertTrue(adsb_feed.enabled())

    def test_button_adds_the_setting_when_missing(self):
        self.config.write_text("[adsb]\nairport = EZE\n", encoding="utf-8")
        adsb_feed.set_enabled(False)
        self.assertFalse(adsb_feed.enabled())
        self.assertEqual(adsb_feed.config()["airport"], "EZE")
        self.config.write_text("[map]\nbuilding_layers = city\n", encoding="utf-8")
        adsb_feed.set_enabled(False)
        self.assertFalse(adsb_feed.enabled())
        self.assertIn("building_layers = city", self.config.read_text(encoding="utf-8"))

    def test_button_refuses_a_broken_config(self):
        self.config.write_text("[adsb\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            adsb_feed.set_enabled(True)
        self.assertEqual(self.config.read_text(encoding="utf-8"), "[adsb\n")


class SeparateSettingsTest(unittest.TestCase):
    def test_prediction_settings_are_kept_and_separate_from_the_animation(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config = Path(directory.name) / "config.ini"
        text = "[adsb]\nprediction_enabled = off\nprediction_delay_ms = 1500\n"
        config.write_text(text, encoding="utf-8")
        import radio_feed
        with patch.object(radio_feed, "CONFIG_FILE", config), patch.object(adsb_feed, "CONFIG_FILE", config):
            radio_feed._config["mtime"] = None
            radio_feed.config()
            settings = adsb_feed.config()
        written = config.read_text(encoding="utf-8")   # now in the new layout: kept, same values
        self.assertIn("prediction_enabled = off\nprediction_delay_ms = 1500\n", written)
        self.assertEqual((settings["prediction_enabled"], settings["prediction_delay_ms"]), ("off", "1500"))
        self.assertEqual((settings["animate_aircraft"], settings["aircraft_icon_rate"]), ("yes", "0"))


class AnimateButtonTest(unittest.TestCase):
    def test_a_button_saves_animate_aircraft_only(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config = Path(directory.name) / "config.ini"
        config.write_text("[adsb]\nenabled = yes\nprediction_enabled = off\n", encoding="utf-8")
        with patch.object(adsb_feed, "CONFIG_FILE", config):
            adsb_feed.set_option("animate_aircraft", False)
            settings = adsb_feed.config()
            self.assertEqual(settings["animate_aircraft"], "no")
            self.assertEqual((settings["enabled"], settings["prediction_enabled"]), ("yes", "off"))
            adsb_feed.set_option("animate_aircraft", True)
            self.assertEqual(adsb_feed.config()["animate_aircraft"], "yes")


class ConfigEditorTest(unittest.TestCase):
    """The config.ini editor at the bottom of the panel."""
    def setUp(self):
        import radio_feed
        self.rf = radio_feed
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.config = Path(directory.name) / "config.ini"
        override = patch.object(radio_feed, "CONFIG_FILE", self.config)
        override.start()
        self.addCleanup(override.stop)
        radio_feed._config["mtime"] = None

    def test_load_edit_save(self):
        loaded = self.rf.config_text()
        self.assertIn("[adsb]", loaded["text"])
        self.assertIsInstance(loaded["mtime"], str)   # too big for a JavaScript number
        saved = self.rf.save_config_text(loaded["text"].replace("airport = SABE", "airport = SAEZ"), loaded["mtime"])
        self.assertIn("airport = SAEZ", self.config.read_text(encoding="utf-8"))
        self.assertNotEqual(saved["mtime"], loaded["mtime"])

    def test_broken_text_is_refused_and_the_file_kept(self):
        loaded = self.rf.config_text()
        with self.assertRaisesRegex(ValueError, "error"):
            self.rf.save_config_text("[adsb\nairport = X\n", loaded["mtime"])
        self.assertEqual(self.config.read_text(encoding="utf-8"), loaded["text"])

    def test_same_size_edit_with_same_timestamp_requires_reload(self):
        import os
        loaded = self.rf.config_text()
        before = self.config.stat()
        content = self.config.read_bytes().replace(b"airport = SABE", b"airport = SAEZ")
        self.config.write_bytes(content)
        os.utime(self.config, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, "Reload"):
            self.rf.save_config_text(loaded["text"], loaded["mtime"])
        self.assertEqual(self.config.read_bytes(), content)

    def test_a_file_changed_meanwhile_is_not_overwritten(self):
        loaded = self.rf.config_text()
        import os, time
        os.utime(self.config, ns=(time.time_ns(), self.config.stat().st_mtime_ns + 5_000_000_000))
        with self.assertRaisesRegex(ValueError, "Reload"):
            self.rf.save_config_text(loaded["text"] + "\n# mine\n", loaded["mtime"])
        self.assertNotIn("# mine", self.config.read_text(encoding="utf-8"))


class ConfigLayoutTest(unittest.TestCase):
    """config.ini: every setting in order, README at the end; older files converted once."""
    OLD = """# my notes
[telemetry]
# my port
udp_port = 14551
hud_max_rate = 20

[adsb]
airport = SAEZ
prediction_enabled = off
prediction_delay_ms = 1500
display_radius_km = 25
Show_Radius_Circle = on

[mine]
colour = blue
"""

    def setUp(self):
        import radio_feed
        self.rf = radio_feed
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.config = self.dir / "config.ini"
        for override in (patch.object(radio_feed, "CONFIG_FILE", self.config),
                         patch.object(adsb_feed, "CONFIG_FILE", self.config)):
            override.start()
            self.addCleanup(override.stop)
        radio_feed._config["mtime"] = None

    def test_new_file_lists_every_setting_then_the_readme(self):
        import config_layout
        self.rf.config()
        text = self.config.read_text(encoding="utf-8")
        self.assertTrue(config_layout.is_current(text))
        settings, readme = text.split("# ====", 1)
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(text)
        for section, keys in config_layout.KNOWN.items():
            self.assertEqual(list(parser[section]), keys)
            for key in keys:
                self.assertIn(f"# {key} =", readme)      # a note for every setting
        self.assertNotIn("\n#", settings.split("[earthengine]", 1)[1])   # no comments between settings

    def test_old_file_is_converted_once_keeping_every_value(self):
        self.config.write_text(self.OLD, encoding="utf-8")
        values = self.rf.config()
        text = self.config.read_text(encoding="utf-8")
        self.assertEqual((self.dir / "config.ini.bak").read_text(encoding="utf-8"), self.OLD)
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(text)
        self.assertEqual(parser["telemetry"]["udp_port"], "14551")
        self.assertEqual(parser["telemetry"]["hud_max_rate"], "20")
        self.assertEqual(parser["telemetry"]["map_max_rate"], "10")          # missing: default added
        self.assertEqual(parser["adsb"]["airport"], "SAEZ")
        self.assertEqual(parser["adsb"]["display_radius_km"], "25")
        self.assertEqual(parser["adsb"]["prediction_enabled"], "off")        # the user's own lines,
        self.assertEqual(parser["adsb"]["prediction_delay_ms"], "1500")      # kept as they were
        self.assertEqual(parser["adsb"]["Show_Radius_Circle"], "on")
        self.assertEqual(parser["mine"]["colour"], "blue")
        self.assertEqual(values["udp_port"], 14551)
        self.assertEqual(values["hud_max_rate"], 20)
        self.assertEqual(adsb_feed.config()["airport"], "SAEZ")
        # a second start changes nothing and makes no second backup
        self.rf._config["mtime"] = None
        self.rf.config()
        self.assertEqual(self.config.read_text(encoding="utf-8"), text)
        self.assertFalse((self.dir / "config.ini.bak2").exists())

    def test_a_layout_7_file_gets_both_icon_rates_and_keeps_animation_fps(self):
        import config_layout
        seven = config_layout.render().replace(config_layout.MARK, "# uavmap settings (layout 7).").replace(
            "[adsb]\n", "[adsb]\nanimation_fps = 30\n", 1)
        seven = seven.replace("aircraft_icon_rate = 0\n", "", 1).replace("uav_icon_rate = 30\n", "", 1)
        self.config.write_text(seven, encoding="utf-8")
        values = self.rf.config()
        text = self.config.read_text(encoding="utf-8")
        self.assertTrue(config_layout.is_current(text))
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(text)
        self.assertEqual(parser["map"]["aircraft_icon_rate"], "30")   # the old animation_fps value
        self.assertEqual(parser["map"]["uav_icon_rate"], "30")        # new: the default
        self.assertFalse(parser.has_option("adsb", "animation_fps"))  # moved, not kept twice
        self.assertEqual(adsb_feed.config()["aircraft_icon_rate"], "30")
        self.assertEqual(values["uav_icon_rate"], 30)

    def test_uav_icon_rate_is_read_and_checked(self):
        self.rf.config()
        text = self.config.read_text(encoding="utf-8")
        self.config.write_text(text.replace("uav_icon_rate = 30", "uav_icon_rate = 12"), encoding="utf-8")
        self.rf._config["mtime"] = None
        self.assertEqual(self.rf.config()["uav_icon_rate"], 12)
        self.config.write_text(text.replace("uav_icon_rate = 30", "uav_icon_rate = 0"), encoding="utf-8")
        self.rf._config["mtime"] = None
        self.rf.config()
        self.assertIn("uav_icon_rate", self.rf._config["error"])   # a wrong value keeps the last good one
        self.assertEqual(self.rf._config["values"]["uav_icon_rate"], 12)

    def test_buttons_still_write_their_line(self):
        self.rf.config()
        adsb_feed.set_option("animate_aircraft", False)
        adsb_feed.set_enabled(False)
        settings = adsb_feed.config()
        self.assertEqual((settings["animate_aircraft"], settings["enabled"]), ("no", "no"))
        self.assertEqual(self.config.read_text(encoding="utf-8").count("animate_aircraft = "), 2)  # line + note
