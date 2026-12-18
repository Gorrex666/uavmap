"""End-to-end checks for mission interpretation and the offline data used by the page."""
import libpath  # noqa: F401  (lib/ on the path)
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

try:
    import numpy as np
    import shapely  # noqa: F401
except ImportError:
    raise unittest.SkipTest("numpy and shapely needed")

import analysis as a
import app
import areas
import build_city
import city
import los_settings
import mission_edit as editor
import mission_io as mio


def wp(n, lat, lon, flag=0, p3=1, alt=60):
    return (f'<missionitem no="{n}" action="WAYPOINT" lat="{lat}" lon="{lon}" alt="{alt}" '
            f'parameter3="{p3}" flag="{flag}"/>')


A, B, C = wp(1, 10, 20), wp(2, 10.001, 20), wp(3, 10.001, 20.001)
LAST = wp(2, 10.002, 20, 165)


def mission(*items):
    return "<mission>" + "".join(items) + "</mission>"


class MissionAndTerrainTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        for ctx in (patch.object(areas, "DIR", self.d / "areas"), patch.object(areas, "_metas", None),
                    patch.dict(areas._cache, clear=True), patch.object(a, "CITY", None),
                    patch.object(los_settings, "get", lambda: los_settings.parse(""))):
            ctx.start()
            self.addCleanup(ctx.stop)
        a.set_preset("AUTO")

    def test_altitude_overrides_round_trip_under_all_output_modes(self):
        for override, p3, raw, expected in (("rel", 5, 70, 110), ("asl", 4, 110, 110),
                                           ("auto", 5, 70, 70), ("auto", 4, 70, 110)):
            for output in ("keep", "relative", "asl"):
                with self.subTest(override=override, output=output, p3=p3):
                    text = mission(wp(1, 10, 20, p3=p3), LAST, wp(1, 11, 20, p3=0), LAST)
                    changed = editor.edit(dict(mission=text, op="alt", index=0, alt=raw, alt_mode=override))
                    result = editor.export(dict(mission=changed["mission"], home_ground=40, alt_mode=override), output)
                    self.assertFalse(result["problems"])
                    def asl(it):
                        return it["alt"] + (0 if it["p3"] & 1 else 40)
                    one, two = mio.segments(mio.parse(result["mission"]))
                    self.assertEqual(asl(one[0]), expected)
                    self.assertEqual(one[0]["p3"] & 4, 4)
                    self.assertEqual(asl(one[1]), 100 if override == "rel" else 60)
                    self.assertEqual(asl(two[0]), 100)  # other segment uses its own flags

    def test_xml_extensions_survive_edit_and_export(self):
        xml = mission(A, B.replace("action=", 'label="B > A" action='), wp(3, 10.002, 20, 165))
        xml = xml.replace("<mission>", '<mission xmlns:e="urn:demo" e:key="x">')
        self.assertEqual(len(a.parse_mission(xml)), 3)
        edit = editor.edit(dict(mission=xml, op="alt", index=1, alt=75))
        saved = editor.export(edit, "asl")["mission"]
        self.assertEqual([w["alt"] for w in a.parse_mission(saved)], [60, 75, 60])
        self.assertEqual(ET.fromstring(saved).get("{urn:demo}key"), "x")
        self.assertEqual(ET.fromstring(saved).findall("missionitem")[1].get("label"), "B > A")

    def test_jump_is_checked_in_order_without_duplicating_editable_items(self):
        jump = '<missionitem no="4" action="JUMP" parameter1="1" parameter2="1" flag="165"/>'
        text = mission(A, B, C, jump)
        res = a.analyze(text, fake=True)
        self.assertEqual([w["wp_index"] for w in res["wps"]], [0, 1, 2, 0, 1, 2])
        self.assertEqual(len(res["edit_wps"]), 3)
        self.assertTrue(any(p["leg"] == 2 and 0 < p["t"] < 1 for p in res["pts"]))
        edited = editor.edit(dict(mission=text, op="alt", index=2, alt=99))
        self.assertEqual(len(edited["wps"]), 3)
        self.assertEqual([w["alt"] for w in a.parse_mission(edited["mission"])], [60, 60, 99] * 2)
        forever = text.replace('parameter2="1"', 'parameter2="-1"')
        self.assertEqual(len(a.parse_mission(forever)), 6)
        with self.assertRaisesRegex(ValueError, "JUMP"):
            a.parse_mission(text.replace('parameter1="1"', 'parameter1="50"'))
        with self.assertRaisesRegex(ValueError, "too long"):
            a.parse_mission(text.replace('parameter2="1"', 'parameter2="32767"'))

    def test_date_line_never_projects_through_greenwich(self):
        text = mission(wp(1, 10, 179.999), wp(2, 10, -179.999, 165))
        wps = a.parse_mission(text)
        pts, total = a.sample_route(wps)
        self.assertLess(total, 220)
        self.assertTrue(all(abs(p["lon"]) > 179.99 for p in pts))
        self.assertLess(a.ray_geom(*wps)["D"], 220)
        self.assertLess(a.ray_lengths(wps[0], pts).max(), 220)
        for check in (a.analyze, a.estimate, a.line_of_sight):
            with self.assertRaisesRegex(ValueError, "date line"):
                check(text)

    def test_offline_area_retains_high_terrain_and_flags_legacy_clipping(self):
        box = (19.995, 9.995, 20.005, 10.005)
        x, y, dx, dy, w, h = areas.ob_grid(box)
        gx, gy, ds, gw, gh = areas.g_grid(box)
        g = np.full((gh, gw), 3500, np.float32)

        def save(heights):
            return areas.save(box, "plateau", heights, g, (x, y, dx, dy), (gx, gy, ds), a.GROUND)

        save(np.full((h, w), 35000, np.int32))
        text = mission(wp(1, 10, 20, alt=3400), wp(2, 10.001, 20, 165, alt=3400))
        res = a.analyze(text)
        self.assertTrue(all(p["ob"] == 3500 for p in res["pts"]))
        legacy = areas.load(save(np.full((h, w), 32767, np.int16)))
        with self.assertRaisesRegex(ValueError, "Download"):
            legacy.ob_at(np.array([20.]), np.array([10.]))

    def test_large_grid_falls_back_before_meshgrid(self):
        wps = [dict(lat=-31.4, lon=-64.2), dict(lat=-31.401, lon=-64.2)]
        pts, total = a.sample_route(wps)
        with patch.object(a, "CITY", SimpleNamespace(ground=True)), patch.object(np, "meshgrid", side_effect=AssertionError):
            rays, info = a.make_rays(dict(lat=-34.6, lon=-58.4), pts, total, 30, np.full(len(pts), 60.))
        self.assertTrue(info["grid_limited"])
        self.assertFalse(info["adaptive"])
        self.assertEqual((rays[0], rays[-1]), (0, len(pts) - 1))

    def test_equal_sources_are_encoded_once_but_different_sources_stay_distinct(self):
        g = np.arange(a.n_bins(1000), dtype=float)
        ends = dict(lat=0, lon=0), np.zeros(1), np.zeros(1), [1000]
        with patch.object(a, "CITY", None):
            same = a.build_profiles_many(*ends, [None], g, g + 2)
            other = a.build_profiles_many(*ends, [None], g, g - 1)
        self.assertEqual([len(h) for h in same.h], [len(g), 0, 0])
        self.assertEqual([len(h) for h in other.h], [len(g), 0, len(g)])   # "max" is the ground here

    def test_old_analysis_cannot_change_the_recorded_selection(self):
        with patch.object(app, "current", None), patch.object(app, "selection_id", None):
            a_request = app.begin_selection()
            b_request = app.begin_selection()
            app.finish_selection(b_request, {"text": "B", "mission": 2})
            app.finish_selection(a_request, {"text": "A", "mission": 1})
            self.assertEqual(app.current, {"text": "B", "mission": 2})

    def test_saved_replies_are_local_during_an_interleaving(self):
        replies = {}
        for key in ("A", "B"):
            (self.d / key).write_text(json.dumps({"name": key}))

        def handler(key):
            return SimpleNamespace(path="/api/mission/" + key, local=lambda: True,
                                   reply=lambda data: replies.update({key: data["name"]}))

        def overlap(key, **kwargs):
            if key == "A":
                app.Handler.do_GET(handler("B"))

        with patch.object(app, "current"), patch.object(app, "saved_file", side_effect=lambda key, **kw: self.d / key), \
                patch.object(app, "linked_los", side_effect=overlap):
            app.Handler.do_GET(handler("A"))
        self.assertEqual(replies, {"A": "A", "B": "B"})

    def test_database_swap_keeps_previous_database_on_lock_or_failed_reopen(self):
        out, part, backup = (self.d / name for name in ("city", "city.part", "city.bak"))
        replace = os.replace
        for stage in ("lock", "reopen", "ok"):
            with self.subTest(stage=stage):
                out.write_bytes(b"old")
                part.write_bytes(b"new")
                backup.write_bytes(b"earlier")

                def busy(src, target):
                    if src == part and stage == "lock":
                        raise PermissionError("busy")
                    replace(src, target)

                def opened(path):
                    if path == out and stage == "reopen" and path.read_bytes() == b"new":
                        raise ValueError("database error")
                    return SimpleNamespace(source=path.read_bytes(), close=lambda: None)

                with patch.object(build_city, "OUT", out), patch.object(city, "City", side_effect=opened), \
                        patch.object(app, "stop_pools"), patch.object(app, "start_city"), \
                        patch.object(app.time, "sleep"), patch.object(os, "replace", side_effect=busy), \
                        patch.object(a, "CITY", opened(out)):
                    if stage == "ok":
                        app.swap_city(part)
                    else:
                        with self.assertRaises((OSError, ValueError)):
                            app.swap_city(part)
                    self.assertEqual(out.read_bytes(), b"new" if stage == "ok" else b"old")
                    self.assertEqual(a.CITY.source, out.read_bytes())
                    self.assertEqual(backup.read_bytes(), b"old" if stage == "ok" else b"earlier")
                    self.assertFalse(list(self.d.glob("*.rollback")))
