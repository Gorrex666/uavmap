"""Files with several missions (each ends with flag 165): one is checked and edited at a time."""
import libpath  # noqa: F401  (lib/ on the path)
import unittest
from pathlib import Path

try:
    import numpy  # noqa: F401
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy and shapely needed")

import analysis
import mission_edit
import mission_io

TWO = """<?xml version="1.0" encoding="utf-8"?>
<mission>
  <version value="2.3-pre8"></version>
  <missionitem no="1" action="WAYPOINT" lat="-34.5600000" lon="-58.4100000" alt="50" parameter1="0" parameter2="0" parameter3="0" flag="0"></missionitem>
  <missionitem no="2" action="WAYPOINT" lat="-34.5610000" lon="-58.4110000" alt="55" parameter1="0" parameter2="0" parameter3="0" flag="0"></missionitem>
  <missionitem no="3" action="RTH" lat="0.0000000" lon="0.0000000" alt="0" parameter1="0" parameter2="0" parameter3="0" flag="165"></missionitem>
  <missionitem no="1" action="WAYPOINT" lat="-34.6000000" lon="-58.4500000" alt="70" parameter1="0" parameter2="0" parameter3="0" flag="0"></missionitem>
  <missionitem no="2" action="WAYPOINT" lat="-34.6010000" lon="-58.4510000" alt="75" parameter1="0" parameter2="0" parameter3="0" flag="0"></missionitem>
  <missionitem no="3" action="WAYPOINT" lat="-34.6020000" lon="-58.4520000" alt="80" parameter1="0" parameter2="0" parameter3="0" flag="165"></missionitem>
</mission>
"""


class MultiMissionTest(unittest.TestCase):
    def test_each_mission_is_its_own_route(self):
        self.assertEqual(analysis.mission_count(TWO), 2)
        one, two = analysis.parse_mission(TWO), analysis.parse_mission(TWO, 2)
        self.assertEqual([w["alt"] for w in one], [50, 55])          # no leg into mission 2
        self.assertEqual([w["alt"] for w in two], [70, 75, 80])
        with self.assertRaisesRegex(ValueError, "holds 2 missions"):
            analysis.parse_mission(TWO, 3)
        demo = (Path(__file__).resolve().parent.parent / "demo" / "demo_flight.mission").read_text()
        self.assertEqual(analysis.mission_count(demo), 1)

    def test_the_route_check_says_which_mission(self):
        analysis.set_preset("AUTO")
        r = analysis.analyze(TWO, fake=True, mission=2)
        self.assertEqual((r["mission"], r["missions"], len(r["wps"])), (2, 2, 3))
        self.assertLess(r["total"], 400)                              # the 5.6 km jump between them is gone

    def test_edits_change_only_the_chosen_mission(self):
        r = mission_edit.edit({"mission": TWO, "mission_no": 2, "op": "alt", "index": 0, "alt": 99})
        self.assertEqual([w["alt"] for w in r["wps"]], [99, 75, 80])
        self.assertEqual([w["alt"] for w in analysis.parse_mission(r["mission"])], [50, 55])
        r = mission_edit.edit({"mission": r["mission"], "mission_no": 2, "op": "delete", "index": 2})
        m = mission_io.parse(r["mission"])
        self.assertEqual([len(s) for s in mission_io.segments(m)], [3, 2])   # mission 2 still ends with 165
        self.assertEqual([w["alt"] for w in r["wps"]], [99, 75])
        r = mission_edit.edit({"mission": r["mission"], "mission_no": 1, "op": "add", "lat": -34.562, "lon": -58.412})
        self.assertEqual(len(analysis.parse_mission(r["mission"], 1)), 3)
        self.assertEqual(len(analysis.parse_mission(r["mission"], 2)), 2)
        with self.assertRaises(mission_io.MissionError):
            mission_edit.edit({"mission": TWO, "mission_no": 5, "op": "alt", "index": 0, "alt": 1})


if __name__ == "__main__":
    unittest.main()
