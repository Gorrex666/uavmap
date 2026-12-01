#!/usr/bin/env python3
"""uavmap: mission check plus live telemetry straight from the radio
(USB or WiFi), no mwp needed.

  python3 app.py                                 # real obstacles, live telemetry
                                                 # (Earth Engine project: config.ini [earthengine])
  python3 app.py --fake-obstacles --demo         # try it with no accounts

Then open http://127.0.0.1:8766
"""
import argparse
import hashlib
import os
import json
import math
import threading
import sys
import time
import traceback
from http.server import ThreadingHTTPServer
from pathlib import Path

import analysis
import ee_setup
import feed as mwp_feed   # shared live state + /latest and /stream
import radio_feed
import trace_log

from paths import APP, DATA
from version import VERSION

CACHE = DATA / "missions"
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript"),
         "/leaflet.js": ("leaflet.js", "text/javascript"),
         "/leaflet.css": ("leaflet.css", "text/css"),
         "/uav.png": ("uav.png", "image/png"),
         "/favicon.ico": ("favicon.ico", "image/x-icon"),
         "/icon.svg": ("icons/uavmap-small.svg", "image/svg+xml"),
         "/panel": ("panel.html", "text/html; charset=utf-8"),
         "/panel.js": ("panel.js", "text/javascript"),
         "/panel.css": ("panel.css", "text/css"),
         "/images/layers.png": ("images/layers.png", "image/png"),
         "/images/layers-2x.png": ("images/layers-2x.png", "image/png")}
args = None
TILES = None      # process pool drawing map tiles (keeps the server responsive)
PRE = None        # one low-priority process pre-drawing zoomed-out tiles
GROUND_FILE = None
files = threading.Lock()
RESULT_VERSION = 3   # bump when results gain new data, so old saved ones are recalculated   # cache file writes (analyses themselves run in parallel)
current = None   # last analyzed mission, used by the demo flight
los_progress = {"stage": None, "done": 0, "total": 0, "started": None}   # shown in the page


class Handler(mwp_feed.Handler):
    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass   # the browser cancelled a request (normal when panning the map)

    def start(self, content_type, status=200):
        # No cross-origin header: only this page may read the app.
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def reply(self, obj, status=200):
        self.start("application/json", status)
        self.wfile.write(json.dumps(obj).encode())

    def local(self):
        # Stops other web sites reaching the app through DNS tricks.
        ok = self.headers.get("Host") in (f"127.0.0.1:{args.port}", f"localhost:{args.port}")
        if not ok:
            self.send_error(403)
        return ok

    def do_GET(self):
        global current
        if not self.local():
            return
        if self.path in FILES:
            name, kind = FILES[self.path]
            self.start(kind)
            self.wfile.write((APP / "static" / name).read_bytes())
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
                if not analysis.CITY or not (0 <= z <= 22):
                    raise ValueError
            except ValueError:
                return self.send_error(404)
            body, final = tile(z, x, y)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            # the page asks with ?v=<tile_key()>, which changes with the data or the drawing,
            # so a finished tile can stay in the browser; heights above ground (no ground
            # grid yet) must not
            self.send_header("Cache-Control", "max-age=31536000, immutable" if final else "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/city_cover":
            self.reply(city_cover())
        elif self.path.startswith("/api/city_at?"):
            from urllib.parse import parse_qs
            q = parse_qs(self.path.split("?", 1)[1])
            try:
                lat, lon = float(q["lat"][0]), float(q["lon"][0])
            except (KeyError, ValueError):
                return self.reply({"error": "lat and lon needed"}, 400)
            import city
            self.reply(city.building_at(analysis.CITY, lon, lat) if analysis.CITY
                       else {"h": None, "ground": None, "asl": None})
        elif self.path == "/api/info":
            self.reply({"preset": args.preset, "presets": list(analysis.PRESETS), "ground": analysis.GROUND,
                        "city": analysis.CITY.source if analysis.CITY else None,
                        "ground_grid": bool(analysis.CITY and analysis.CITY.ground),
                        "tiles": tile_key() if analysis.CITY else None, "version": VERSION,
                        "fake": args.fake_obstacles, "ee_problem": EE["problem"]})
        elif self.path == "/api/telemetry":
            self.reply(radio_feed.info())
        elif self.path == "/api/los_progress":
            p = dict(los_progress)
            p["seconds"] = round(time.time() - p["started"]) if p["started"] and p["stage"] else 0
            self.reply(p)
        elif self.path == "/api/recordings":
            self.reply(radio_feed.list_recordings())
        elif self.path.startswith("/api/recording_mission?"):
            from urllib.parse import parse_qs
            name = parse_qs(self.path.split("?", 1)[1]).get("name", [""])[0]
            self.reply({"mission": radio_feed.recording_mission(name)})
        elif self.path == "/api/missions":
            out = []
            for f in sorted((f for f in CACHE.glob("*.json") if not f.name.endswith(".los.json")),
                            key=lambda f: -f.stat().st_mtime):
                m = json.loads(f.read_text())
                out.append({"id": f.stem, "label": "%s  %.2f km  %d WPs  %s" % (
                    time.strftime("%Y-%m-%d %H:%M", time.localtime(f.stat().st_mtime)),
                    m["total"] / 1000, len(m["wps"]), {"LITE": "LOW", "BALANCED": "MID", "PRECISE": "HIGH"}.get(m.get("preset"), m.get("preset", "?")))})
            self.reply(out)
        elif self.path.startswith("/api/mission/"):
            key = self.path.rsplit("/", 1)[1]
            f = CACHE / f"{key}.json"
            if not (key.isalnum() and f.is_file()):
                return self.reply({"error": "Not found"}, 404)
            current = json.loads(f.read_text())
            los = CACHE / f"{key}.los.json"
            if los.is_file():
                current["los"] = json.loads(los.read_text())
            self.reply(current)
        else:
            super().do_GET()   # /latest and /stream

    def do_POST(self):
        tok = trace_log.begin(self.path)   # timed in logs/trace_*.jsonl (config.ini [debug] trace)
        try:
            self._do_post()
        finally:
            trace_log.end(tok)

    def _do_post(self):
        global current
        if not self.local():
            return
        if (self.path not in ("/api/analyze", "/api/los", "/api/telemetry", "/api/replay",
                              "/api/mission_edit", "/api/mission_export", "/api/trace")
                or self.headers.get("Content-Type") != "application/json"):
            return self.send_error(404)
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
            result = compute(self.path, body)
            if self.path == "/api/analyze":
                current = result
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


_cover = {}


def city_cover():
    """Map squares (about 250 m) fully inside the city data: the square and all 8
    neighbours have city buildings. The page hides lower-priority building layers there
    (config.ini [map] building_layers). Squares at the edge of the data are not listed,
    so other data still shows along the border."""
    c = analysis.CITY
    if not c:
        return {"cell": None, "cells": []}
    if "v" not in _cover:
        cells = sorted(xy for xy in c.cover
                       if all((xy[0] + i, xy[1] + j) in c.cover for i in (-1, 0, 1) for j in (-1, 0, 1)))
        _cover["v"] = {"cell": c.cell, "cells": cells}
    return _cover["v"]


def compute(path, body):
    """Route check (/api/analyze) or line of sight (/api/los), reusing saved results.
    The same mission, home, precision and data always give the same result."""
    text = body["mission"]
    analysis.set_preset(body.get("preset") or args.preset)   # this thread only
    wps = analysis.parse_mission(text)
    home = body.get("home")
    hp = analysis.choose_home(text, wps, home)
    city = [analysis.CITY.source, list(analysis.CITY.bbox)] if analysis.CITY else None
    # the preset values, not just its name: changed settings must not reuse old results
    key = json.dumps([RESULT_VERSION, wps, analysis.P.name(), analysis.PRESETS[analysis.P.name()], analysis.GROUND, city,
                      round(hp["lat"], 6), round(hp["lon"], 6)])
    stem = hashlib.sha1(key.encode()).hexdigest()[:16]
    f = CACHE / (stem + (".json" if path == "/api/analyze" else ".los.json"))
    save = not args.fake_obstacles   # never save made-up heights
    if save and f.is_file():
        result = json.loads(f.read_text())
        if path == "/api/los" and "rays" not in result:
            result = None
    else:
        result = None
    if result is None:
        if not args.fake_obstacles and EE["problem"]:
            ee_test()   # try again: the internet may be back, or the sign-in done meanwhile
            if EE["problem"]:
                raise ee_setup.Problem(EE["problem"] + " (Saved missions still work.)")
        if path == "/api/analyze":
            t0 = time.time()
            if home:
                print(f"Analyzing from home {home.get('src', '?')} {float(home['lat']):.6f}, {float(home['lon']):.6f} ...")
            result = analysis.analyze(text, fake=args.fake_obstacles, home=home)
            if home:
                print(f"Analysis done in {time.time() - t0:.0f} s")
            result["text"] = text
        else:
            t0 = time.time()
            los_progress.update(stage="starting", done=0, total=0, started=t0)

            def note(stage, done, total):
                los_progress.update(stage=stage, done=done, total=total)
            try:
                result = analysis.line_of_sight(text, fake=args.fake_obstacles, home=home, progress=note)
            finally:
                los_progress.update(stage=None)
            print(f"Line of sight: {len(result['rays'])} rays in {time.time() - t0:.0f} s")
        if save:
            with files:
                CACHE.mkdir(exist_ok=True)
                tmp = f.with_suffix(".tmp")
                tmp.write_text(json.dumps(result))
                tmp.replace(f)
    result["home_pt"]["src"] = hp["src"]   # same spot, maybe chosen another way
    return result


def demo_flight():
    """Simulated UAV flying the loaded mission (relative-to-home altitudes)."""
    d = 0.0
    while True:
        time.sleep(0.2)
        m = current
        if not m:
            continue
        pts, wps = m["pts"], m["wps"]
        d = (d + 40) % m["total"] if m["total"] else 0
        i = next((n for n, p in enumerate(pts) if p["d"] >= d), len(pts) - 1)
        p, q = pts[max(i - 1, 0)], pts[i]
        t = (d - p["d"]) / (q["d"] - p["d"]) if q["d"] > p["d"] else 0
        a, b = wps[q["leg"]], wps[q["leg"] + 1]
        home = m["home"] or 0   # ground height at home
        asl = [w["alt"] if w["p3"] & 1 else home + w["alt"] for w in (a, b)]
        alt = asl[0] + (asl[1] - asl[0]) * q["t"]
        mwp_feed.position(p["lat"] + (q["lat"] - p["lat"]) * t,
                          p["lon"] + (q["lon"] - p["lon"]) * t, round(alt))
        course = math.degrees(math.atan2(b["lon"] - a["lon"], b["lat"] - a["lat"])) % 360
        hp = m.get("home_pt") or wps[0]
        demo_t = time.time()
        mwp_feed.publish(speed_ms=200, course_deg=int(course), sats=14, fix=3,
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


def tile_key():
    """Changes whenever the city tiles would look different: drawing version, ground source,
    building data. The page puts it in the tile address, so the browser never shows old ones."""
    import city
    c = analysis.CITY
    data = json.dumps([c.source, list(c.bbox)]) if c else ""
    return f"{city.TILE_VERSION}-{tile_kind() or 'none'}-{hashlib.sha1(data.encode()).hexdigest()[:8]}"


def tile_kind():
    """Folder for saved tiles, or None while there are no ground heights."""
    if args.fake_obstacles:
        return "fake"
    return args.ground if GROUND_FILE else None


def tile(z, x, y):
    """PNG for a city tile: saved copy if drawn before, else drawn in a worker."""
    import city
    kind = tile_kind()
    f = city.tile_dir(kind) / str(z) / str(x) / f"{y}.png" if kind else None
    if f and f.is_file():
        return f.read_bytes(), True
    body = TILES.submit(city.render_tile, z, x, y, GROUND_FILE, args.fake_obstacles).result()
    if f:
        save_tile(f, body)
    return body, bool(f)


def save_tile(f, body):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"{f.stem}.{threading.get_ident()}.tmp")
    tmp.write_bytes(body)
    tmp.replace(f)


def predraw():
    """Draw the zoomed-out city tiles once, at low priority, and save them."""
    import city
    kind = tile_kind()
    if not kind:
        return
    todo = [t for t in city.tiles_covering(analysis.CITY)
            if not (city.tile_dir(kind) / str(t[0]) / str(t[1]) / f"{t[2]}.png").is_file()]
    if not todo:
        return
    print(f"Drawing {len(todo)} city map tiles in the background (once)…")
    t0 = time.time()
    for z, x, y in todo:
        f = city.tile_dir(kind) / str(z) / str(x) / f"{y}.png"
        if not f.is_file():   # the page may have asked for it meanwhile
            save_tile(f, PRE.submit(city.render_tile, z, x, y, GROUND_FILE, args.fake_obstacles).result())
    print(f"City map tiles ready ({time.time() - t0:.0f} s).")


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
        elif path.exists():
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


def ee_test():
    """One small Earth Engine request at start, so a wrong project or sign-in shows at once
    (in the terminal and the page) instead of at the first new mission."""
    EE["project"] = ee_setup.project(args.project)[0]   # config.ini may have been fixed meanwhile
    try:
        ee_setup.init(EE["project"])   # Initialize again (cheap) + one small request
        if EE["problem"]:
            print("Earth Engine: OK now")
        EE["problem"] = None
    except ee_setup.Problem as e:
        EE["problem"] = str(e)
        print("Earth Engine:", e)


def main():
    global args
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--project", help="Google Cloud project registered for Earth Engine "
                   "(default: config.ini [earthengine] project)")
    p.add_argument("--demo", action="store_true", help="simulated UAV instead of the radio")
    p.add_argument("--fake-obstacles", action="store_true", help="made-up heights, no Earth Engine")
    p.add_argument("--demo-home", type=float, nargs=2, metavar=("LAT", "LON"),
                   help="with --demo: arm point the simulated UAV reports")
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--source", choices=["usb", "udp", "replay"],
                   help="telemetry source at start (default: the last one chosen in the page)")
    p.add_argument("--preset", choices=list(analysis.PRESETS), default="MID",
                   help="preset selected when the page opens (can be changed there)")
    p.add_argument("--ground", choices=["fabdem", "copernicus"], default="fabdem",
                   help="ground height under city buildings (fabdem = bare earth, non-commercial licence)")
    args = p.parse_args()
    analysis.configure(args.preset, args.ground)
    print(f"uavmap {VERSION}, data in {DATA}")
    print(f"preset {args.preset}, ground {args.ground}, city data: "
          + (analysis.CITY.source if analysis.CITY else "not installed (see build_city.py)"))

    ee_ok = False
    if not args.fake_obstacles:
        # project ID: --project, UAVMAP_PROJECT, config.ini [earthengine] project, project_id.txt
        project, where = ee_setup.project(args.project)
        EE["project"] = project
        try:
            ee_setup.init(project, test=False)   # quick, works offline; tested below
            ee_ok = True
            print(f"Earth Engine project {project} (from {where})" if project
                  else "Earth Engine: no project ID set (config.ini [earthengine] project)")
            threading.Thread(target=ee_test, daemon=True).start()
        except ee_setup.Problem as e:
            # Saved missions still work, e.g. in the field with no internet.
            EE["problem"] = str(e)
            print("Earth Engine unavailable, saved missions only:", e)
    if analysis.CITY:
        global TILES, PRE
        import city
        from concurrent.futures import ProcessPoolExecutor
        from multiprocessing import get_context
        ctx = get_context("spawn")   # clean workers, no copied database connections
        TILES = ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 1), mp_context=ctx,
                                    initializer=city.worker_init)
        PRE = ProcessPoolExecutor(1, mp_context=ctx, initializer=city.lower_priority)
        TILES.submit(city.warm)   # start the workers now, not at the first tile
        path = city.ground_path(args.ground)
        if path.exists() and not args.fake_obstacles:   # quick: load now
            load_ground_now(path)
        threading.Thread(target=load_ground, args=(ee_ok,), daemon=True).start()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"open http://127.0.0.1:{args.port}")
    mwp_feed.state["demo"] = args.demo
    radio_feed.mission_text = lambda: (current or {}).get("text")   # saved with each flight recording
    radio_feed.start(args.source, demo=args.demo)
    trace_log.start()
    print("telemetry source:", "simulated" if args.demo else radio_feed.settings["source"])
    import signal
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    try:
        if args.demo:
            demo_flight()
        else:
            threading.Event().wait()   # the radio reader runs in its own thread
    except KeyboardInterrupt:
        pass
    finally:   # stop the tile workers with the app
        for pool in (TILES, PRE):
            if pool:
                pool.shutdown(wait=False, cancel_futures=True)
                for proc in list((getattr(pool, "_processes", None) or {}).values()):
                    proc.terminate()
        # files are written atomically, so nothing is lost by not waiting on the pools
        sys.stdout.flush()
        os._exit(0)


if __name__ == "__main__":
    main()
