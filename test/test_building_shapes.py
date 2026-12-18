"""One building out of its roof parts (city.building_shapes(), /api/building_shapes): the marks of the radio
obstacle list that stand on one tower are one obstacle. Only for showing: no check uses it."""
import libpath  # noqa: F401  (lib/ on the path)
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import numpy as np
    import shapely
    from PIL import Image  # noqa: F401
except ImportError:
    raise unittest.SkipTest("numpy, shapely and pillow needed")

import tempfile

import city
from test_roof_label import box, ll, make

GROUND = 10.0


class BuildingShapes(unittest.TestCase):
    def city(self, buildings):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "city.sqlite"
        make(path, buildings)
        c = city.City(path)
        self.addCleanup(c.close)
        lon0, lat1 = ll(-2000, 2000)
        c.ground = city.Ground(np.full((400, 400), GROUND, np.float32), lon0, lat1, 0.0001)
        return c

    def ask(self, c, *marks):   # (x, y, roof above ground)
        return city.building_shapes(c, [(*ll(x, y)[::-1], h + GROUND) for x, y, h in marks])

    # a tower of three parts, 46 m long: marks on both ends were two obstacles (over 30 m apart)
    TOWER = [(90, box(0, 0, 10, 20)), (70, box(-14, 0, 18, 20)), (60, box(14, 0, 18, 20))]

    def test_one_tower_is_one_building(self):
        r = self.ask(self.city(self.TOWER), (-22, 0, 70), (22, 5, 60), (0, 0, 90))
        self.assertEqual(len(r["shapes"]), 1)
        self.assertEqual([p[1] for p in r["points"]], [0, 0, 0])
        self.assertEqual(r["shapes"][0]["parts"], [1, 2, 3])
        self.assertEqual(r["shapes"][0]["top"], 1)
        local = city.Local(*ll(0, 0)[::-1])
        (ring,) = r["shapes"][0]["outline"]   # joined: one outline of the three
        self.assertAlmostEqual(shapely.Polygon([local.xy(b, a) for a, b in ring]).area, 46 * 20, delta=15)
        self.assertLess(np.hypot(*local.xy(*r["shapes"][0]["at"][::-1])), 1)

    def test_low_house_against_a_tower_is_its_own(self):
        c = self.city([*self.TOWER, (20, box(33, 0, 20, 20))])   # touches the 60 m part
        r = self.ask(c, (0, 0, 90), (40, 0, 20))
        self.assertEqual([s["parts"] for s in r["shapes"]], [[1, 2, 3], [4]])

    def test_across_the_street(self):
        c = self.city([(60, box(0, 0, 20, 20)), (60, box(30, 0, 20, 20))])
        r = self.ask(c, (0, 0, 60), (30, 0, 60))
        self.assertEqual([s["parts"] for s in r["shapes"]], [[1], [2]])

    def test_a_closed_block_is_not_one_building(self):
        row = [(30 + k % 3, box(10 * k, 0, 10, 12)) for k in range(30)]   # 300 m, wall to wall
        r = self.ask(self.city(row), *[(10 * k, 0, 30 + k % 3) for k in range(30)])
        for s in r["shapes"]:
            self.assertLessEqual(len(s["parts"]), 8)
        for k, p in enumerate(r["points"]):
            self.assertIn(p[0], r["shapes"][p[1]]["parts"])

    def test_mark_beside_the_building_and_nothing_there(self):
        c = self.city([*self.TOWER, (5, box(0, 30, 10, 10))])
        r = self.ask(c, (0, 24, 90), (0, 200, 90), (0, 34, 95))
        self.assertEqual(r["points"][0], [1, 0])   # 14 m off: the ray takes buildings up to 15 m beside it
        self.assertIsNone(r["points"][1])
        self.assertIsNone(r["points"][2])   # a 5 m shed does not explain a 95 m roof

    def test_pole_thinner_than_the_drawing(self):
        r = self.ask(self.city([(40, box(0, 0, 0.1, 0.1))]), (0, 0, 40))
        self.assertTrue(r["shapes"][0]["outline"][0])


if __name__ == "__main__":
    unittest.main()
