"""A mission started on the map: op "new" of /api/mission_edit, and the ground height under a point."""
import libpath  # noqa: F401  (lib/ on the path)
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analysis
import areas
import mission_edit
import mission_io as mio


def new(**kw):
    return mission_edit.edit({"op": "new", "lat": -34.6, "lon": -58.45, "alt": 100, **kw})


class NewMission(unittest.TestCase):
    def test_one_waypoint_then_more(self):
        r = new()
        self.assertEqual(r["wps"], [{"lat": -34.6, "lon": -58.45, "alt": 100, "p3": 0, "action": "WAYPOINT", "p1": 0, "p2": 0}])
        m = mio.parse(r["mission"])
        self.assertEqual([i["flag"] for i in mio.items(m)], [mio.FLAG_LAST])
        self.assertEqual(mio.check(m), [])
        with self.assertRaises(ValueError):          # no route yet: the check says so
            analysis.read_route(r["mission"], 1, None)
        r = mission_edit.edit({"op": "add", "mission": r["mission"], "lat": -34.61, "lon": -58.46})
        self.assertEqual([i["flag"] for i in mio.items(mio.parse(r["mission"]))], [0, mio.FLAG_LAST])
        self.assertEqual([w["alt"] for w in r["wps"]], [100, 100])
        home, path, _ = analysis.read_route(r["mission"], 1, None)
        self.assertEqual((home["src"], len(path)), ("WP1", 2))

    def test_altitude_mode(self):
        self.assertEqual(new(alt=131, alt_mode="asl")["wps"][0]["p3"], 1)
        r = new(alt=131, alt_mode="asl")
        r = mission_edit.edit({"op": "add", "mission": r["mission"], "lat": -34.61, "lon": -58.46})
        self.assertEqual([(w["alt"], w["p3"]) for w in r["wps"]], [(131, 1), (131, 1)])

    def test_bad_values_are_refused(self):
        for bad in ({"lat": 91}, {"lon": 200}, {"lat": None}, {"alt": "x"}, {"alt": float("nan")}, {"alt_mode": "agl"}):
            with self.subTest(bad=bad), self.assertRaises(mio.MissionError):
                new(**bad)

    def test_back_to_one_waypoint_only_for_a_new_mission(self):
        two = mission_edit.edit({"op": "add", "mission": new()["mission"], "lat": -34.61, "lon": -58.46})["mission"]
        with self.assertRaises(mio.MissionError):
            mission_edit.edit({"op": "delete", "mission": two, "index": 1})
        one = mission_edit.edit({"op": "delete", "mission": two, "index": 0, "to_one": True})
        self.assertEqual([w["lat"] for w in one["wps"]], [-34.61])
        self.assertEqual([i["flag"] for i in mio.items(mio.parse(one["mission"]))], [mio.FLAG_LAST])
        with self.assertRaises(mio.MissionError):    # the last one: the page closes the mission instead
            mission_edit.edit({"op": "delete", "mission": one["mission"], "index": 0, "to_one": True})


class Read(unittest.TestCase):
    def test_nothing_changes(self):
        """The standalone window asks for the waypoints of a mission it opens: the text stays, to the letter."""
        text = """<mission><missionitem no="1" action="WAYPOINT" lat="-34.61" lon="-58.45" alt="60" parameter1="750" parameter2="0" parameter3="0" flag="0"/>
 <missionitem no="2" action="POSHOLD_TIME" lat="-34.62" lon="-58.45" alt="70" parameter1="30" parameter2="0" parameter3="1" flag="0"/><missionitem no="3" action="RTH" flag="165"/></mission>"""
        r = mission_edit.edit({"op": "read", "mission": text})
        self.assertEqual(r["mission"], text)
        self.assertEqual([(w["action"], w["p1"], w["p2"], w["alt"]) for w in r["wps"]], [("WAYPOINT", 750, 0, 60), ("POSHOLD_TIME", 30, 0, 70)])
        same = mission_edit.edit({"op": "alt", "mission": text, "index": 0, "alt": 60})["wps"]
        self.assertEqual(same, r["wps"])   # every other edit answers with the same


class GroundHere(unittest.TestCase):
    def test_order_of_the_sources(self):
        with mock.patch.object(analysis, "home_ground", return_value=7.5), \
                mock.patch.object(analysis, "ob_at", side_effect=AssertionError("not asked")):
            self.assertEqual(analysis.ground_here(-34.6, -58.4), 7.5)
            self.assertEqual(analysis.ground_here(-34.6, -58.4, fake=True), 7.5)
        with mock.patch.object(analysis, "home_ground", return_value=None):
            self.assertEqual(analysis.ground_here(-34.6, -58.4, fake=True), analysis.FAKE_GROUND_M)
            with mock.patch.object(analysis, "ob_at", return_value={"asl": 30, "ground": 12.0, "src": "area"}):
                self.assertEqual(analysis.ground_here(-34.6, -58.4), 12.0)

    def test_not_known_is_none_and_never_waits_without_earth_engine(self):
        with mock.patch.object(areas, "at_point", return_value=None), \
                mock.patch.object(analysis, "home_ground", return_value=None):
            self.assertIsNone(analysis.ground_here(-34.6, -58.4, ee_ok=False))


if __name__ == "__main__":
    unittest.main()
