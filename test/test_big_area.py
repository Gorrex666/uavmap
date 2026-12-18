"""Large downloaded areas (0.592): heights read from the disk, a download that goes on after a stop, mountains in
2 bytes, damaged files, and the largest area in a program with the 2 GB of addresses of 32-bit Windows."""
import libpath  # noqa: F401  (lib/ on the path)
import gc
import json
import math
import os
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    import shapely  # noqa: F401
    from PIL import Image  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy, shapely and pillow needed")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_areas  # noqa: E402

import analysis  # noqa: E402
import areas  # noqa: E402
import outlines  # noqa: E402

BOX = (-58.44, -34.58, -58.43, -34.57)


class Big(test_areas.AreaTest):
    for _name in [n for n in dir(test_areas.AreaTest) if n.startswith("test_")]:
        locals()[_name] = None   # they run in their own file
    del _name

    def setUp(self):
        super().setUp()
        for p in (patch.object(areas, "TILE", 70), patch.object(areas.Unfinished, "MADE_BY", "test"),
                  patch.object(outlines, "download", lambda *a, **k: 0), patch.object(outlines, "warm"),
                  patch.object(outlines, "files_sooner", lambda *a: False), patch("ob_files.Files"),
                  patch.object(analysis, "ee_parallel", lambda: 2)):
            p.start()
            self.addCleanup(p.stop)

    def wait(self):
        for _ in range(1500):
            if areas.job()["state"] != "running":
                return areas.job()
            time.sleep(0.01)
        self.fail("still running")

    def stopped_after(self, n, box=BOX):
        """A download that is stopped at its n-th request. (what was asked for, the job)"""
        with test_areas.google(lambda k: areas.cancel() if k == n else None) as asked:
            areas.start(box, "half")
            return asked, self.wait()

    # ------------------------------------------------------------ stop and go on
    def test_stop_keeps_what_came_and_goes_on_from_there(self):
        total = areas.estimate(BOX)["requests"]
        asked, j = self.stopped_after(3)
        self.assertEqual((j["state"], j["id"] is not None), ("idle", True))
        self.assertRegex(j["note"], r"^\d+ % is here and kept")
        had = len(asked)
        self.assertTrue(3 <= had < total)
        u, = areas.unfinished()
        self.assertEqual((u["name"], u["done"], u["total"], u["bbox"]), ("half", had, total, list(BOX)))
        self.assertEqual(areas.metas(), [])
        areas.tidy()                                          # the app starts again
        with test_areas.google() as more:
            areas.resume(u["id"])
            self.assertEqual(self.wait()["state"], "done")
        self.assertEqual(len(more), total - had)
        self.assertEqual(set(asked) & set(more), set())       # nothing a second time
        self.assertEqual(([m["id"] for m in areas.metas()], areas.unfinished()), ([u["id"]], []))
        self.check_grid(areas.load(u["id"]))
        self.assertEqual([p.name for p in areas.DIR.glob("*.tmp*")], [])

    def test_the_same_box_again_goes_on_too(self):
        asked, _ = self.stopped_after(3)
        with test_areas.google() as more:
            areas.start(BOX, "another name")
            self.wait()
        self.assertEqual(len(asked) + len(more), areas.estimate(BOX)["requests"])
        self.assertEqual([m["name"] for m in areas.metas()], ["half"])
        with test_areas.google() as again:                    # it is complete: a new one
            areas.start(BOX, "new")
            self.wait()
        self.assertEqual((len(again), len(areas.metas())), (len(asked) + len(more), 2))

    def test_an_error_keeps_what_came(self):
        def broken(n):
            if n > 4:
                raise OSError("no internet")
        with test_areas.google(broken):
            areas.start(BOX, "x")
            j = self.wait()
        self.assertEqual((j["state"], j["error"]), ("error", "no internet"))
        self.assertIn("kept", j["note"])
        self.assertEqual(len(areas.unfinished()), 1)

    def test_nothing_came_nothing_stays(self):
        def broken(n):
            raise OSError("no internet")
        with test_areas.google(broken):
            areas.start(BOX, "x")
            self.assertIsNone(self.wait()["note"])
        self.assertEqual(list(areas.DIR.iterdir()), [])

    def test_unfinished_ones_can_be_removed_and_never_mixed(self):
        self.stopped_after(3)
        u, = areas.unfinished()
        with patch.object(analysis, "GROUND", "copernicus"), self.assertRaisesRegex(ValueError, "--ground fabdem"):
            areas.resume(u["id"])                             # never two ground models in one area
        with patch.object(areas.Unfinished, "MADE_BY", "another way"):
            self.assertEqual(areas.unfinished()[0]["done"], 0)
        for wrong in ("../../x", "0" * 12):
            with self.assertRaisesRegex(ValueError, "unknown area"):
                areas.resume(wrong)
        areas.remove(u["id"])
        self.assertEqual((areas.unfinished(), list(areas.DIR.iterdir())), ([], []))

    def test_closed_at_the_very_end(self):
        """The area is complete, only its pieces were not removed yet."""
        aid = test_areas.make_area()
        areas.Unfinished(aid, BOX, "x", "fabdem").close()
        (areas.DIR / f"{'a' * 12}.heights.tmp").write_bytes(b"not a database")
        self.assertEqual(areas.unfinished(), [])
        areas.tidy()
        self.assertFalse(areas.unfinished_file(aid).exists())
        self.assertEqual(len(areas.metas()), 1)

    def test_not_removed_while_it_comes_in(self):
        go, seen = threading.Event(), []
        with test_areas.google(lambda n: go.wait(5)):
            areas.start(BOX, "x")
            area_id = areas.job()["id"]
            self.assertEqual(areas.unfinished(), [])          # the job's own line shows it
            for f, args in ((areas.remove, (area_id,)), (areas.start, (BOX, "y"))):
                with self.assertRaises(ValueError) as e:
                    f(*args)
                seen.append(str(e.exception))
            go.set()
            self.assertEqual(self.wait()["state"], "done")
        self.assertEqual(len(areas.metas()), 1, seen)

    def test_no_space(self):
        with patch.object(areas.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 10, 0)), \
                self.assertRaisesRegex(ValueError, "not enough disk space"):
            areas.start(BOX, "x")
        self.assertNotEqual(areas.job()["state"], "running")

    def test_the_largest_box(self):
        half = 35.3 / 111.32 / math.cos(math.radians(34.6)), 35.3 / 110.574
        e = areas.estimate((-58.4 - half[0], -34.6 - half[1], -58.4 + half[0], -34.6 + half[1]))
        self.assertTrue(4950 < e["km2"] < 5000)
        with self.assertRaisesRegex(ValueError, "the most is 5,000"):
            areas.estimate((-58.4 - half[0], -34.6 - half[1], -58.4 + half[0], -34.5 + half[1]))

    # ------------------------------------------------------------ the file
    def look(self, a):
        """What the checks read of an area, with and without the library."""
        rnd, out = np.random.default_rng(1), []
        lon, lat = rnd.uniform(-58.4402, -58.4298, 3000), rnd.uniform(-34.5802, -34.5698, 3000)
        h0 = {"lat": -34.575, "lon": -58.435}
        for off in ("", "1"):
            with patch.dict(os.environ, {"UAVMAP_NO_FAST": off}):
                D = np.hypot((lon[:200] - h0["lon"]) * areas.KX * math.cos(math.radians(h0["lat"])), (lat[:200] - h0["lat"]) * areas.KY)
                out.append([v.tolist() for v in (a.ob_at(lon, lat), a.g_at(lon, lat), *areas.los_bins(a, h0, lon[:200], lat[:200], D, 5, 15))])
        self.assertEqual(json.dumps(out[0]), json.dumps(out[1]))
        return json.dumps(out[0])

    def test_read_from_the_disk_and_the_same_as_an_old_packed_one(self):
        a = test_areas.make_area(BOX)
        new = areas.load(a)
        for grid in (new.ob, new.g):
            self.assertIsInstance(grid.base, np.memmap)       # not in memory
        want = self.look(new)
        with np.load(areas.DIR / f"{a}.npz") as z:            # every older version reads it
            ob, g = z["ob"], z["g"]
        self.assertTrue((ob == new.ob).all() and ob.dtype == np.int16)
        del new, grid
        areas._cache.clear()                                  # Windows cannot write over an open file
        gc.collect()
        np.savez_compressed(areas.DIR / f"{a}.npz", ob=ob, g=g)
        old = areas.load(a)
        self.assertNotIsInstance(old.ob.base, np.memmap)
        self.assertEqual(self.look(old), want)

    def test_mountains_fit_in_two_bytes_when_the_area_is_large(self):
        def peaks(lon, lat):
            return 12000 + (test_areas.pixel(lon, lat) - 1100) * 110   # 1,200 to 7,000 m
        found = {}
        for most in (areas.MAX_KM2, 1.5):
            with patch.object(areas, "MAX_KM2", most), test_areas.google(value=peaks):
                areas.start(BOX, "Andes")
                self.assertEqual(self.wait()["state"], "done")
            m = areas.metas()[0]
            a = areas.load(m["id"])
            found[most] = a.ob.dtype, bool(a.base), self.look(a), m["height_bits"]
            shape = outlines.Shapes(np.array([1], np.int32), np.array([4], np.int32), np.array(
                [(-584350000, -345750000), (-584345000, -345750000), (-584345000, -345745000), (-584350000, -345745000)], np.int32))
            made = []
            for off in ("", "1"):
                with patch.dict(os.environ, {"UAVMAP_NO_FAST": off}):
                    made.append(outlines.make(a, shape, (-180, -90, 180, 90)).height.tolist())
            found[most] += (made[0],)
            self.assertEqual(made[0], made[1])
            self.assertGreater(made[0][0], 10000)
        big, small = found.values()
        self.assertGreater(max(json.loads(big[2])[0]), 5500)
        self.assertEqual((big[:2], big[3]), ((np.dtype(np.int32), False), 32))
        self.assertEqual((small[:2], small[3]), ((np.dtype(np.int16), True), 16))
        self.assertEqual((big[2], big[4]), (small[2], small[4]))

    def test_no_data_stays_no_data_in_the_mountains(self):
        lon0, lat1, dlon, dlat, w, h = areas.ob_grid(BOX)
        ob = np.full((h, w), 60000, np.int32)
        ob[: h // 2] = areas.NODATA
        glon0, glat1, gstep, gw, gh = areas.g_grid(BOX)
        with patch.object(areas, "MAX_KM2", 1.5):
            a = areas.load(areas.save(BOX, "x", ob, np.zeros((gh, gw), np.float32), (lon0, lat1, dlon, dlat), (glon0, glat1, gstep), "fabdem"))
        self.assertTrue(a.base)
        got = a.ob_at(np.array([-58.435, -58.435]), np.array([-34.5701, -34.5799]))
        self.assertEqual(got.tolist(), [-math.inf, 6000.0])

    def test_a_damaged_file_gives_no_heights(self):
        a = test_areas.make_area(BOX)
        file = areas.DIR / f"{a}.npz"
        good = file.read_bytes()
        for spoil in (lambda d: d[:len(d) // 2] + bytes(4096) + d[len(d) // 2 + 4096:],   # a hole, as after a power cut
                      lambda d: d[:-5000], lambda d: bytes(len(d))):
            areas._cache.clear()
            gc.collect()
            file.write_bytes(spoil(good))
            os.utime(file, ns=(1, time.time_ns()))
            with self.assertRaisesRegex(ValueError, "damaged on the disk"):
                areas.load(a)
        file.write_bytes(good)
        os.utime(file, ns=(1, time.time_ns() + 10 ** 9))
        self.assertEqual(areas.load(a).ob.dtype, np.int16)

    def test_removed_while_a_check_reads_it(self):
        a = test_areas.make_area(BOX)
        held = areas.load(a)
        if os.name == "nt":                                   # Windows does not remove an open file
            with self.assertRaisesRegex(ValueError, "used by a check"):
                areas.remove(a)
            self.assertEqual(len(areas.metas()), 1)
            del held
        areas.remove(a)
        self.assertEqual((areas.metas(), list(areas.DIR.iterdir())), ([], []))

    def test_pieces_are_whole_after_a_power_cut(self):
        self.stopped_after(3)
        file = areas.unfinished_file(areas.unfinished()[0]["id"])
        db = sqlite3.connect(file)
        self.assertEqual(db.execute("PRAGMA quick_check").fetchone(), ("ok",))
        self.assertNotEqual(db.execute("PRAGMA synchronous").fetchone(), (0,))
        db.close()


SMALL_WORLD = """
import ctypes, mmap, os, struct, sys, time
sys.path.insert(0, {root!r})
import numpy as np
import ee, shapely, PIL.Image                       # what the app has loaded
import analysis, app, areas, city, outlines, rays
from pathlib import Path


def largest():
    "The largest piece of addresses that is free, MB."
    low, high = 1, 4096
    while high - low > 4:
        mid = (low + high) // 2
        try:
            mmap.mmap(-1, mid << 20, access=mmap.ACCESS_READ).close()
            low = mid
        except (OSError, MemoryError, ValueError, OverflowError):
            high = mid
    return low


before = largest()
areas.DIR = Path({folder!r})
ids = [m["id"] for m in areas.metas()]
m = areas.metas()[0]
w, s, e, n = m["bbox"]
h0 = dict(lon=(w + e) / 2, lat=(s + n) / 2)
t = np.linspace(0, 2 * np.pi, 400)
lon, lat = h0["lon"] + (e - w) * .49 * np.cos(t), h0["lat"] + (n - s) * .49 * np.sin(t)
D = np.hypot((lon - h0["lon"]) * areas.KX * np.cos(np.radians(h0["lat"])), (lat - h0["lat"]) * areas.KY)
t0 = time.time()
for area_id in ids + ids[:1]:                      # from one large area to the other and back
    a = areas.load(area_id)
    ob, g = areas.los_bins(a, h0, lon, lat, D, 5, 15)
    assert np.nanmax(ob) == 70.0 and np.nanmin(ob) == 7.0 and np.nanmax(g) == 4.0, (np.nanmin(ob), np.nanmax(ob))
    del a
print("OK", 8 * struct.calcsize("P"), "bit; free in one piece:", before, "MB, with the area open:", largest(), "MB;",
      round(m["km2"]), "km2", round(os.path.getsize(areas.DIR / (m["id"] + ".npz")) / 1e6), "MB", round(time.time() - t0, 1), "s")
"""


class TwoGigabytes(unittest.TestCase):
    """The limit, MAX_KM2: two areas of that size, one after the other, in a program with the addresses of 32-bit
    Windows. On 64-bit the same without that limit (a smaller one, to be quick)."""

    def program(self, folder):
        """Python as 32-bit Windows runs it: 2 GB of addresses, also where Windows itself is 64-bit and gives it 4."""
        if not (areas.BITS32 and os.name == "nt"):
            return [sys.executable], {}
        exe = bytearray(Path(sys.executable).read_bytes())
        at = struct.unpack_from("<I", exe, 0x3C)[0] + 22      # the characteristics in its header
        flags = struct.unpack_from("<H", exe, at)[0]
        struct.pack_into("<H", exe, at, flags & ~0x20)        # not "large address aware"
        small = Path(folder) / "python2gb.exe"
        small.write_bytes(exe)
        home = sys.base_prefix
        return [str(small)], {"PYTHONHOME": home, "PATH": home + os.pathsep + os.environ.get("PATH", "")}

    def test_the_largest_area_fits(self):
        km = math.sqrt(areas.MAX_KM2 if areas.BITS32 else 200) * 0.999
        dy, dx = km / 2 * 1000 / areas.KY, km / 2 * 1000 / (areas.KX * math.cos(math.radians(-34.6)))
        box = areas.check_bbox((-58.6 - dx, -34.6 - dy, -58.6 + dx, -34.6 + dy))
        *grid, w, h = areas.ob_grid(box)
        *ggrid, gw, gh = areas.g_grid(box)
        with tempfile.TemporaryDirectory(prefix="uavmap-test-", ignore_cleanup_errors=True) as folder:
            with patch.object(areas, "DIR", Path(folder) / "areas"), patch.object(areas, "_metas", None):
                def rows():
                    for r in range(0, h, 1000):
                        a = np.full((min(1000, h - r), w), 70, np.int32)
                        a[::50] = 700
                        yield a
                for name in ("one", "two"):
                    areas.write(os.urandom(6).hex(), box, name, (h, w), rows(), (70, 700, h * w), (gh, gw),
                                [np.full((gh, gw), 4, np.float32)], grid, ggrid, "fabdem")
            exe, env = self.program(folder)
            code = SMALL_WORLD.format(root=str(Path(areas.__file__).resolve().parent), folder=str(Path(folder) / "areas"))
            data = Path(folder) / "data"
            data.mkdir()
            got = subprocess.run([*exe, "-c", code], capture_output=True, text=True, env={**os.environ, **env, "UAVMAP_DATA": str(data)})
            self.assertEqual(got.returncode, 0, got.stdout[-1500:] + got.stderr[-3000:])
            print("\n" + got.stdout.strip().splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
