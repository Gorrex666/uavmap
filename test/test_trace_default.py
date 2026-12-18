"""config.ini [debug] trace: off by default, and a file still on the old default (yes) is turned off once."""
import libpath  # noqa: F401  (lib/ on the path)
import configparser
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config_layout  # noqa: E402


def trace_after_migrate(text):
    cp = configparser.ConfigParser(interpolation=None)
    cp.read_string(config_layout.migrate(text))
    return cp["debug"]["trace"]


class TraceDefaultTest(unittest.TestCase):
    def test_new_file_has_tracing_off(self):
        cp = configparser.ConfigParser(interpolation=None)
        cp.read_string(config_layout.render())
        self.assertEqual(cp["debug"]["trace"], "no")

    def test_old_default_is_turned_off_once(self):
        old = config_layout.render().replace(config_layout.MARK, "# uavmap settings (layout 10).")
        old = old.replace("\ntrace = no\n", "\ntrace = yes\n", 1)
        self.assertEqual(trace_after_migrate(old), "no")

    def test_yes_set_after_the_change_stays(self):
        # a file already on this layout is not converted again, so a later "yes" stays
        text = config_layout.render().replace("\ntrace = no\n", "\ntrace = yes\n", 1)
        self.assertTrue(config_layout.is_current(text))


if __name__ == "__main__":
    unittest.main()
