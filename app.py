#!/usr/bin/env python3
"""uavmap: mission check plus live telemetry straight from the radio
(USB or WiFi), no mwp needed.

  python3 app.py                                 # real obstacles, live telemetry
                                                 # (Earth Engine project: config.ini [earthengine])
  python3 app.py --fake-obstacles --demo         # try it with no accounts

Then open http://127.0.0.1:8766
"""
import argparse
import gzip
import hashlib
import os
import json
import math
import multiprocessing
import threading
import select
import shutil
import socket
import sqlite3
import sys
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

# the rest of the program is in lib/ (only this file stays at the top, to start it)
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))

import analysis
import app_window
import areas
import ee_setup
import fast
import los_profiles
import los_settings
import outlines
import route_file
import feed as mwp_feed   # shared live state + /latest and /stream
import radio_feed
import adsb_feed
from adsb_live import LiveFeed, sources
from adsb_diagnostics import diagnostics
import session_log
import trace_log
import video_feed
import window_app

from paths import APP, DATA, WINDOWS
from version import VERSION

CACHE = DATA / "missions"
# Route checks and lines of sight made while waypoints are edited (the page re-checks after each
# edit) are drafts: kept in missions/drafts/, only the newest KEEP_DRAFTS of them (each edit used to
# add a full copy, MBs each, for good). Opening one again as a mission moves it back to missions/.
DRAFTS = CACHE / "drafts"
KEEP_DRAFTS = 20
SHAPE_POINTS = 2000   # marks of the radio obstacle list in one question (the page asks in parts)
ADSB_FILES = {"/adsb.js": ("adsb.js", "application/javascript"), "/adsb.css": ("adsb.css", "text/css")}
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript"),
         "/leaflet.js": ("leaflet.js", "text/javascript"),
         "/leaflet.css": ("leaflet.css", "text/css"),
         "/uav.png": ("uav.png", "image/png"),
         "/favicon.ico": ("favicon.ico", "image/x-icon"),
         "/icon.svg": ("icons/uavmap-small.svg", "image/svg+xml"),
         "/icon-256.png": ("icons/uavmap-256.png", "image/png"),
         "/icon-window.png": ("icons/uavmap-window-256.png", "image/png"),
         "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),   # installs as an app
         "/panel": ("panel.html", "text/html; charset=utf-8"),
         "/video": ("video.html", "text/html; charset=utf-8"),   # the FPV video in its own window
         "/delay": ("delay.html", "text/html; charset=utf-8"),   # measures the video's whole delay with the camera
         "/delay.js": ("delay.js", "text/javascript"),
         "/panel.js": ("panel.js", "text/javascript"),
         "/panel.css": ("panel.css", "text/css"),
         "/images/layers.png": ("images/layers.png", "image/png"),
         "/images/layers-2x.png": ("images/layers-2x.png", "image/png")}
FILES.update(ADSB_FILES)
FILES["/adsb_icons.js"] = ("adsb_icons.js", "text/javascript")
FILES["/video_worker.js"] = ("video_worker.js", "text/javascript")
FILES["/video_settings.js"] = ("video_settings.js", "text/javascript")
args = None
live_adsb = None
TILES = None      # process pool drawing map tiles (keeps the server responsive)
PRE = None        # one low-priority process pre-drawing zoomed-out tiles
GROUND_FILE = None
files = threading.Lock()   # cache file writes (analyses themselves run in parallel)
RESULT_VERSION = 7   # bump when results gain new data, so old saved ones are recalculated
current = None   # most recently selected mission, shared by the demo and recorder
selection_lock = threading.Lock()
selection_id = None


def begin_selection():
    global selection_id
    with selection_lock:
        selection_id = object()
        return selection_id


def finish_selection(token, result):
    global current
    with selection_lock:
        if token is selection_id:
            current = result


LOS_IDLE = {"stage": None, "done": 0, "total": 0, "started": None, "stage_started": None, "owner": None}
los_progress = LOS_IDLE   # unscoped progress for older clients
# Line of sight per page (the page sends its id): a newer request from the same page stops the
# older one at its next progress step. While waypoints are edited the page asks again after each
# edit, and the old calculations used to run on to the end, all at once, for nothing.
los_latest = {}
los_numbers = iter(range(1, 1 << 62))
los_lock = threading.RLock()


def progress_for(page):
    with los_lock:
        state = dict(los_latest.get(page, LOS_IDLE) if page else los_progress)
    now = time.time()
    state["seconds"] = round(now - state["started"], 1) if state["stage"] else 0
    state["stage_seconds"] = round(now - state["stage_started"], 1) if state["stage"] else 0
    return state


@contextmanager
def los_job(page):
    global los_progress
    with los_lock:
        now = time.time()
        job = dict(LOS_IDLE, stage="starting", started=now, stage_started=now, owner=next(los_numbers))
        if page:
            los_latest[page] = job
        los_progress = job

    def note(stage, done, total):
        with los_lock:
            if page and los_latest.get(page) is not job:
                raise analysis.Stopped("a newer line of sight check from this page replaced this one")
            if stage != job["stage"]:
                job["stage_started"] = time.time()
            job.update(stage=stage, done=done, total=total)
    try:
        yield note
    finally:
        with los_lock:
            job["stage"] = None
            if page and los_latest.get(page) is job:
                del los_latest[page]


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64   # was 5: a browser that opens many connections at once had to ask again, 1 s later
    allow_reuse_address = not WINDOWS   # there it would let a second uavmap take the same address


class Handler(mwp_feed.Handler):
    disable_nagle_algorithm = True   # small pieces go out at once, not up to 40 ms later

    def log_error(self, text, *args):   # send_error(): into the session log, not the terminal
        self.failed(text % args)

    def failed(self, why):
        session_log.error(f"{self.command} {getattr(self, 'path', '').partition('?')[0][:120]}: {why}")

    def handle(self):
        try:
            super().handle()
        except ConnectionError:
            pass   # the browser cancelled a request (normal when panning the map, reloading or
                   # closing the page). ConnectionError also covers Windows' ConnectionAbortedError.

    def start(self, content_type, status=200):
        # No cross-origin header: only this page may read the app.
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def reply(self, obj, status=200):
        """No compression: the page is on this computer, packing took longer than sending."""
        if status >= 400 and isinstance(obj, dict) and not obj.get("stopped"):
            self.failed(f"{status} {str(obj.get('error'))[:400]}")
        if isinstance(obj, (LosFile, NewLos)):
            return self.reply_los(obj)
        if isinstance(obj, dict) and isinstance(obj.get("pts"), route_file.Points):
            return self.send(route_file.pack(obj), BINARY, status=status)
        text = obj if isinstance(obj, str) else json.dumps(obj, separators=(",", ":"))
        self.send([text.encode()], "application/json", status=status)

    def send(self, pieces, kind, coding=None, status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        if coding:
            self.send_header("Content-Encoding", coding)
        self.send_header("Content-Length", str(sum(len(p) for p in pieces)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        for p in pieces:
            self.wfile.write(p)

    def reply_los(self, los):
        """A line of sight: the one just worked out from memory, a saved one from its file, gzipped
        as it is. Binary (los_profiles.py), or the JSON text of checks saved up to 0.579."""
        if isinstance(los, NewLos):
            return self.send(los.pieces, BINARY)
        packed = los.path.name.endswith(".gz") and "gzip" in self.headers.get("Accept-Encoding", "")
        self.send([los.path.read_bytes() if packed else los.data()], BINARY if los.path.name.endswith(LOS_END) else "application/json", "gzip" if packed else None)

    def local(self):
        # Stops other web sites reaching the app through DNS tricks.
        ok = self.headers.get("Host") in (f"127.0.0.1:{args.port}", f"localhost:{args.port}")
        if not ok:
            self.send_error(403)
        return ok

    def do_GET(self):
        if not self.local():
            return
        if self.path in FILES:
            name, kind = FILES[self.path]
            self.start(kind)
            self.wfile.write((APP / "static" / name).read_bytes())
        elif self.path == "/api/config":   # config.ini, for the editor at the bottom of the panel
            self.reply(radio_feed.config_text())
        elif self.path == "/api/adsb":
            self.reply(live_adsb.snapshot() if live_adsb else adsb_feed.snapshot(demo=args.adsb_demo))
        elif self.path == "/api/overlay":
            try:
                if args.fake_obstacles:
                    return self.reply({"url": None})
                self.reply({"url": analysis.roof_tile_url()})
            except Exception as e:
                traceback.print_exc()
                self.reply({"error": str(e)[:300]}, 400)
        elif self.path.startswith("/city/") and self.path.split("?")[0].endswith(".png"):
            path = self.path.split("?")[0]
            try:
                z, x, y = (int(v) for v in path[6:-4].split("/"))
                if not analysis.CITY or not TILES or not (0 <= z <= 22):
                    raise ValueError
            except ValueError:
                return self.send_error(404)
            try:
                body, final = tile(z, x, y, self.connection)
            except Exception as e:   # new building data is being switched to: the page asks again after it
                if analysis.CITY and TILES:
                    print(f"City map square {z}/{x}/{y} not drawn: {type(e).__name__}: {e}")
                return self.send_error(503)
            if body is None:
                return   # the page cancelled it (the map moved on): not drawn
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            # the page asks with ?v=<tile_key()>, which changes with the data or the drawing,
            # so a finished tile can stay in the browser; heights above ground (no ground
            # grid yet) must not
            self.send_header("Cache-Control", "max-age=31536000, immutable" if final else "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/outlines/") and self.path.split("?")[0].endswith(".png"):
            try:   # building outlines of the downloaded areas (outlines.py)
                z, x, y = (int(v) for v in self.path.split("?")[0][10:-4].split("/"))
                if not 0 <= z <= 22:
                    raise ValueError
                q = parse_qs(self.path.split("?", 1)[1], keep_blank_values=True) if "?" in self.path else {}
                # ?city=<its squares' key>: the page shows the city data above them (outlines.under_city())
                body = outlines.tile(z, x, y, analysis.CITY if "city" in q else None, lambda: client_gone(self.connection))
            except (ValueError, OSError, sqlite3.Error):   # or the area was removed just now
                return self.send_error(404)
            if body is None:
                return   # cancelled: not drawn
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "max-age=31536000, immutable")   # ?v=<outlines.stamp()>
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/buildings":
            self.reply(buildings_status())
        elif self.path == "/api/areas":
            self.reply(areas_status())
        elif self.path == "/api/city_cover":
            self.reply(city_cover())
        elif self.path.startswith("/api/city_at?"):
            q = parse_qs(self.path.split("?", 1)[1])
            try:
                lat, lon = float(q["lat"][0]), float(q["lon"][0])
                near = float(q.get("near", ["0"])[0])   # m: one pixel of the map
                if not (-90 <= lat <= 90 and -180 <= lon <= 180 and near >= 0):
                    raise ValueError
            except (KeyError, ValueError):
                return self.reply({"error": "lat and lon needed"}, 400)
            import city
            self.reply(city.building_at(analysis.CITY, lon, lat, near) if analysis.CITY
                       else {"h": None, "ground": None, "asl": None})
        elif self.path.startswith("/api/ob_at?"):   # Open Buildings roof under the mouse
            q = parse_qs(self.path.split("?", 1)[1])
            try:
                lat, lon = float(q["lat"][0]), float(q["lon"][0])
                near = float(q["outlines"][0]) if "outlines" in q else None   # m: the map shows the outlines
                if not (-90 <= lat <= 90 and -180 <= lon <= 180 and (near is None or near >= 0)):
                    raise ValueError
            except (KeyError, ValueError):
                return self.reply({"error": "lat and lon needed"}, 400)
            if args.fake_obstacles:
                return self.reply({"asl": None, "ground": None, "src": None})
            try:
                self.reply(analysis.ob_at(lon, lat, ee_ok=not EE["problem"], near=near,
                                          under=analysis.CITY if "city" in q else None))
            except Exception as e:
                self.reply({"error": str(e)[:200]}, 400)
        elif self.path.startswith("/api/ground_at?"):   # a mission started on the map: ground under WP1 / home
            q = parse_qs(self.path.split("?", 1)[1])
            try:
                lat, lon = float(q["lat"][0]), float(q["lon"][0])
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    raise ValueError
            except (KeyError, ValueError):
                return self.reply({"error": "lat and lon needed"}, 400)
            g = analysis.ground_here(lat, lon, fake=args.fake_obstacles, ee_ok=not EE["problem"])
            self.reply({"ground": None if g is None else round(g, 2)})
        elif self.path == "/api/info":
            if not args.fake_obstacles and ee_changed():   # page reload after editing config.ini
                ee_test()
            presets = {n: {"label": analysis.preset_label(n), "values": analysis.preset_values(n)}
                       for n in analysis.PRESETS}
            self.reply({"preset": args.preset, "presets": list(analysis.PRESETS), "preset_info": presets,
                        "los_on": los_on(), "settings_warnings": los_settings.get()[1],
                        "inside_city": los_settings.value("earthengine", "inside_city"),
                        "ground": analysis.GROUND,
                        "city": analysis.CITY.source if analysis.CITY else None,
                        "ground_grid": bool(analysis.CITY and analysis.CITY.ground),
                        "tiles": tile_key() if analysis.CITY else None, "version": VERSION,
                        "fake": args.fake_obstacles, "ee_problem": EE["problem"]})
        elif self.path == "/api/telemetry":
            self.reply(radio_feed.info())
        elif self.path == "/api/video":   # FPV video in the telemetry panel (video_feed.py), with its settings
            self.reply(video_feed.VIDEO.status())
        elif self.path == "/video/stream":
            video_feed.serve(self)
        elif self.path.partition("?")[0] == "/api/los_progress":
            page = parse_qs(urlsplit(self.path).query).get("page", [""])[0][:40]
            self.reply(progress_for(page))
        elif self.path == "/api/recordings":
            self.reply(radio_feed.list_recordings())
        elif self.path.startswith("/api/recording_mission?"):
            name = parse_qs(self.path.split("?", 1)[1]).get("name", [""])[0]
            self.reply(radio_feed.recording_selection(name))
        elif self.path == "/api/missions":
            self.reply(saved_missions())
        elif self.path.startswith("/api/mission/"):
            key = self.path.rsplit("/", 1)[1]
            selection = begin_selection()
            f = saved_file(key, promote=True) if key.isalnum() else None   # opened: not a draft now
            if not f:
                return self.reply({"error": "Not found"}, 404)
            loaded = read_check(f)
            finish_selection(selection, loaded)
            # the page then asks for its line of sight: /api/mission_los/<key>
            self.reply({**loaded, "has_los": linked_los(key, promote=True) is not None})
        elif self.path.startswith("/api/mission_los/"):
            key = self.path.rsplit("/", 1)[1]
            los = linked_los(key) if key.isalnum() else None
            if los is None:
                return self.reply({"error": "Not found"}, 404)
            self.reply_los(los)
        elif self.path.startswith(("/basemap/", "/roofs/")) and self.path.split("?")[0].endswith(".png"):
            self.send_square(*self.path.split("?")[0][1:-4].split("/"))
        elif self.path.startswith("/api/window?"):   # the standalone window (window_app.py)
            self.reply(window_status(parse_qs(self.path.split("?", 1)[1]).get("rev", [""])[0]))
        elif self.path == "/stream?window":
            self.path = "/stream"
            super().do_GET()
        elif self.path == "/stream":   # a page: uavmap does not end with its window while one is open
            window_app.connected(True)
            try:
                super().do_GET()
            finally:
                window_app.connected(False)
        else:
            super().do_GET()   # /latest

    def send_square(self, kind, *at):
        """A map square from the internet for the standalone window: streets, or Open Buildings roofs."""
        try:
            z, x, y = (int(v) for v in at)
            if not (0 <= z <= 20 and 0 <= x < 1 << z and 0 <= y < 1 << z):
                raise ValueError
            if kind == "basemap":
                body = window_app.BASEMAP.get(z, x, y, window_app.STREETS)
            else:
                body = window_app.ROOFS.get(z, x, y, lambda: window_app.roof_url(analysis.roof_tile_url))
        except (ValueError, TypeError):
            return self.send_error(404)
        except OSError:   # no internet: the window asks again later. Not one line of the log for each
            self.send_response(503)
            self.send_header("Content-Length", "0")
            return self.end_headers()
        self.send([body], "image/png")

    def do_POST(self):
        tok = trace_log.begin(self.path)   # timed in logs/trace_*.jsonl (config.ini [debug] trace)
        try:
            self._do_post()
        finally:
            trace_log.end(tok)

    def _do_post(self):
        if not self.local():
            return
        if self.path.startswith("/api/buildings/import?"):
            # building file from the page; octet-stream (like JSON) cannot come from another site's form
            if self.headers.get("Content-Type") != "application/octet-stream":
                return self.send_error(404)
            return self.reply(*buildings_upload(self))
        if (self.path not in ("/api/analyze", "/api/los", "/api/los_estimate", "/api/los_switch", "/api/recheck_delay",
                              "/api/telemetry", "/api/replay", "/api/demo_flight",
                              "/api/mission_edit", "/api/mission_export", "/api/trace",
                              "/api/buildings/download", "/api/buildings/remove", "/api/buildings/restore",
                              "/api/buildings/build", "/api/buildings/cancel", "/api/buildings/order", "/api/map_layers", "/api/adsb", "/api/config",
                              "/api/areas", "/api/building_shapes", "/api/missions/clear", "/api/video", "/api/page_error",
                              "/api/app_installed", "/api/view")
                or self.headers.get("Content-Type") != "application/json"):
            return self.send_error(404)
        if self.path == "/api/buildings/download":
            return self.reply(*buildings_start("download", None))
        if self.path == "/api/video":   # the panel's video button: {"on": true} starts the receiver, false stops it
            # {"settings": {...}} saves them in config.ini [video] (the settings popup), then "on" if sent
            try:
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(min(size, 10_000)))
                on = body.get("on")
                if on is not None and not isinstance(on, bool):
                    raise ValueError("send on: true or false")
                if "settings" in body:
                    video_feed.save_settings(body["settings"])
            except (ValueError, TypeError, AttributeError, OSError) as e:
                return self.reply({**video_feed.VIDEO.status(), "error": str(e)[:300]}, 400)
            if on is not None:
                (video_feed.VIDEO.start if on else video_feed.VIDEO.stop)()
            return self.reply(video_feed.VIDEO.status())
        if self.path == "/api/areas":
            try:
                size = int(self.headers.get("Content-Length", 0))
                return self.reply(*areas_post(json.loads(self.rfile.read(min(size, 10_000)))))
            except (ValueError, TypeError, AttributeError) as e:
                return self.reply({"error": str(e)[:300]}, 400)
        if self.path == "/api/building_shapes":   # which marks of the radio obstacle list are one building
            import city
            try:
                size = int(self.headers.get("Content-Length", 0))
                points = [(float(a), float(b), float(h)) for a, b, h in
                          json.loads(self.rfile.read(min(size, 500_000)))["points"][:SHAPE_POINTS]]
                if not all(-90 <= a <= 90 and -180 <= b <= 180 and math.isfinite(h) for a, b, h in points):
                    raise ValueError("not a place")
            except (ValueError, TypeError, KeyError) as e:
                return self.reply({"error": str(e)[:300]}, 400)
            data = analysis.CITY
            if data is None:
                return self.reply({"points": [None] * len(points), "shapes": []})
            try:
                return self.reply(city.building_shapes(data, points))
            except sqlite3.Error as e:   # the data is being replaced
                return self.reply({"error": str(e)[:200]}, 503)
        if self.path == "/api/missions/clear":   # ask: only say how much there is
            try:
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(min(size, 1000)))
                return self.reply(clear_missions(ask=isinstance(body, dict) and body.get("ask") is True))
            except ValueError as e:
                return self.reply({"error": str(e)[:200]}, 400)
        if self.path == "/api/buildings/remove":
            return self.reply(*buildings_remove())
        if self.path == "/api/buildings/restore":
            return self.reply(*buildings_restore())
        if self.path in ("/api/buildings/build", "/api/buildings/cancel", "/api/buildings/order"):
            try:
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(min(size, 10_000)))
                if self.path == "/api/buildings/cancel":
                    return self.reply(*buildings_cancel(body.get("token")))
                if self.path == "/api/buildings/order":
                    return self.reply(*buildings_order(body))
                return self.reply(*buildings_build(body))
            except (ValueError, TypeError, AttributeError) as e:
                return self.reply({"error": str(e)[:200]}, 400)
        if self.path == "/api/adsb":
            # the map's buttons: aircraft on/off ([adsb] enabled) and A ([adsb] animate_aircraft)
            try:
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(min(size, 10_000)))
                keys = {"enabled": "enabled", "animate": "animate_aircraft"}
                if (not isinstance(body, dict) or len(body) != 1 or next(iter(body)) not in keys
                        or not isinstance(next(iter(body.values())), bool)):
                    raise ValueError("send {\"enabled\": true or false} or {\"animate\": true or false}")
                if not (live_adsb or args.adsb_demo):
                    raise ValueError("ADS-B is not available in this mode")
                (name, value), = body.items()
                adsb_feed.set_option(keys[name], value)
                return self.reply(live_adsb.snapshot() if live_adsb else adsb_feed.snapshot(demo=True))
            except (ValueError, TypeError) as e:
                return self.reply({"error": str(e)[:200]}, 400)
        if self.path == "/api/config":
            # the config.ini editor at the bottom of the panel
            try:
                size = int(self.headers.get("Content-Length", 0))
                if size > 400_000:
                    raise ValueError("config.ini text too large")
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError("send {\"text\": ..., \"mtime\": ...}")
                return self.reply(radio_feed.save_config_text(body.get("text"), body.get("mtime")))
            except (ValueError, TypeError, OSError) as e:
                return self.reply({"error": str(e)[:300]}, 400)
        if self.path == "/api/los_switch":   # the page's Line of sight switch (Route check): [performance] line_of_sight
            try:
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(min(size, 1000)))
                if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
                    raise ValueError("send {\"on\": true or false}")
                los_settings.set_option("performance", "line_of_sight", "yes" if body["on"] else "no")
                args.no_los = False   # the box wins over --no-los from now on
                return self.reply({"los_on": los_on()})
            except (ValueError, TypeError, OSError) as e:
                return self.reply({"error": str(e)[:200]}, 400)
        if self.path == "/api/recheck_delay":   # the page's Re-check (Route check): [waypoints] recheck_delay_s
            try:
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(min(size, 1000)))
                v = body.get("seconds") if isinstance(body, dict) else None
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 600:
                    raise ValueError("send {\"seconds\": 0 to 600}")
                los_settings.set_option("waypoints", "recheck_delay_s", f"{v:g}")
                return self.reply({"recheck_delay_s": v})
            except (ValueError, TypeError, OSError) as e:
                return self.reply({"error": str(e)[:200]}, 400)
        if self.path == "/api/los_estimate":   # the line under Precision (Route check)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if size > 1_000_000:
                    raise ValueError("Mission file too large")
                body = json.loads(self.rfile.read(size))
                analysis.set_preset(body.get("preset") or args.preset)
                e = analysis.estimate(body["mission"], home=body.get("home"), mission=mission_no(body), **alt_args(body))
                e["los_on"] = los_on()
                return self.reply(e)
            except Exception as e:
                return self.reply({"error": f"{type(e).__name__}: {e}"[:300]}, 400)
        if self.path == "/api/map_layers":
            try:
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(min(size, 10_000)))
                if "show_areas" in body:   # the "Downloaded areas on the map" switch
                    return self.reply(radio_feed.set_show_areas(body["show_areas"]))
                return self.reply(radio_feed.set_building_layers(body.get("building_layers")))
            except (ValueError, TypeError, AttributeError) as e:
                return self.reply({"error": str(e)[:200]}, 400)
        if self.path == "/api/app_installed":   # uavmap installed as an app, or not (app_window.py)
            try:
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(min(size, 2000)) or b"{}")
                origin = "http://" + (self.headers.get("Host") or "127.0.0.1")
                info = app_window.save(bool(body.get("installed")), app_window.browser_of(body.get("browser")), origin)
                if info:
                    threading.Thread(target=app_window.fix_shortcuts, args=(origin,), daemon=True).start()
                return self.reply({"ok": True, "app": bool(info)})
            except (ValueError, TypeError, AttributeError, OSError) as e:
                return self.reply({"error": str(e)[:200]}, 400)
        if self.path == "/api/view":   # what is open, from the page or the window (window_app.py)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if size > 2 * window_app.MAX_TEXT:
                    raise ValueError("Mission file too large")
                return self.reply({"rev": window_app.VIEW.set(json.loads(self.rfile.read(size)))})
            except (ValueError, TypeError) as e:
                return self.reply({"error": str(e)[:200]}, 400)
        if self.path == "/api/page_error":   # a bug in the page (panel.js): into the session log
            try:
                size = int(self.headers.get("Content-Length", 0))
                session_log.error("page: " + str(json.loads(self.rfile.read(min(size, 20_000)))["text"])[:2000])
                return self.reply({"ok": True})
            except (ValueError, TypeError, KeyError) as e:
                return self.reply({"error": str(e)[:200]}, 400)
        if self.path == "/api/trace":
            try:
                size = int(self.headers.get("Content-Length", 0))
                if size > 2_000_000:
                    raise ValueError("trace too large")
                return self.reply(trace_log.page(json.loads(self.rfile.read(size))))
            except (ValueError, TypeError, AttributeError) as e:
                return self.reply({"error": str(e)[:200]}, 400)
        if self.path in ("/api/mission_edit", "/api/mission_export"):
            # waypoint editor: every edit and Save goes through mission_io (whole file kept)
            import mission_edit
            try:
                size = int(self.headers.get("Content-Length", 0))
                if size > 1_000_000:
                    raise ValueError("Mission file too large")
                body = json.loads(self.rfile.read(size))
                if self.path == "/api/mission_edit":
                    return self.reply(mission_edit.edit(body))
                return self.reply(mission_edit.export(body, radio_feed.config()["altitude_mode"]))
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                trace_log.write({"src": "server", "k": "edit_error", "path": self.path,
                                 "op": (body.get("op") if isinstance(locals().get("body"), dict) else None),
                                 "error": f"{type(e).__name__}: {e}"[:300]})
                return self.reply({"error": str(e)[:300]}, 400)
            except Exception as e:   # a bug: logged with its traceback, the page gets a message
                traceback.print_exc()
                trace_log.write({"src": "server", "k": "edit_crash", "path": self.path,
                                 "traceback": traceback.format_exc()[-3000:]})
                return self.reply({"error": f"{type(e).__name__}: {e}"[:300]}, 500)
        if self.path == "/api/replay":
            try:
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(min(size, 1000)))
                return self.reply(radio_feed.replay_control(body.get("action"), body.get("value")))
            except (ValueError, TypeError, AttributeError) as e:
                return self.reply({"error": str(e), **radio_feed.info()}, 400)
        if self.path == "/api/demo_flight":
            try:
                if args.demo:
                    raise ValueError("Simulated UAV (--demo): the source cannot be changed")
                return self.reply(radio_feed.load_demo())
            except (OSError, ValueError) as e:
                return self.reply({"error": str(e), **radio_feed.info()}, 400)
        if self.path == "/api/telemetry":
            try:
                size = int(self.headers.get("Content-Length", 0))
                if args.demo:
                    raise ValueError("Simulated UAV (--demo): the source cannot be changed")
                return self.reply(radio_feed.apply(json.loads(self.rfile.read(min(size, 10000)))))
            except (ValueError, TypeError) as e:
                return self.reply({"error": str(e), **radio_feed.info()}, 400)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if size > 1_000_000:
                raise ValueError("Mission file too large")
            body = json.loads(self.rfile.read(size))
            selection = begin_selection() if self.path == "/api/analyze" else None
            result = compute(self.path, body)
            if selection is not None:
                finish_selection(selection, result)
        except analysis.Stopped as e:   # the page asked again meanwhile: nothing to show
            print("Line of sight: stopped,", e)
            return self.reply({"error": str(e), "stopped": True}, 409)
        except Exception as e:   # show Earth Engine / parsing errors in the page
            traceback.print_exc()
            trace_log.write({"src": "server", "k": "analysis_error", "path": self.path,
                             "traceback": traceback.format_exc()[-3000:]})
            if isinstance(e, ee_setup.Problem) or type(e).__module__.split(".")[0] in ("ee", "google", "googleapiclient"):
                msg = ee_setup.explain(e, EE["project"])   # plain words: what to do
            else:
                msg = f"{type(e).__name__}: {e}"
            return self.reply({"error": msg[:400]}, 400)
        self.reply(result)


def window_status(rev):
    """What the standalone window asks for every second or two, all in one."""
    order = radio_feed.config()["building_layers"]
    shapes = outlines.stamp()
    roofs = not args.fake_obstacles and (window_app.ROOFS.folder.is_dir() or not EE["problem"])
    return window_app.answer(int(rev) if rev.isdigit() else -1, {
        "version": VERSION, "fake": bool(args.fake_obstacles), "ee_problem": EE["problem"], "los_on": los_on(),
        "telemetry": radio_feed.info(), "video": video_feed.VIDEO.status(), "order": order,
        "city": tile_key() if analysis.CITY else None, "city_name": analysis.CITY.source if analysis.CITY else None,
        "outlines": shapes, "roofs": roofs, "areas": [m["bbox"] for m in areas.metas()],
        "adsb": bool(live_adsb or args.adsb_demo)})


_cover = {}


def city_cover():
    """Map squares (about 250 m) fully inside the city data: the square and all 8
    neighbours have city buildings. The page hides lower-priority building layers there
    (config.ini [map] building_layers). Squares at the edge of the data are not listed,
    so other data still shows along the border. Those are in `edge`: outside both there is no city square to ask for."""
    c = analysis.CITY
    if not c:
        return {"cell": None, "cells": []}
    if "v" not in _cover:
        cells = {xy for xy in c.cover
                 if all((xy[0] + i, xy[1] + j) in c.cover for i in (-1, 0, 1) for j in (-1, 0, 1))}
        _cover["v"] = {"cell": c.cell, "cells": sorted(cells), "edge": sorted(c.cover - cells)}
    return _cover["v"]


def los_on():
    """Line of sight with every check: config.ini [performance] line_of_sight, unless --no-los."""
    return bool(los_settings.value("performance", "line_of_sight") and not args.no_los)


def highlight(text):
    """Bold bright green in a terminal (Linux, Windows 10+ console); plain text otherwise."""
    if os.environ.get("NO_COLOR") or not getattr(sys.stdout, "isatty", lambda: False)():
        return text
    if WINDOWS:
        try:   # let the Windows console understand colour codes
            import ctypes
            k = ctypes.windll.kernel32
            h, mode = k.GetStdHandle(-11), ctypes.c_uint32()
            if not k.GetConsoleMode(h, ctypes.byref(mode)) or not k.SetConsoleMode(h, mode.value | 4):
                return text
        except (AttributeError, OSError):
            return text
    return f"\033[1;92m{text}\033[0m"


def mission_no(body):
    """Which mission of the file (1 = the first; a file can hold several, each ending with flag 165)."""
    v = body.get("mission_no", 1)
    if v is None:
        return 1
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise ValueError("mission_no must be 1 or more")
    return v


def alt_args(body):
    """The page's altitude mode, home altitude and ground at home (adaptive rays need them)."""
    def num(k):
        try:
            v = float(body.get(k))
            return v if math.isfinite(v) else None
        except (TypeError, ValueError):
            return None
    mode = body.get("alt_mode") if body.get("alt_mode") in ("auto", "rel", "asl") else "auto"
    return {"alt_mode": mode, "home_alt": num("home_alt"), "home_g": num("home_ground")}


LOS_END, OLD_LOS_ENDS = ".los.gz", (".los.json.gz", ".los.json")   # since 0.58 binary; before: JSON text
BINARY = "application/octet-stream"


class LosFile:
    """A saved line of sight, sent to the page from its file as it is."""
    def __init__(self, path):
        self.path, self.stem = path, path.name.split(".")[0]

    def data(self):
        raw = self.path.read_bytes()
        return gzip.decompress(raw) if self.path.name.endswith(".gz") else raw


class NewLos:
    """A line of sight just worked out, ready to send (los_profiles.pack). Its file is written
    meanwhile (save_los); until then it is found here by its stem."""
    def __init__(self, stem, folder, pieces):
        self.stem, self.folder, self.pieces = stem, folder, pieces
        self.dropped = False   # cleared before its file was written: do not write it any more

    def data(self):
        return b"".join(self.pieces)


CHECK_ENDS = (".check", ".json")   # a saved route check: since 0.587 binary (route_file.py); before: JSON text


def read_check(f):
    """A saved route check."""
    if f.suffix == ".check":
        return route_file.unpack(f.read_bytes())
    check = json.loads(f.read_text())
    rows = check.get("pts")
    if rows and all(k in rows[0] for k in route_file.Points.FLOATS):
        check["pts"] = route_file.Points.of(rows)
    return check   # the oldest ones have other values per sample: as they are, the page knows them


def write_check(check, f):
    """The check in its file, at once or not at all. f: in missions/ or missions/drafts/."""
    tmp = f.with_name(f"{f.stem}.{uuid.uuid4().hex[:8]}.tmp")
    with open(tmp, "wb") as fh:
        fh.writelines(route_file.pack(check))
    try:
        tmp.replace(f)
    except PermissionError:   # Windows: the same check, saved meanwhile, is being sent
        tmp.unlink(missing_ok=True)   # same mission and settings: the same result
        if not f.is_file():
            raise


def check_files(folder):
    """The saved route checks in a folder."""
    return [f for end in CHECK_ENDS for f in folder.glob("*" + end) if not f.name.endswith((".los.json", ".meta.json"))]


SAVER = ThreadPoolExecutor(1)   # writes the files of new lines of sight, one after the other
unsaved = {}                    # stem -> NewLos: not on disk yet


def save_los(los):
    tmp = CACHE / f"{los.stem}.{uuid.uuid4().hex[:8]}.los.tmp"
    try:
        los.folder.mkdir(parents=True, exist_ok=True)
        with gzip.open(tmp, "wb", compresslevel=5) as fh:
            for p in los.pieces:
                fh.write(p)
        with files:
            if los.dropped:
                return
            f = los.folder / (los.stem + LOS_END)   # the folder now: a draft may have been opened meanwhile
            try:
                tmp.replace(f)
            except PermissionError:   # Windows: the same check, saved meanwhile, is being sent
                if not f.is_file():
                    raise
            if unsaved.get(los.stem) is los:
                del unsaved[los.stem]
        if los.folder == DRAFTS:
            prune_drafts()
    except OSError as e:   # disk full...: the page has the result, it is only not kept
        print("Line of sight not saved:", e)
        unsaved.pop(los.stem, None)
    finally:
        tmp.unlink(missing_ok=True)


def tidy_up():
    """Once at start, in the background: files a closed app left half written, and lines of sight
    saved before 0.5 as plain text (up to 70 MB each): packed, they take about a tenth."""
    try:
        window_app.BASEMAP.tidy()
        window_app.ROOFS.tidy()
        areas.tidy()
        areas.look_over()
        for f in [*CACHE.glob("*.tmp"), *DRAFTS.glob("*.tmp")]:
            if time.time() - f.stat().st_mtime > 3600:   # not one being written now
                f.unlink(missing_ok=True)
        saved = 0
        for f in CACHE.glob("*.los.json"):
            raw = f.read_bytes()
            if b'"rays"' not in raw:   # the first ones: not used (read_los)
                continue
            tmp, stat = f.with_name(f.name + ".gz.tmp"), f.stat()
            with gzip.open(tmp, "wb", compresslevel=5) as fh:
                fh.write(raw)
            os.utime(tmp, (stat.st_atime, stat.st_mtime))
            with files:
                tmp.replace(f.with_name(f.name + ".gz"))
                f.unlink()
            saved += stat.st_size - f.with_name(f.name + ".gz").stat().st_size
        if saved:
            print(f"Old saved lines of sight packed: {saved / 1e6:.0f} MB of disk space free again.")
    except OSError as e:
        print("Old files not tidied up:", e)
    outlines.warm()


def read_los(stem, promote=False):
    """A saved line of sight, or None. promote: a draft is being used as a mission now: move it
    out of drafts/."""
    with files:
        new = unsaved.get(stem)
        if new is not None:
            if promote:
                new.folder = CACHE
            return new
    for folder in (CACHE, DRAFTS):
        for f in (folder / (stem + end) for end in (LOS_END, *OLD_LOS_ENDS)):
            if f.is_file():
                if not f.name.endswith(".gz"):   # before 0.5: small, and older ones have no rays
                    try:
                        if b'"rays"' not in f.read_bytes():
                            return None
                    except OSError:
                        return None
                if promote and folder == DRAFTS:
                    _move(f, CACHE / f.name)
                    f = CACHE / f.name if (CACHE / f.name).is_file() else f
                return LosFile(f)
    return None


def link_los(check_stem, los):
    """Remember which saved line of sight goes with a saved route check (missions/<check>.los-link)."""
    # Called with los_lock held: no `files` lock here (a large result being written under it
    # would hold up every check's progress). A temporary name of its own + replace is atomic.
    tmp = None
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        link = CACHE / f"{check_stem}.los-link"
        tmp = CACHE / f"{check_stem}.{uuid.uuid4().hex[:8]}.los-link.tmp"
        tmp.write_text(los.stem)
        tmp.replace(link)
    except OSError:
        try:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        except OSError:
            pass


def linked_los(check_stem, promote=False):
    """The line of sight saved with this route check: same name (before 0.5) or linked."""
    los = read_los(check_stem, promote)
    if los is None:
        try:
            other = (CACHE / f"{check_stem}.los-link").read_text().strip()
        except OSError:
            return None
        if other.isalnum():
            los = read_los(other, promote)
    return los


def saved_file(stem, promote=False):
    """A saved route check (missions/ or missions/drafts/), or None."""
    for folder, end in ((folder, end) for folder in (CACHE, DRAFTS) for end in CHECK_ENDS):
        f = folder / (stem + end)
        if f.is_file():
            if promote and folder == DRAFTS:
                meta = folder / f"{stem}.meta.json"
                _move(f, CACHE / f.name)
                if meta.is_file():
                    _move(meta, CACHE / meta.name)
                return CACHE / f.name
            return f
    return None


def _move(src, dst):
    try:
        with files:
            os.replace(src, dst)
    except OSError:
        pass


_metas = {}   # route check -> its _meta(): the list is asked for after every check, with up to hundreds of them


def _meta(f, mtime):
    """The few values the mission list shows, from the small file next to a saved route check
    (written with it; made once for checks saved before)."""
    old = _metas.get(f.stem)
    if old and old[0] == mtime:
        return old[1]
    meta = _read_meta(f)
    _metas[f.stem] = mtime, meta
    return meta


def _read_meta(f):
    side = f.with_name(f.stem + ".meta.json")
    try:
        return json.loads(side.read_text())
    except (OSError, ValueError):
        pass
    try:
        m = read_check(f)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    meta = {"total": m.get("total", 0), "wps": len(m.get("wps", [])), "preset": m.get("preset", "?")}
    try:
        side.write_text(json.dumps(meta))
    except OSError:
        pass
    return meta


def saved_missions():
    """The saved route checks for the page's list, newest first; drafts are marked (edited)."""
    names = {"LITE": "LOW", "BALANCED": "MID", "PRECISE": "HIGH"}
    found = []
    for folder in (CACHE, DRAFTS):
        for f in check_files(folder) if folder.is_dir() else []:
            try:
                found.append((f.stat().st_mtime, f, folder == DRAFTS))
            except OSError:
                pass
    out = []
    for mtime, f, draft in sorted(found, key=lambda x: -x[0]):
        m = _meta(f, mtime)
        if m is None:
            continue
        out.append({"id": f.stem, "label": "%s  %.2f km  %d WPs  %s%s" % (
            time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)), m["total"] / 1000, m["wps"],
            names.get(m["preset"], m["preset"]), "  (edited)" if draft else "")})
    return out


def prune_drafts(keep=KEEP_DRAFTS):
    """Only the newest `keep` draft route checks and draft lines of sight stay."""
    if not DRAFTS.is_dir():
        return
    checks = check_files(DRAFTS)
    for files_ in (checks, [*DRAFTS.glob("*" + LOS_END), *DRAFTS.glob("*.los.json.gz")]):
        found = []
        for f in files_:
            try:
                found.append((f.stat().st_mtime, f))
            except OSError:
                pass
        for _, f in sorted(found, key=lambda x: -x[0])[keep:]:
            try:
                f.unlink(missing_ok=True)
                if files_ is checks:
                    f.with_name(f.stem + ".meta.json").unlink(missing_ok=True)
                    (CACHE / f"{f.stem}.los-link").unlink(missing_ok=True)
            except OSError:   # Windows: being sent to a page right now; removed next time
                pass


MISSION_FILES = ("*.check", "*.json", "*.los.gz", "*.los.json.gz", "*.los-link")   # *.json: also *.meta.json, *.los.json


def clear_missions(ask=False):
    """Remove every saved route check and line of sight, and what the app remembers of them, so the next
    check is worked out again. Nothing else is in those folders: recordings, building data, downloaded areas and
    settings are elsewhere. ask: only count. -> {"missions", "bytes", "kept": files in use (Windows)}"""
    missions = size = kept = 0
    with files:
        if not ask:
            for los in unsaved.values():
                los.dropped = True
            unsaved.clear()
        for folder in (CACHE, DRAFTS):
            missions += len(check_files(folder)) if folder.is_dir() else 0
            for f in {f for kind in MISSION_FILES for f in folder.glob(kind)} if folder.is_dir() else ():
                try:
                    n = f.stat().st_size
                    if not ask:
                        f.unlink()
                    size += n
                except FileNotFoundError:
                    pass
                except OSError:   # Windows: being sent to a page right now
                    kept += 1
        if not ask:
            analysis.forget()
    return {"missions": missions, "bytes": size, "kept": kept}


def compute(path, body):
    if path == "/api/los":
        with los_job(str(body.get("page") or "")[:40]) as progress:
            return compute_result(path, body, progress)
    return compute_result(path, body)


def compute_result(path, body, progress=None):
    """Route check (/api/analyze) or line of sight (/api/los), reusing saved results.
    The same mission, home, precision, settings and data always give the same result."""
    text = body["mission"]
    analysis.set_preset(body.get("preset") or args.preset)   # this thread only; values read now
    mission = mission_no(body)
    home = body.get("home")
    hp, wps, _ = analysis.read_route(text, mission, home)
    analysis.check_extent(hp, wps)
    datasets = analysis.dataset_stamp()
    parts = [RESULT_VERSION, analysis.P.name(), analysis.P.values(), datasets, hp["lat"], hp["lon"], hp["src"]]
    # Reopening a check restores the entire input file and selected mission, including actions
    # and other missions that are absent from the parsed waypoints.
    document = hashlib.sha256(text.encode("utf-8")).hexdigest()
    alts = alt_args(body)
    # Not the home height and altitude mode: the route check does not depend on them, and a line of
    # sight worked out later with another height must find this check to be linked to it (link_los).
    check_stem = hashlib.sha256(json.dumps(parts + [document, mission]).encode()).hexdigest()[:32]
    stem = check_stem
    if path == "/api/los":
        precision = "double"   # was [performance] gpu_precision (graphics card, until 0.598): kept so saved names stay
        device = los_settings.value("performance", "ray_device")
        stem = hashlib.sha256(json.dumps(parts + [wps, alts, precision, device]).encode()).hexdigest()[:32]
    save = not args.fake_obstacles   # never save made-up heights
    draft = body.get("draft") is True   # a re-check while waypoints are edited
    shown = {"home_alt": alts["home_alt"], "alt_mode": alts["alt_mode"]}   # restored when it is opened again
    result = None
    if save and path == "/api/analyze":
        source = saved_file(stem, promote=not draft)
        try:
            if source is not None:
                result = read_check(source)
        except (OSError, ValueError, KeyError, TypeError):
            result = None
        if result is not None and any(result.get(k) != v for k, v in shown.items()):
            result.update(shown)
            try:
                with files:
                    write_check(result, source.with_suffix(".check"))
                    if source.suffix != ".check":
                        source.unlink()
            except OSError:   # disk full, or (Windows) the file is being sent: only these two are not kept
                pass
    elif save and path == "/api/los":
        result = read_los(stem, promote=not draft)
    if result is None:
        if (not args.fake_obstacles and not analysis.inside_city_local() and not areas.holds(wps, hp, analysis.GROUND)
                and (EE["problem"] or ee_changed())):
            # try again: the internet may be back, the sign-in done or config.ini changed meanwhile
            ee_test()
            if EE["problem"]:
                raise ee_setup.Problem(EE["problem"] + " (Saved missions still work.)")
        if path == "/api/analyze":
            t0 = time.time()
            if home:
                print(f"Analyzing from home {home.get('src', '?')} {float(home['lat']):.6f}, {float(home['lon']):.6f} ...")
            result = analysis.analyze(text, fake=args.fake_obstacles, home=home, mission=mission)
            if home:
                print(f"Analysis done in {time.time() - t0:.0f} s")
            result.update(shown, text=text, result_version=RESULT_VERSION)
        else:
            t0 = time.time()
            result = analysis.line_of_sight(text, fake=args.fake_obstacles, home=home, progress=progress,
                                            mission=mission, **alts)
            progress("saving", 0, 0)
            print(f"Line of sight: {len(result['rays'])} rays in {time.time() - t0:.1f} s")
        if save:
            if analysis.dataset_stamp() != datasets:
                raise ValueError("Map data changed during the check. Run it again with the updated data.")
            folder = DRAFTS if draft else CACHE
            if path == "/api/analyze":
                with files:
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / f"{stem}.meta.json").write_text(json.dumps(
                        {"total": result["total"], "wps": len(result["wps"]), "preset": result.get("preset", "?")}))
                    write_check(result, folder / f"{stem}.check")
                if draft:
                    prune_drafts()
            else:
                result = NewLos(stem, folder, los_profiles.pack(result))
                with files:
                    unsaved[stem] = result
                SAVER.submit(save_los, result)
        elif path == "/api/los":
            return NewLos(stem, None, los_profiles.pack(result))   # made-up heights: not saved
    if path == "/api/los":
        if save:
            with los_lock:
                progress("saving", 0, 0)
                link_los(check_stem, result)
        return result   # a LosFile or NewLos
    result["home_pt"]["src"] = hp["src"]   # same spot, maybe chosen another way
    return result


def demo_flight():
    """Simulated UAV flying the loaded mission (relative-to-home altitudes)."""
    d, skip = 0.0, None
    while True:
        time.sleep(0.2)
        m = current
        if not m or m is skip:
            continue
        try:
            d = demo_step(m, d)
        except Exception as e:   # a check it cannot fly (one of an old version): said once, and uavmap goes on
            skip = m
            print(f"Demo flight: this mission cannot be flown ({type(e).__name__}: {e})")


def demo_step(m, d):
    """The demo UAV one step further along the check m: d m along it before, returned after. One radio message."""
    pts, wps = m["pts"], m["wps"]
    d = (d + 40) % m["total"] if m["total"] else 0
    if isinstance(pts, list):   # a check of an old version
        pts = m["pts"] = route_file.Points.of(pts)
    i = min(int(pts.d.searchsorted(d)), len(pts) - 1)
    p, q = pts[max(i - 1, 0)], pts[i]
    t = (d - p["d"]) / (q["d"] - p["d"]) if q["d"] > p["d"] else 0
    a, b = wps[q["leg"]], wps[q["leg"] + 1]
    home = m["home"] or 0   # ground height at home
    asl = [w["alt"] if w["p3"] & 1 else home + w["alt"] for w in (a, b)]
    alt = asl[0] + (asl[1] - asl[0]) * q["t"]
    lat, lon = p["lat"] + (q["lat"] - p["lat"]) * t, p["lon"] + (q["lon"] - p["lon"]) * t
    course = math.degrees(math.atan2(b["lon"] - a["lon"], b["lat"] - a["lat"])) % 360
    hp = m.get("home_pt") or wps[0]
    demo_t = time.time()
    mwp_feed.position(lat, lon, round(alt),   # one update, like one radio message
                      speed_ms=200, course_deg=int(course), sats=14, fix=3,
                      home_lat=args.demo_home[0] if args.demo_home else hp["lat"],
                      home_lon=args.demo_home[1] if args.demo_home else hp["lon"],
                      # made-up values so the telemetry panel can be tried
                      armed=True, flight_mode="WP", home_note="simulated",
                      pitch_deg=round(5 * math.sin(demo_t / 3), 1),
                      roll_deg=round(20 * math.sin(demo_t / 5), 1),
                      heading_deg=int(course), vario_ms=round(2 * math.sin(demo_t / 4), 1),
                      volt_v=round(22.4 - (demo_t % 600) / 300, 1), amp_a=8.5, mah=int(demo_t % 600 * 3),
                      batt_pct=None, lq_up=100 - int(demo_t) % 7, lq_down=98,
                      rssi_up_dbm=-62, snr_up=9, rssi_down_dbm=-65, snr_down=7, tx_mw=100,
                      rf_mode=None, link_time=demo_t)
    return d


def tile_key():
    """Changes whenever the city tiles would look different: drawing version, ground source,
    building data. The page puts it in the tile address, so the browser never shows old ones."""
    import city
    c = analysis.CITY
    data = json.dumps([c.source, list(c.bbox), c.stamp, analysis.ground_stamp(c.ground)]) if c else ""
    return f"{city.TILE_VERSION}-{tile_kind() or 'none'}-{hashlib.sha1(data.encode()).hexdigest()[:8]}"


def tile_kind():
    """Folder for saved tiles, or None while there are no ground heights."""
    if args.fake_obstacles:
        return "fake"
    return args.ground if GROUND_FILE else None


TILE_SLOTS = None    # tiles being drawn for the page at once: one per worker
LAST_TILE = [float("-inf")]   # time.monotonic() when the page last asked for a tile: pre-drawing waits while the map is used


def client_gone(sock):
    """Has the browser closed this connection (a tile it no longer wants)?"""
    try:
        if not select.select([sock], [], [], 0)[0]:
            return False
        return sock.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def tile(z, x, y, sock=None):
    """PNG for a city tile: saved copy if drawn before, else drawn in a worker.
    (None, False): the page cancelled it while it waited for a worker."""
    import city
    LAST_TILE[0] = time.monotonic()
    if analysis.CITY.nothing_in(*city.tile_bounds(z, x, y)):   # outside the data: no worker, no file
        return outlines._empty(), True
    kind = tile_kind()
    key = tile_key()
    f = city.tile_dir(key) / str(z) / str(x) / f"{y}.png" if kind else None
    if f and f.is_file():
        return f.read_bytes(), True
    if z < city.MIN_ZOOM:   # zoomed out: the four of the next zoom, made smaller
        class Gone(Exception):
            pass

        def part(*at):
            png, _ = tile(*at, sock)
            if png is None:
                raise Gone
            return png
        try:
            body = city.low_tile(analysis.CITY.bbox, z, x, y, part)
        except Gone:
            return None, False
        if f:
            save_tile(f, body)
        return body, bool(f)
    slots = TILE_SLOTS
    if slots:
        while not slots.acquire(timeout=0.2):   # wait for a free worker; give up if the page did
            if sock is not None and client_gone(sock):
                return None, False
        if sock is not None and client_gone(sock):
            slots.release()
            return None, False
    try:
        if f and f.is_file():   # drawn by pre-drawing meanwhile
            return f.read_bytes(), True
        pool = TILES
        if pool is None:
            raise RuntimeError("no map tile workers right now")
        body = pool.submit(city.render_tile, z, x, y, GROUND_FILE, args.fake_obstacles, key).result()
    finally:
        if slots:
            slots.release()
    LAST_TILE[0] = time.monotonic()
    if f:
        save_tile(f, body)
    return body, bool(f)


def save_tile(f, body):
    tmp = f.with_name(f"{f.stem}.{threading.get_ident()}.tmp")
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_bytes(body)
        tmp.replace(f)
    except OSError:   # Windows: the same square is being read or written by another request; or the disk is full
        try:
            tmp.unlink()
        except OSError:
            pass


PREDRAW_PAUSE_S = 3


def predraw():
    """Draw the zoomed-out city tiles once, at low priority, and save them."""
    import city
    c = analysis.CITY
    if not tile_kind() or not c or not PRE:
        return
    key = tile_key()
    city.prune_tiles(key)   # tiles of older drawings or data
    todo = [t for t in city.tiles_covering(c)
            if not (city.tile_dir(key) / str(t[0]) / str(t[1]) / f"{t[2]}.png").is_file()]
    if not todo:
        return
    print(f"Drawing {len(todo)} city map tiles in the background (once)…")
    t0 = time.time()
    for z, x, y in todo:
        if analysis.CITY is not c or tile_key() != key:
            return   # the data changed meanwhile: the new data draws its own
        while time.monotonic() - max(LAST_TILE[0], outlines.USED[0]) < PREDRAW_PAUSE_S:   # the map is being used: it goes first
            time.sleep(0.5)
            if analysis.CITY is not c:
                return
        f = city.tile_dir(key) / str(z) / str(x) / f"{y}.png"
        if not f.is_file():   # the page may have asked for it meanwhile
            try:
                if z < city.MIN_ZOOM:   # from the ones just drawn
                    body = city.low_tile(c.bbox, z, x, y, lambda *t: f.parents[2].joinpath(str(t[0]), str(t[1]), f"{t[2]}.png").read_bytes())
                else:
                    body = PRE.submit(city.render_tile, z, x, y, GROUND_FILE, args.fake_obstacles, key).result()
            except Exception:   # workers stopped for new building data
                return
            save_tile(f, body)
    print(f"City map tiles ready ({time.time() - t0:.0f} s).")


EE_OK = False
JOB = {"state": "idle", "lines": [], "summary": None, "error": None}   # building data import / download
JOB_LOCK = threading.Lock()


def start_city():
    """Tile workers, ground heights and pre-drawing for the building data in analysis.CITY.
    Run at start and after new building data is installed."""
    global TILES, PRE, TILE_SLOTS
    import city
    if not analysis.CITY:
        return
    if TILES is None:
        from concurrent.futures import ProcessPoolExecutor
        from multiprocessing import get_context
        ctx = get_context("spawn")   # clean workers, no copied database connections
        workers = max(1, (os.cpu_count() or 2) - 1)
        TILES = ProcessPoolExecutor(workers, mp_context=ctx, initializer=city.worker_init)
        TILE_SLOTS = threading.Semaphore(workers)
        PRE = ProcessPoolExecutor(1, mp_context=ctx, initializer=city.lower_priority)
        TILES.submit(city.warm)   # start the workers now, not at the first tile
    path = city.ground_path(args.ground)
    if path.exists() and not args.fake_obstacles:   # quick: load now, if it covers this data
        g = city.Ground.load(path)
        if city.ground_covers(g, analysis.CITY.bbox):
            load_ground_now(path)
    threading.Thread(target=load_ground, args=(EE_OK,), daemon=True).start()
    threading.Thread(target=pack_edges, daemon=True).start()


def pack_edges():
    """Building outlines for the line of sight, packed once (DATA/city_edges.npz), so the first
    check does not wait for it."""
    try:
        import rays
        if analysis.CITY:
            e = rays.edges_for(analysis.CITY)
            if fast.lib():
                e.tight()
    except Exception as e:
        print("Building outlines not packed yet:", e)


END_S = 10   # uavmap has ended this long after it was told to


def stop_pools():
    global TILES, PRE
    for pool in (TILES, PRE):
        if pool:
            procs = list((getattr(pool, "_processes", None) or {}).values())   # shutdown() forgets them
            pool.shutdown(wait=False, cancel_futures=True)
            for proc in procs:
                proc.terminate()
    TILES = PRE = None


def _replace_city_file(src, dest):
    for attempt in range(20):
        try:
            os.replace(src, dest)
            return
        except PermissionError:
            if attempt == 19:
                raise OSError("The building data file is still in use. Close other readers and try again.")
            time.sleep(0.5)


def swap_city(new_file):
    """Validate first, replace the active path atomically, then commit the backup."""
    global GROUND_FILE
    import build_city
    import city

    out = build_city.OUT
    backup = out.with_name(out.name + ".bak")
    rollback = out.with_name(out.name + "." + uuid.uuid4().hex + ".rollback")
    if new_file:
        city.City(new_file).close()
    old = analysis.CITY
    had_file = out.exists()
    changed = False

    def close():
        global GROUND_FILE
        active, analysis.CITY = analysis.CITY, None
        stop_pools()
        if active:
            active.close()
        _cover.clear()
        GROUND_FILE = None

    def reopen():
        if out.exists():
            analysis.CITY = city.City(out)
            start_city()

    try:
        close()
        if new_file is None:
            if had_file:
                _replace_city_file(out, backup)
            return
        if had_file:
            try:
                os.link(out, rollback)
            except OSError:  # volumes without hard links
                shutil.copyfile(out, rollback)
        _replace_city_file(new_file, out)
        changed = True
        reopen()
        if had_file:
            _replace_city_file(rollback, backup)
    except Exception:
        close()
        if changed:
            if had_file:
                _replace_city_file(rollback, out)
            else:
                _replace_city_file(out, new_file)
        elif rollback.exists():
            rollback.unlink()
        if old or had_file:
            reopen()
        raise


def buildings_status():
    c = analysis.CITY
    info = None
    if c:
        meta = dict(c.conn().execute("SELECT k, v FROM meta"))
        n = meta.get("count") or meta.get("buildings")   # "buildings": files from the other importer
        info = {"source": c.source, "buildings": int(n) if n
                else c.conn().execute("SELECT count(*) FROM b").fetchone()[0],
                "built": meta.get("built"), "file": meta.get("file")}
    with JOB_LOCK:
        job = {k: (list(v) if isinstance(v, list) else v) for k, v in JOB.items()}
    import build_city
    bak = build_city.OUT.with_name(build_city.OUT.name + ".bak")
    backup = None
    if bak.exists():
        try:
            db = sqlite3.connect(f"file:{bak}?mode=ro", uri=True)
            m = dict(db.execute("SELECT k, v FROM meta"))
            db.close()
            backup = {"source": m.get("source"), "built": m.get("built")}
        except Exception:
            backup = {"source": "earlier data", "built": None}
    return {"data": info, "job": job, "backup": backup, "sources": build_city.source_list()}


def buildings_start(kind, arg):
    """Start a download or import in its own process; the page follows /api/buildings."""
    with JOB_LOCK:
        if JOB["state"] == "running":
            return {"error": "Building data is already being installed"}, 409
        JOB.update(state="running", lines=[], summary=None, error=None)
    threading.Thread(target=_run_job, args=(kind, arg), daemon=True).start()
    return {"ok": True}, 200


def _run_job(kind, arg):
    import build_city
    from multiprocessing import get_context
    ctx = get_context("spawn")
    q = ctx.Queue()
    proc = ctx.Process(target=build_city.job, args=(kind, arg, q), daemon=True)
    proc.start()
    result, ended = None, False
    while result is None:
        try:
            what, value = q.get(timeout=1)
        except Exception:   # nothing yet
            if ended:
                result = ("error", "the import stopped unexpectedly")
            ended = not proc.is_alive()   # one more look: its last words may have come just now
            continue
        if what == "line":
            print("Building data:", value)
            with JOB_LOCK:
                JOB["lines"] = (JOB["lines"] + [value])[-30:]
        else:
            result = (what, value)
    proc.join(5)
    if result[0] in ("empty", "done"):
        try:
            with JOB_LOCK:
                JOB["lines"].append("Switching to the new data…")
            swap_city(None if result[0] == "empty" else build_city.OUT.with_name(build_city.OUT.name + ".part"))
            with JOB_LOCK:
                JOB.update(state="done", summary=result[1])
        except Exception as e:
            traceback.print_exc()
            try:   # the list of datasets as it was for the data still in use
                if build_city.OUT.exists():
                    build_city.list_from_data(build_city.OUT)
            except Exception:   # e.g. the disk is full: the job must still end, or no other can start
                traceback.print_exc()
            with JOB_LOCK:
                JOB.update(state="error", error=f"{e}")
    else:
        with JOB_LOCK:
            JOB.update(state="error", error=result[1])
    if kind == "import" and arg:
        shutil.rmtree(Path(arg["path"]).parent, ignore_errors=True)   # the uploaded copy


def buildings_upload(handler):
    """Save the uploaded building file in the data folder and look inside it. The page shows
    the fields found; /api/buildings/build then builds with the ones confirmed there."""
    with JOB_LOCK:
        if JOB["state"] == "running":
            return {"error": "Building data is being installed: wait until it is done"}, 409
    name = (parse_qs(urlsplit(handler.path).query).get("name") or ["buildings"])[0]
    name = "".join(ch for ch in Path(name).name if ch.isalnum() or ch in "._-")[:80] or "buildings"
    import build_city
    if not name.lower().endswith((".zip",) + build_city.GEOJSON):
        return {"error": "Send a .zip (shapefile or GeoJSON inside), .geojson or .geojsonl file"}, 400
    size = int(handler.headers.get("Content-Length", 0))
    if not 0 < size <= 4_000_000_000:
        return {"error": "empty or too large"}, 400
    token = uuid.uuid4().hex[:12]
    shutil.rmtree(DATA / "imports", ignore_errors=True)   # one upload at a time
    dest = DATA / "imports" / token / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "wb") as f:
        left = size
        while left:
            chunk = handler.rfile.read(min(left, 1 << 20))
            if not chunk:
                break
            f.write(chunk)
            left -= len(chunk)
    if left:
        dest.unlink(missing_ok=True)
        return {"error": "upload interrupted"}, 400
    work = dest.with_name(dest.name + ".unzipped")
    try:
        info = build_city.inspect(dest, work)
    except build_city.ImportError_ as e:
        buildings_cancel(token)
        return {"error": str(e)}, 400
    except Exception as e:   # a broken file
        buildings_cancel(token)
        return {"error": f"{type(e).__name__}: {e}"[:300]}, 400
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {"token": token, **info}, 200


def upload_path(token):
    """The uploaded file for a token from buildings_upload (only names it made)."""
    if not (isinstance(token, str) and token.isalnum() and len(token) == 12):
        return None
    d = DATA / "imports" / token
    files = [p for p in d.iterdir() if p.is_file()] if d.is_dir() else []
    return files[0] if files else None


def buildings_build(body):
    """Build from an upload with the fields confirmed in the page."""
    path = upload_path(body.get("token"))
    if not path:
        return {"error": "The uploaded file is gone: choose it again"}, 400
    per_floor = float(body.get("per_floor") or 3)
    if not 1 <= per_floor <= 10:
        return {"error": "metres per floor must be 1-10"}, 400
    arg = {"path": str(path), "height": body.get("height") or None, "floors": body.get("floors") or None,
           "per_floor": per_floor, "source": (str(body.get("source") or "").strip()[:120] or None),
           "mode": "add" if body.get("mode") == "add" else "replace"}
    if not arg["height"] and not arg["floors"]:
        return {"error": "Choose a height or a floors field"}, 400
    return buildings_start("import", arg)


def buildings_cancel(token):
    path = upload_path(token)
    if path:
        shutil.rmtree(path.parent, ignore_errors=True)
    return {"ok": True}, 200


def buildings_restore():
    """Back to the data you had before the last import or removal (the two swap)."""
    import build_city
    bak = build_city.OUT.with_name(build_city.OUT.name + ".bak")
    with JOB_LOCK:
        if JOB["state"] == "running":
            return {"error": "Building data is being installed"}, 409
        if not bak.exists():
            return {"error": "There is no earlier building data"}, 400
        JOB.update(state="running", lines=[], summary=None, error=None)
    part = build_city.OUT.with_name(build_city.OUT.name + ".part")
    try:
        shutil.copyfile(bak, part)
        swap_city(part)
        build_city.list_from_data(build_city.OUT)
        return {"ok": True}, 200
    except Exception as e:
        return {"error": str(e)}, 500
    finally:
        with JOB_LOCK:
            JOB.update(state="idle")


def buildings_order(body):
    """New order of the datasets (ids, highest first); ids left out are removed."""
    order = body.get("order")
    if not (isinstance(order, list) and all(isinstance(i, str) and i.isalnum() for i in order)):
        return {"error": "send {\"order\": [dataset ids]}"}, 400
    return buildings_start("order", {"order": order})


def buildings_remove():
    with JOB_LOCK:
        if JOB["state"] == "running":
            return {"error": "Building data is being installed"}, 409
        JOB.update(state="running", lines=[], summary=None, error=None)
    try:
        swap_city(None)
        import build_city
        build_city.rebuild([])
        return {"ok": True}, 200
    except Exception as e:
        return {"error": str(e)}, 500
    finally:
        with JOB_LOCK:
            JOB.update(state="idle")


def load_ground_now(path):
    global GROUND_FILE
    import city
    analysis.CITY.ground = city.Ground.load(path)
    GROUND_FILE = str(path)


def load_ground(ee_ok):
    """Ground heights for the city map, so roofs show above sea level.
    Runs in the background: the page works meanwhile (heights above ground)."""
    global GROUND_FILE
    import city
    c = analysis.CITY
    if not c:
        return
    path = city.ground_path(args.ground)
    try:
        if args.fake_obstacles:
            c.ground = city.fake_ground(c)   # testing only, never saved
        elif path.exists() and city.ground_covers(city.Ground.load(path), c.bbox):
            c.ground = city.Ground.load(path)
            GROUND_FILE = str(path)
        elif ee_ok:
            print("Downloading ground heights for the city (once, a few seconds)…")
            c.ground = city.fetch_ground(c, analysis.layers()[2], args.ground)
            GROUND_FILE = str(path)
            print("Saved", path.name, "- reload the page to see roofs above sea level")
        else:
            print("No ground heights yet: city roofs show height above ground until "
                  "the app starts once with internet.")
    except Exception as e:
        traceback.print_exc()
        print("Ground heights unavailable, city roofs show height above ground:", e)
    predraw()


EE = {"project": None, "problem": None}   # Earth Engine state, shown in the page when it fails


def areas_status():
    """Downloaded areas (areas.py) for the Building data section."""
    return {"areas": [dict(m, used=m.get("ground") == analysis.GROUND) for m in areas.metas()],
            "unfinished": areas.unfinished(), "job": areas.job(), "ground": analysis.GROUND, "max_km2": areas.MAX_KM2,
            "outlines": outlines.stamp(),
            "fake": bool(args.fake_obstacles)}


def areas_post(body):
    """{op: estimate | download | resume | outlines | cancel | remove, bbox: [w, s, e, n], name, id}."""
    op = body.get("op")
    if op == "estimate":
        return areas.estimate(body.get("bbox")), 200
    if op in ("download", "resume", "outlines"):
        if args.fake_obstacles:
            raise ValueError("not with --fake-obstacles (made-up data: nothing to download)")
        if EE["problem"] or ee_changed():
            ee_test()
        if op == "outlines":   # without Earth Engine they still come from Google's files
            areas.start_outlines(body.get("id"), ee_ok=not EE["problem"])
            print(f"Downloading the building outlines of area \"{areas.job()['name']}\"")
            return {"ok": True}, 200
        if EE["problem"]:
            raise ValueError("Earth Engine is not working: " + EE["problem"])
        if op == "resume":
            areas.resume(body.get("id"))
            print(f"Going on with the download of area \"{areas.job()['name']}\"")
            return {"ok": True}, 200
        est = areas.start(body.get("bbox"), body.get("name"))
        print(f"Downloading area \"{areas.job()['name']}\": {est['km2']} km², about {est['mb']} MB, "
              f"{est['requests']} Earth Engine requests, then its building outlines")
        return est, 200
    if op == "cancel":
        areas.cancel()
        return {"ok": True}, 200
    if op == "remove":
        areas.remove(body.get("id"))
        return {"ok": True}, 200
    raise ValueError("unknown operation")


ee_lock = threading.Lock()


def ee_changed():
    """True if the project ID in config.ini is not the one in use (edited while running)."""
    return ee_setup.project(args.project)[0] != EE["project"]


def ee_test():
    """One small Earth Engine request at start, so a wrong project or sign-in shows at once
    (in the terminal and the page) instead of at the first new mission."""
    global EE_OK
    with ee_lock:
        old = EE["project"]
        EE["project"] = ee_setup.project(args.project)[0]   # config.ini may have been changed meanwhile
        if EE["project"] != old and old is not None:
            print(f"Earth Engine project changed in config.ini: {EE['project'] or 'none'}")
        try:
            ee_setup.init(EE["project"])   # Initialize again (cheap) + one small request
            if EE["problem"]:
                print("Earth Engine: OK now")
                if not EE_OK and analysis.CITY and not analysis.CITY.ground:   # missed at start
                    threading.Thread(target=load_ground, args=(True,), daemon=True).start()
                EE_OK = True
            EE["problem"] = None
        except ee_setup.Problem as e:
            EE["problem"] = str(e)
            print("Earth Engine:", e)


def adsb_startup_text():
    settings = adsb_feed.config()
    if args.adsb_demo:
        mode = "fictional aircraft (--adsb-demo)"
    elif not live_adsb:
        return "off in demo mode (add --adsb-demo for fictional aircraft)"
    elif args.adsb_live:
        mode = "live (%s) around %.4f, %.4f" % ((", ".join(sources(settings)),) + tuple(args.adsb_live))
    else:
        code = settings["airport"].strip().upper()
        found = adsb_feed.airport(code)
        mode = (f"live ({', '.join(sources(settings))}) around {code} ({found[2]})" if found
                else f"unknown airport code '{code}' in config.ini [adsb] airport: no aircraft until it is fixed")
    return mode + ("" if adsb_feed.enabled(settings) else "; now switched off (map button or config.ini [adsb] enabled)")


def main():
    global args, live_adsb
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--project", help="Google Cloud project registered for Earth Engine "
                   "(default: config.ini [earthengine] project)")
    p.add_argument("--demo", action="store_true", help="simulated UAV instead of the radio")
    adsb_mode = p.add_mutually_exclusive_group()
    adsb_mode.add_argument("--adsb-demo", action="store_true", help="show fictional ADS-B aircraft with --demo")
    adsb_mode.add_argument("--adsb-live", type=float, nargs=2, metavar=("LAT", "LON"),
                           help="query adsb.fi around this point instead of config.ini [adsb] airport "
                                "(without --demo, live ADS-B around that airport is the default)")
    p.add_argument("--fake-obstacles", action="store_true", help="made-up heights, no Earth Engine")
    p.add_argument("--demo-home", type=float, nargs=2, metavar=("LAT", "LON"),
                   help="with --demo: arm point the simulated UAV reports")
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--source", choices=["usb", "udp", "replay"],
                   help="telemetry source at start (default: the last one chosen in the page)")
    p.add_argument("--preset", choices=list(analysis.PRESETS) + list(analysis.OLD_NAMES), default="AUTO",
                   type=str.upper, help="precision selected when the page opens (can be changed there): AUTO or "
                   "CUSTOM; the old LOW, MID, HIGH and EXTREME open AUTO")
    p.add_argument("--no-los", action="store_true",
                   help="start with the line of sight off (route check only) for this run; config.ini is not changed")
    p.add_argument("--ground", choices=["fabdem", "copernicus"], default="fabdem",
                   help="ground height under city buildings (fabdem = bare earth, non-commercial licence)")
    p.add_argument("--window", action="store_true",
                   help="the standalone version: opens its own window and ends when it is closed (lighter than a browser)")
    args = p.parse_args()
    ee_setup.prefer_ipv4()   # before any network use: a broken IPv6 route must not hang anything
    if args.adsb_demo and not args.demo:
        p.error("--adsb-demo requires --demo")
    if args.adsb_live:
        if args.demo:
            p.error("--adsb-live cannot be used with --demo")
        lat, lon = args.adsb_live
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            p.error("--adsb-live requires valid latitude and longitude")
        live_adsb = LiveFeed((lat, lon))
    elif not args.demo:
        live_adsb = LiveFeed()   # default: around config.ini [adsb] airport, read again on each poll
    began = time.monotonic()
    while True:
        try:   # first of all: a second uavmap must not touch the files of the one that runs
            server = Server(("127.0.0.1", args.port), Handler)
            break
        except OSError as e:
            if args.window and window_app.running(args.port):   # started already: its window, that is all
                sys.exit(0 if window_app.run(args.port) else 1)
            if not args.window or time.monotonic() - began > 2 * END_S:   # (one that was closed just now ends in a moment)
                sys.exit(f"Port {args.port} is in use: uavmap is probably running already. Open http://127.0.0.1:{args.port}\n({e})")
            time.sleep(0.3)
    session_log.start(sys.argv[1:])
    window = window_app.start(args.port) if args.window else None   # at once: it waits for the answers
    args.preset = analysis.OLD_NAMES.get(args.preset, args.preset)   # the page lists AUTO and CUSTOM
    analysis.configure(args.preset, args.ground)
    print(f"uavmap {VERSION}, data in {DATA}")
    print("ADS-B: " + adsb_startup_text())
    print(f"preset {args.preset}, ground {args.ground}, city data: "
          + (analysis.CITY.source if analysis.CITY else "none (page: Building data)"))
    v, warnings = los_settings.get()
    print(f"line of sight: {'on' if los_on() else 'off'}; inside the city: {v['earthengine', 'inside_city']}; "
          f"adaptive rays: {'yes' if v['performance', 'adaptive_rays'] else 'no'}")
    for w in warnings:
        print("config.ini:", w)
    threading.Thread(target=lambda: print("Rays:", __import__("rays").describe(
        v["performance", "ray_device"])),
        daemon=True).start()

    global EE_OK
    if not args.fake_obstacles:
        # project ID: config.ini [earthengine] project (--project, UAVMAP_PROJECT win over it)
        ee_setup.move_old_file()
        project, where = ee_setup.project(args.project)
        EE["project"] = project
        try:
            ee_setup.init(project, test=False)   # quick, works offline; tested below; gives up after INIT_TIMEOUT_S
            EE_OK = True   # ground heights for the building data may be downloaded
            print(f"Earth Engine project {project} (from {where})" if project
                  else "Earth Engine: no project ID set (config.ini [earthengine] project)")
            threading.Thread(target=ee_test, daemon=True).start()
        except ee_setup.Problem as e:
            # Saved missions still work, e.g. in the field with no internet.
            EE["problem"] = str(e)
            print("Earth Engine unavailable:", e)
    start_city()
    threading.Thread(target=tidy_up, daemon=True).start()

    adsb_stop = threading.Event()
    adsb_worker = None
    if args.adsb_demo or live_adsb:
        target = live_adsb.run if live_adsb else adsb_feed.run_demo
        adsb_worker = threading.Thread(target=target, args=(adsb_stop,), daemon=True)
        adsb_worker.start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    mwp_feed.state["demo"] = args.demo
    radio_feed.mission_text = lambda: current   # recorder snapshots text and selected segment together
    radio_feed.start(args.source, demo=args.demo)
    trace_log.start()
    print("telemetry source:", "simulated" if args.demo else radio_feed.settings["source"])
    print(f"log of this session: {session_log.FILE}")
    print(highlight(f"open http://127.0.0.1:{args.port}"))
    import signal
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    try:
        if args.window and args.demo:
            threading.Thread(target=demo_flight, daemon=True).start()
        if window and window_app.run(args.port, window):
            pass   # closed: uavmap ends
        elif args.window:   # it could not be shown: the page does the same
            window_app.browser_instead(args.port)
        elif args.demo:
            demo_flight()
        else:
            threading.Event().wait()   # the radio reader runs in its own thread
    except KeyboardInterrupt:
        pass
    except Exception:   # said before it ends (os._exit below ends it without a word)
        traceback.print_exc()
    finally:   # nothing of uavmap may stay behind
        last = threading.Timer(END_S, os._exit, (0,))   # whatever still waits then (a network that does not answer)
        last.daemon = True
        last.start()
        server.shutdown()
        stop_pools()
        for proc in multiprocessing.active_children():   # a building import
            proc.terminate()
        video_feed.VIDEO.stop(wait=True)   # frees the Wi-Fi card
        adsb_stop.set()
        if adsb_worker:
            adsb_worker.join(1)   # it may wait for a network
            diagnostics.close()
        # files are written atomically, so nothing is lost by not waiting on the other pools
        SAVER.shutdown(wait=True)   # a line of sight still being written: under a second
        session_log.stop()
        if sys.stdout:   # None in a Windows program without a console
            sys.stdout.flush()
        os._exit(0)


if __name__ == "__main__":
    main()
