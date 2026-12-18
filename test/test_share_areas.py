"""share_areas.py: areas with their outlines from one uavmap to another, and files that are damaged or not ours."""
import libpath  # noqa: F401  (lib/ on the path)
import ast
import contextlib
import io
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
    from PIL import Image  # noqa: F401
    import shapely  # noqa: F401
except ImportError:   # the app's own libraries (the .venv): skip without them
    raise unittest.SkipTest("numpy, pillow and shapely needed")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_outlines  # noqa: E402
from test_outlines import square  # noqa: E402

import areas  # noqa: E402
import outlines  # noqa: E402
import share_areas  # noqa: E402

AT = (-58.45, -34.59)


class Share(test_outlines.OutlineTest):
    for _name in [n for n in dir(test_outlines.OutlineTest) if n.startswith("test_")]:
        locals()[_name] = None   # they run in their own file
    del _name

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory(prefix="uavmap test ")   # with spaces, as on many computers
        self.addCleanup(folder.cleanup)
        self.addCleanup(lambda: [outlines.forget(a) for a in list(outlines._open)])
        self.out, self.other = Path(folder.name), Path(folder.name) / "other computer"
        self.other.mkdir()
        self.here = areas.DIR.parent
        self.file = self.out / "areas.zip"

    def run_it(self, *args, code=0):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            got = share_areas.main([str(a) for a in args])
        self.assertEqual(got, code, said.getvalue())
        return said.getvalue()

    def export(self, *more):
        return self.run_it("export", self.file, "--data", self.here, *more)

    def bring(self, code=0, file=None, data=None):
        return self.run_it("import", file or self.file, "--data", data or self.other, code=code)

    @contextlib.contextmanager
    def app_there(self):
        """The app on the other computer."""
        for a in list(outlines._open):
            outlines.forget(a)
        with patch.object(areas, "DIR", self.other / "areas"), patch.object(areas, "_metas", None), patch.dict(areas._cache, clear=True):
            yield
            for a in list(outlines._open):
                outlines.forget(a)

    def two(self):
        a = self.area([(*AT, 30, 30.0)])
        self.put(a, [square(*AT, 30), square(-58.44, -34.585, 20)])
        return a, self.area([(*AT, 30, 55.0)])

    def change(self, do):
        """The exported file with do({name: bytes}) done to it."""
        with zipfile.ZipFile(self.file) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        do(parts)
        with zipfile.ZipFile(self.file, "w") as z:
            for n, data in parts.items():
                z.writestr(n, data)

    def left(self):
        return sorted(p.name for p in (self.other / "areas").glob("*")) if (self.other / "areas").is_dir() else []

    # ------------------------------------------------------------
    def test_everything_arrives_and_works_there(self):
        a, b = self.two()
        want = {m["id"]: m for m in areas.metas()}
        roof, tile = outlines.roof_at(*AT), outlines.tile(16, 22121, 39468)
        said = self.export()                    # the app is open and has the outlines open
        self.assertIn("2 areas", said)
        self.assertEqual([p.name for p in self.out.glob("*.part")], [])
        self.assertIn("2 outlines", self.run_it("list", self.file))
        self.assertIn("Added", self.bring())
        with self.app_there():
            got = {m["id"]: m for m in areas.metas()}
            self.assertEqual(set(got), {a, b})
            for k in (a, b):
                self.assertEqual({n: v for n, v in got[k].items() if not n.startswith("outlines_")},
                                 {n: v for n, v in want[k].items() if not n.startswith("outlines_")})
            for k, top in ((a, 30), (b, 55)):
                self.assertEqual(areas.load(k).ob_at(*map(np.atleast_1d, AT))[0], top)
            self.assertNotIn("outlines", got[b])             # it had none: the app offers them
            self.assertEqual((outlines.roof_at(*AT), outlines.tile(16, 22121, 39468)), (roof, tile))
        self.assertEqual([n for n in self.left() if "tmp" in n], [])
        before = {p.name: p.read_bytes() for p in (self.other / "areas").iterdir()}
        self.assertEqual(self.bring().count("Already here"), 2)          # a second time changes nothing
        self.assertEqual({p.name: p.read_bytes() for p in (self.other / "areas").iterdir()}, before)

    def test_an_open_app_sees_it_without_a_restart(self):
        self.two()
        self.export()
        (self.other / "areas").mkdir()
        with self.app_there():
            self.assertEqual((areas.metas(), outlines.stamp()), ([], None))
            self.bring()
            self.assertEqual(len(areas.metas()), 2)
            self.assertIsNotNone(outlines.stamp())

    def test_only_one_by_name_number_or_id(self):
        a, b = self.two()                                   # newest first: b is 1, a is 2
        meta = json.loads((areas.DIR / f"{a}.json").read_text())
        areas.update(a, **{**meta, "name": "Zárate norte"})
        for want, ids in ((("ZÁRATE norte",), [a]), (("1",), [b]), ((a,), [a]), (("2", a, "1"), [a, b])):
            self.file.unlink(missing_ok=True)
            self.export(*[x for w in want for x in ("--area", w)])
            with zipfile.ZipFile(self.file) as z:
                self.assertEqual([m["id"] for m in share_areas.contents(z)], ids)
        self.assertIn("no area \"Paris\"", self.run_it("export", self.file, "--data", self.here, "--area", "Paris", code=1))

    def test_an_area_there_without_outlines_gets_them(self):
        a, _ = self.two()
        (self.other / "areas").mkdir()
        shutil.copy(areas.DIR / f"{a}.npz", self.other / "areas")
        mine = json.loads((areas.DIR / f"{a}.json").read_text())
        mine = {k: v for k, v in mine.items() if not k.startswith("outlines")} | {"name": "my name"}
        (self.other / "areas" / f"{a}.json").write_text(json.dumps(mine))
        self.export()
        self.assertIn("Outlines added: my name", self.bring())
        with self.app_there():
            m = next(m for m in areas.metas() if m["id"] == a)
            self.assertEqual((m["name"], m["outlines"], outlines.roof_at(*AT)), ("my name", 2, 30))

    def test_a_map_square_is_kept_while_it_is_exported(self):
        """The app writes into the outlines' file while it draws: the copy must be whole."""
        a, _ = self.two()
        real, hold = share_areas.copy, []

        def copy(src, dst, tell):
            if not hold and str(getattr(src, "name", "")).endswith(".sqlite"):
                hold.append(1)
                db = sqlite3.connect(outlines.path(a), timeout=0.1)
                try:
                    with self.assertRaises(sqlite3.OperationalError), db:   # waits: the file is being read
                        db.execute("CREATE TABLE low9(z)")
                finally:
                    db.close()
            real(src, dst, tell)
        with patch.object(share_areas, "copy", copy):
            self.export()
        self.assertEqual(hold, [1])
        self.bring()

    # ------------------------------------------------------------ files that are not right
    def test_a_damaged_area_is_left_out_and_the_others_come(self):
        a, b = self.two()
        self.export()

        def spoil(parts):
            parts[f"{b}.npz"] = parts[f"{b}.npz"][:200]
        self.change(spoil)
        said = self.bring(code=1)
        self.assertIn("Left out", said)
        self.assertEqual(self.left(), sorted([f"{a}.json", f"{a}.npz", f"{a}.outlines.sqlite"]))

    def test_a_file_cut_off_on_the_way(self):
        self.two()
        self.export()
        self.file.write_bytes(self.file.read_bytes()[:-3000])
        self.assertIn("damaged or not complete", self.bring(code=1))
        data = bytearray()
        self.file.unlink()
        self.export()
        data += self.file.read_bytes()
        with zipfile.ZipFile(self.file) as z:
            at = next(i for i in z.infolist() if i.filename.endswith(".npz")).header_offset
        data[at + 300:at + 340] = bytes(255 - v for v in data[at + 300:at + 340])                 # a bad sector of the USB stick
        self.file.write_bytes(data)
        self.assertIn("copy the file again", self.bring(code=1))
        self.assertEqual([n for n in self.left() if "tmp" in n], [])

    def test_outlines_with_something_else_inside_are_refused(self):
        a, _ = self.two()
        self.export("--area", a)
        spoilt = self.out / "x.sqlite"
        for sql in ("CREATE VIEW low1 AS SELECT 1", "CREATE TRIGGER meta AFTER INSERT ON b BEGIN DELETE FROM meta; END",
                    "CREATE TABLE other(a)", "CREATE VIRTUAL TABLE low2 USING rtree(id, a, b)", "DROP TABLE meta", "DROP TABLE b"):
            shutil.copy(outlines.path(a), spoilt)
            db = sqlite3.connect(spoilt)
            db.execute(sql)
            db.commit()
            db.close()
            with self.assertRaisesRegex(share_areas.Problem, "damaged"):
                share_areas.check_outlines(spoilt)
        self.change(lambda parts: parts.update({f"{a}.outlines.sqlite": spoilt.read_bytes()}))
        self.assertIn("outlines are damaged", self.bring(code=1))
        self.assertEqual(self.left(), [])

    def test_descriptions_from_strangers(self):
        a, _ = self.two()
        self.export("--area", a)
        good = json.loads((areas.DIR / f"{a}.json").read_text())
        for wrong in ({"id": "../../../config"}, {"id": "ABCDEF012345"}, {"id": None}, {"bbox": [1, 2, 3]}, {"bbox": [0, 0, float("nan"), 1]},
                      {"bbox": ["a"] * 4}, {"ob_grid": None}, {"ground": "<img>"}, {"ob_grid": [0, 0, 0, 1]}):
            self.change(lambda parts: parts.update({share_areas.LIST: json.dumps({"format": 1, "areas": [{**good, **wrong}]}).encode()}))
            self.assertIn("not a file with uavmap areas", self.bring(code=1), wrong)
            self.assertEqual(self.left(), [])
        html = {"km2": "<img src=x>", "mb": "<b>", "name": "<b>\n\x07 x" + "y" * 99, "created": "<i>2026-12-16 10:00", "more": {"a": 1}, "new_number": 5}
        self.change(lambda parts: parts.update({share_areas.LIST: json.dumps({"format": 1, "areas": [{**good, **html}]}).encode()}))
        self.bring()
        m = json.loads((self.other / "areas" / f"{a}.json").read_text())
        self.assertEqual((m["km2"], m["mb"], m["created"], m["new_number"], len(m["name"])), (0, 0, "2026-12-16 10:00", 5, 60))
        self.assertNotIn("more", m)
        self.assertNotIn("\n", m["name"])

    def test_other_files(self):
        self.two()
        (self.out / "notes.zip").write_bytes(b"not a zip")
        self.assertIn("damaged", self.bring(code=1, file=self.out / "notes.zip"))
        with zipfile.ZipFile(self.out / "tejido.zip", "w") as z:
            z.writestr("tejido.shp", b"x")
        self.assertIn("not a file with uavmap areas", self.bring(code=1, file=self.out / "tejido.zip"))
        self.assertFalse(share_areas.is_export(self.out / "tejido.zip"))
        self.assertIn("There is no file", self.bring(code=1, file=self.out / "nothing.zip"))
        self.export()
        self.assertTrue(share_areas.is_export(self.file))
        self.change(lambda parts: parts.update({share_areas.LIST: b'{"format": 2, "areas": []}'}))
        self.assertIn("newer uavmap", self.bring(code=1))
        self.assertIn("No downloaded areas", self.run_it("export", "--data", self.other, code=1))

    def test_no_space_left(self):
        self.two()
        self.export()
        full = shutil._ntuple_diskusage(10, 10, 0)
        with patch.object(share_areas.shutil, "disk_usage", lambda p: full):
            self.assertIn("Not enough", self.bring(code=1))
            self.assertIn("Not enough", self.run_it("export", self.out / "b.zip", "--data", self.here, code=1))
        self.assertEqual([self.left(), [p.name for p in self.out.glob("b.zip*")]], [[], []])

    # ------------------------------------------------------------ the script itself
    def test_where_the_file_goes(self):
        self.assertEqual(share_areas.place(self.out).parent, self.out)
        first = share_areas.place(self.out)
        first.write_bytes(b"")
        self.assertEqual(share_areas.place(self.out).name, first.stem + "-2.zip")
        self.assertEqual(share_areas.place(self.out / "mine"), self.out / "mine.zip")
        with self.assertRaises(share_areas.Problem):
            share_areas.place(self.out / "no" / "x.zip")

    def test_a_file_dragged_onto_the_window(self):
        with patch.object(share_areas.os, "name", "posix"):
            self.assertEqual([share_areas.dropped(t) for t in ("'/a b/c.zip' ", "/a\\ b/c.zip", '"/a b/c.zip"')], ["/a b/c.zip"] * 3)
        with patch.object(share_areas.os, "name", "nt"):
            self.assertEqual([share_areas.dropped(t) for t in ('"C:\\a b\\c.zip"', "C:\\a\\c.zip")], ["C:\\a b\\c.zip", "C:\\a\\c.zip"])

    def test_the_menu(self):
        self.two()
        with patch("builtins.input", side_effect=["e", "2"]), patch.object(share_areas, "place", lambda t: self.file), \
                contextlib.redirect_stdout(io.StringIO()):
            share_areas.menu(self.here)
        with patch("builtins.input", side_effect=["I", f'"{self.file}"']), contextlib.redirect_stdout(io.StringIO()):
            share_areas.menu(self.other)
        self.assertEqual(len(self.left()), 3)

    def test_alone_with_nothing_but_python(self):
        """Copied to another computer by itself, without numpy; and nothing that Python 3.8 does not know."""
        self.two()
        self.export()
        alone = self.out / "alone"
        alone.mkdir()
        source = Path(share_areas.__file__)
        shutil.copy(source, alone)
        ast.parse(source.read_text(encoding="utf-8"), feature_version=(3, 8))
        got = subprocess.run([sys.executable, "-I", "-S", str(alone / source.name), "import", str(self.file), "--data", str(self.other)],
                             capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual((got.returncode, got.stderr), (0, b""), got.stdout)
        self.assertEqual(len([n for n in self.left() if n.endswith(".json")]), 2)

    def test_the_data_folder(self):
        home = self.out / "home"
        (home / "uavmap" / "areas").mkdir(parents=True)
        local = self.out / "Local"
        (local / "uavmap" / "areas").mkdir(parents=True)
        with patch.dict(share_areas.os.environ, {"LOCALAPPDATA": str(local)}), patch.object(share_areas.Path, "home", lambda: home):
            share_areas.os.environ.pop("UAVMAP_DATA", None)
            self.assertEqual(share_areas.data_folder(), Path(share_areas.__file__).resolve().parents[1])     # the app (it is in lib/)
            with patch.object(share_areas, "__file__", str(self.out / "share_areas.py")):
                self.assertEqual(share_areas.data_folder(), (local if share_areas.os.name == "nt" else home) / "uavmap")
                with patch.object(sys, "frozen", True, create=True):
                    self.assertEqual(share_areas.data_folder(), local / "uavmap")
                with patch.dict(share_areas.os.environ, {"UAVMAP_DATA": str(self.other)}):
                    self.assertEqual(share_areas.data_folder(), self.other)


if __name__ == "__main__":
    unittest.main()
