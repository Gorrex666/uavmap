"""The route check (analysis.parse_mission) sees the same waypoints as the
editor and Save (mission_io, an XML parser). Before 0.577 a waypoint inside a comment was
checked as part of the route (and edits then failed), and 'single quotes' gave no waypoints."""
import libpath  # noqa: F401  (lib/ on the path)
import unittest

try:
    import numpy  # noqa: F401
    import shapely  # noqa: F401
except ImportError:
    raise unittest.SkipTest("numpy and shapely needed")

import analysis
import mission_edit
import mission_io


def wp(n, lat, flag=0, q='"', action="WAYPOINT"):
    return (f"<missionitem no={q}{n}{q} action={q}{action}{q} lat={q}{lat}{q} lon={q}-58.40{q} alt={q}60{q} "
            f"parameter1={q}0{q} parameter2={q}0{q} parameter3={q}1{q} flag={q}{flag}{q}></missionitem>")


def route(text):
    return [w["lat"] for w in analysis.parse_mission(text)]


def editor(text):
    m = mission_io.parse(text)
    return [i["lat"] for i in mission_edit._geo(text, m)]


class RouteParsingTest(unittest.TestCase):
    def check(self, text, lats):
        self.assertEqual(route(text), lats)
        self.assertEqual(editor(text), lats)

    def test_commented_out_waypoint_is_not_flown(self):
        text = ("<mission>" + wp(1, -34.60) + "<!-- old: " + wp(2, -34.70) + " -->" + wp(2, -34.61)
                + wp(3, -34.62, 165) + "</mission>")
        self.check(text, [-34.60, -34.61, -34.62])
        out = mission_edit.edit({"mission": text, "op": "move", "index": 1, "lat": -34.615, "lon": -58.4})
        self.assertEqual([w["lat"] for w in out["wps"]], [-34.60, -34.615, -34.62])

    def test_commented_out_mission_end_does_not_split(self):
        text = ("<mission>" + wp(1, -34.60) + "<!-- " + wp(2, -34.70, 165) + " -->" + wp(2, -34.61)
                + wp(3, -34.62, 165) + "</mission>")
        self.assertEqual(analysis.mission_count(text), 1)
        self.check(text, [-34.60, -34.61, -34.62])

    def test_single_quotes(self):
        text = "<mission>" + wp(1, -34.60, q="'") + wp(2, -34.61, q="'") + wp(3, -34.62, 165, q="'") + "</mission>"
        self.check(text, [-34.60, -34.61, -34.62])

    def test_numeric_actions(self):
        text = ("<mission>" + wp(1, -34.60, action="1") + wp(2, -34.61, action="3")
                + wp(3, 0, action="4") + wp(4, -34.62, 165, action="8") + "</mission>")
        self.check(text, [-34.60, -34.61, -34.62])

    def test_home_in_a_comment_is_not_used(self):
        text = ('<mission><!-- <mwp home-x="-58.5" home-y="-34.5"></mwp> -->'
                + wp(1, -34.60) + wp(2, -34.61, 165) + "</mission>")
        self.assertIsNone(analysis.mission_home(text))


if __name__ == "__main__":
    unittest.main()
