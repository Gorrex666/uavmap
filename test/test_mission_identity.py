"""Edits hit the waypoint asked for, also when another waypoint is exactly alike
(a loop that ends where it started). Before 0.577 delete / insert used list.index() /
list.remove(), which compare contents, so the first alike waypoint was changed instead."""
import libpath  # noqa: F401  (lib/ on the path)
import unittest

import mission_io

try:
    import numpy  # noqa: F401
    import shapely  # noqa: F401
    import mission_edit
except ImportError:   # mission_edit needs analysis (numpy, shapely)
    mission_edit = None


def wp(n, lat, lon, flag=0, action="WAYPOINT", p1=0):
    return (f'<missionitem no="{n}" action="{action}" lat="{lat}" lon="{lon}" alt="60" parameter1="{p1}" '
            f'parameter2="0" parameter3="1" flag="{flag}"></missionitem>')


# WP1, WP4 and WP6 are the same point, altitude and settings
LOOP = ('<mission><version value="2.3-pre8"></version>' + wp(1, -34.60, -58.40) + wp(2, -34.61, -58.41)
        + wp(3, -34.62, -58.40) + wp(4, -34.60, -58.40) + wp(5, -34.61, -58.39)
        + wp(6, -34.60, -58.40, 165) + "</mission>")


def points(m):
    return [(round(i["lat"], 2), round(i["lon"], 2), i["flag"]) for i in mission_io.items(m)]


class SameWaypointsTest(unittest.TestCase):
    def test_delete_removes_the_one_asked_for(self):
        m = mission_io.parse(LOOP)
        first = mission_io.items(m)[0]
        mission_io.delete_item(m, 3)
        self.assertIs(mission_io.items(m)[0], first)
        self.assertEqual(points(m), [(-34.6, -58.4, 0), (-34.61, -58.41, 0), (-34.62, -58.4, 0),
                                     (-34.61, -58.39, 0), (-34.6, -58.4, 165)])

    def test_insert_after_the_last_keeps_one_mission(self):
        m = mission_io.parse(LOOP)
        new = mission_io.insert_item(m, 6, mission_io.new_item("WAYPOINT", -34.63, -58.42, 60))
        self.assertEqual(len(mission_io.segments(m)), 1)
        self.assertIs(mission_io.items(m)[-1], new)
        self.assertEqual(new["flag"], mission_io.FLAG_LAST)

    def test_insert_before_an_alike_waypoint(self):
        m = mission_io.parse(LOOP)
        new = mission_io.insert_item(m, 3, mission_io.new_item("WAYPOINT", -34.63, -58.42, 60))
        self.assertIs(mission_io.items(m)[3], new)

    def test_jump_keeps_its_target(self):
        text = ('<mission>' + wp(1, -34.60, -58.40) + wp(2, -34.61, -58.41) + wp(3, -34.60, -58.40)
                + wp(4, 0, 0, action="JUMP", p1=3) + wp(5, -34.60, -58.40, 165) + "</mission>")
        m = mission_io.parse(text)
        target = mission_io.items(m)[2]
        mission_io.insert_item(m, 1, mission_io.new_item("WAYPOINT", -34.63, -58.42, 60))
        jump = mission_io.items(m)[4]
        self.assertIs(mission_io.items(m)[jump["p1"] - 1], target)

    @unittest.skipIf(mission_edit is None, "numpy and shapely needed")
    def test_page_delete(self):
        out = mission_edit.edit({"mission": LOOP, "op": "delete", "index": 3})["mission"]
        self.assertEqual(points(mission_io.parse(out))[:3], [(-34.6, -58.4, 0), (-34.61, -58.41, 0),
                                                             (-34.62, -58.4, 0)])


if __name__ == "__main__":
    unittest.main()
