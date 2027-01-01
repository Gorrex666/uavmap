"""The standalone window: uavmap's side of it (lib/window_app.py) and the program itself (native/window).

- its numbers are the page's own (static/app.js, through test/window_page.js; needs node);
- it is started with a made-up flight and goes through its menus, map and video, without a screen when there is none.
Both need the program for this system: in the repository for Linux, else native/window/build.py makes it."""
import html
import http.client
import http.server
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import zlib
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

import numpy as np

import libpath
import analysis
import los_profiles
import window_app

ROOT = libpath.ROOT
PROGRAM = window_app.program()


class ViewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "view.json"
        self.view = window_app.View(self.file)

    def test_kept_and_counted(self):
        rev = self.view.set({"margin": 25, "mission": {"mission": "<mission/>", "mission_no": 2}})
        self.assertGreater(rev, 1)
        self.assertEqual(self.view.set({"margin": 25}), rev)             # nothing new
        self.assertEqual(self.view.set({"window": {"zoom": 14}}), rev)   # the window's own place: nobody else's business
        self.assertGreater(self.view.set({"home_alt": None, "target": {"lat": 1, "lon": 2}}), rev)
        again = window_app.View(self.file)
        self.assertEqual(again.data["mission"]["mission_no"], 2)
        self.assertEqual(again.data["window"], {"zoom": 14})
        self.assertIsNone(again.data["home_alt"])

    def test_wrong_values(self):
        for bad in ({"margin": "9"}, {"margin": True}, {"other": 1}, {"mission": {"text": ""}}, [], {"target": 5}):
            with self.assertRaises(ValueError):
                self.view.set(bad)
        self.file.write_text('{"margin": "x", "radio": 1, "mission": []}', encoding="utf-8")
        self.assertEqual(window_app.View(self.file).data, {"radio": 1})
        self.file.write_text("[1]", encoding="utf-8")
        self.assertEqual(window_app.View(self.file).data, {})

    def test_the_window_gets_it_once(self):
        with patch.object(window_app, "VIEW", self.view):
            rev = self.view.set({"margin": 5})
            self.assertEqual(window_app.answer(-1, {"version": "x"}), {"version": "x", "rev": rev, "view": {"margin": 5}})
            self.assertNotIn("view", window_app.answer(rev, {}))


class Answer:
    def __init__(self, body):
        self.body = body

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


class SquaresTest(unittest.TestCase):
    PNG = b"\x89PNG\r\n\x1a\n picture"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.squares = window_app.Squares("streets", 60, Path(tmp.name))

    def test_kept_for_offline(self):
        asked = []
        with patch.object(window_app.urllib.request, "urlopen", lambda r, timeout: asked.append(r) or Answer(self.PNG)):
            self.assertEqual(self.squares.get(14, 5, 6, window_app.STREETS), self.PNG)
        self.assertEqual(asked[0].full_url, "https://tile.openstreetmap.org/14/5/6.png")
        self.assertRegex(asked[0].get_header("User-agent"), r"^uavmap/[\d.]+$")   # nothing about the user
        with patch.object(window_app.urllib.request, "urlopen", side_effect=OSError("no internet")) as gone:
            self.assertEqual(self.squares.get(14, 5, 6, window_app.STREETS), self.PNG)
            f = self.squares.folder / "14" / "5" / "6.png"
            os.utime(f, (time.time() + 3600,) * 2)   # kept before the clock was set back
            self.assertEqual(self.squares.get(14, 5, 6, window_app.STREETS), self.PNG)
            self.assertEqual(gone.call_count, 0)
            # an old one: asked again, and used without an answer
            os.utime(f, (time.time() - 90 * 86400,) * 2)
            self.assertEqual(self.squares.get(14, 5, 6, window_app.STREETS), self.PNG)
            for _ in range(3):
                with self.assertRaises(OSError):
                    self.squares.get(14, 7, 7, window_app.STREETS)
            self.assertEqual(gone.call_count, 2)   # each once, not at every question

    def test_only_pictures(self):
        with patch.object(window_app.urllib.request, "urlopen", lambda r, timeout: Answer(b"<html>sign in to this WiFi")):
            with self.assertRaises(OSError):
                self.squares.get(3, 1, 1, window_app.STREETS)
        self.assertEqual(list(self.squares.folder.glob("*/*/*")), [])

    def test_not_more_than_the_limit(self):
        for i in range(10):
            f = self.squares.folder / "9" / "1" / f"{i}.png"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x" * 100)
            os.utime(f, (1e9 + i, 1e9 + i))
        self.squares.LIMIT = 450
        self.squares.tidy()
        self.assertEqual(sorted(f.name for f in self.squares.folder.glob("*/*/*")), ["6.png", "7.png", "8.png", "9.png"])


class EndTest(unittest.TestCase):
    """uavmap ends when its window is closed, unless another window is still open. Nothing of it stays behind."""
    def setUp(self):
        p = patch.multiple(window_app, WAIT_S=0.5, CONNECTED=[0], ASKED=[0.0])
        p.start()
        self.addCleanup(p.stop)

    def run_window(self, code="print('window: hello')"):
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        began = time.monotonic()
        with patch("builtins.print") as say:
            open_ = window_app.run(1, p)
        return open_, time.monotonic() - began, [str(c.args[0]) for c in say.call_args_list]

    def test_closed(self):
        open_, _, said = self.run_window()
        self.assertTrue(open_)
        self.assertIn("window: hello", said)

    def test_could_not_be_shown(self):
        open_, _, said = self.run_window("print('window: no screen'); raise SystemExit(2)")
        self.assertFalse(open_)
        self.assertIn("window: no screen", said)

    def test_another_window_is_open(self):
        for s in (0.25, 0.6, 0.95, 1.3):   # it asks every second or two
            threading.Timer(s, window_app.answer, (-1, {})).start()
        open_, took, said = self.run_window()
        self.assertTrue(open_)
        self.assertGreater(took, 1.5)
        self.assertEqual(sum("uavmap goes on" in s for s in said), 1)

    def test_a_forgotten_page_does_not_keep_it_running(self):
        window_app.connected(True)
        open_, took, _ = self.run_window()
        self.assertTrue(open_)
        self.assertLess(took, 5)

    def left_behind(self, how):
        """The workers that draw map squares, after an app that ended like this -> those still there."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:   # (one left behind holds "said")
            f = Path(folder) / "small_app.py"
            f.write_text(f"""import os, sys
sys.path[:0] = [{str(ROOT)!r}, {str(ROOT / "lib")!r}]
if __name__ == "__main__":
    import app, city
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    app.TILES = ProcessPoolExecutor(2, mp_context=get_context("spawn"), initializer=city.worker_init)
    for t in [app.TILES.submit(city.warm) for _ in range(8)]:
        t.result()
    print("pids", *app.TILES._processes, flush=True)
    {how}
    os._exit(0)
""", encoding="utf-8")
            with open(Path(folder) / "said", "w+") as said:   # not a pipe: a worker left behind would hold it
                subprocess.run([sys.executable, "-W", "ignore", f], env={**os.environ, "UAVMAP_DATA": folder}, stdout=said, stderr=said, timeout=60, check=True)
                said.seek(0)
                pids = [int(p) for p in re.search(r"pids (.*)", said.read())[1].split()]
            self.assertTrue(pids)
            end = time.monotonic() + 8
            while (left := [p for p in pids if alive(p)]) and time.monotonic() < end:
                time.sleep(0.2)
        return left

    def test_no_worker_stays_when_the_app_is_closed(self):
        self.assertEqual(self.left_behind("app.stop_pools()"), [])

    def test_no_worker_stays_when_the_app_is_killed(self):
        self.assertEqual(self.left_behind("pass"), [])


def alive(pid):
    if os.name == "nt":
        return f'"{pid}"' in subprocess.run(["tasklist", "/FO", "CSV", "/NH", "/FI", f"PID eq {pid}"], stdout=subprocess.PIPE, text=True).stdout
    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], stdout=subprocess.PIPE, text=True).stdout.strip()[:1] not in ("", "Z")


def shapes_of(text):
    """The silhouettes of adsb_icons.js / adsb.js in the short form of native/window/aircraft.c."""
    out = {}
    for name, body in re.findall(r"(\w+): `(.*?)`", re.sub(r"(?m)^\s*//.*$", "", text), re.S):
        parts = []
        for kind, rest in re.findall(r"<(path|rect|circle)\b(.*?)/>", body, re.S):
            a = dict(re.findall(r'([\w-]+)="(.*?)"', rest, re.S))
            thin, at = a.get("class") == "line", lambda *k: " ".join(a.get(x, "0") for x in k)
            if kind == "path":
                parts.append(("L " if thin else "P ") + re.sub(r"\s+", " ", a["d"]).strip())
            elif kind == "rect":
                parts.append(("S " if thin else "D " if "fill" in a else "R ") + at("x", "y", "width", "height", "rx"))
            else:
                parts.append("C " + at("cx", "cy", "r"))
        out[name] = "|".join(parts)
    return out


@unittest.skipUnless(window_app.SOURCES.is_dir(), "without the sources of the window")
class SourcesTest(unittest.TestCase):
    def test_aircraft_look_as_on_the_page(self):
        page = shapes_of((ROOT / "static/adsb_icons.js").read_text(encoding="utf-8"))
        page.update(shapes_of((ROOT / "static/adsb.js").read_text(encoding="utf-8").split("const SYMBOLS")[1].split("function bool")[0]))
        here = dict(re.findall(r'^  \{"(\w+)", "([^"]+)"\},$', (window_app.SOURCES / "aircraft.c").read_text(encoding="utf-8"), re.M))
        self.assertEqual(here, page)

    def test_the_left_panel_has_what_the_page_has(self):
        """Every section, setting, choice and button of the page's left panel, by its name (the user's choice: the same menu in both)."""
        page = (ROOT / "static/index.html").read_text(encoding="utf-8")
        page = page[page.index('<label for="saved"'):page.index('<div id="savebar"')]
        found = re.findall(r'<summary>([^<]+)|<label for="\w+">([^<]+)|<label class="chk"[^>]*>(?:<input[^>]*>)?([^<]+)|<button[^>]*>([^<]+)|'
                           r'</span></span>([^<]+)|<option[^>]*>([^<]+)|<div class="dsrow"><span>([^<]+)', page)
        names = [html.unescape(next(x for x in n if x)).strip() for n in found]
        self.assertGreater(len(names), 60)
        here = "".join(f.read_text(encoding="utf-8") for f in window_app.SOURCES.glob("*.c"))
        self.assertEqual([n for n in names if n not in here], [])
        sections = re.findall(r'<details class="sec"[^>]*><summary>([^<]+)', page)
        self.assertEqual(re.findall(r'section\(&f, \d, "([^"]+)"', here)[1:], [html.unescape(s) for s in sections])   # the first one: Mission

    @unittest.skipUnless(sys.platform.startswith("linux") and os.uname().machine == "x86_64", "the one in the repository is for 64-bit Linux")
    def test_the_program_in_the_repository_is_made_from_these_sources(self):
        self.assertIsNotNone(PROGRAM, "python3 native/window/build.py linux-x86_64, and commit the program")
        said = subprocess.run([PROGRAM, "--version"], stdout=subprocess.PIPE, text=True, timeout=20).stdout
        self.assertEqual(said.strip(), f"built-from-{window_app.stamp()}")


def numbers_of(first):
    """The names of an enum in ui.h -> their numbers."""
    names = re.search(r"enum \{ (" + first + r".*?) \};", re.sub(r"//.*", "", (window_app.SOURCES / "ui.h").read_text(encoding="utf-8")), re.S)[1]
    out, n = {}, -1
    for name in names.split(","):
        name, _, same = (x.strip() for x in name.partition("="))
        n = out[same] if same else n + 1
        out[name] = n
    return out


def steps_text(text):
    """Steps for the window, with the names of buttons and fields as numbers."""
    number = {**numbers_of("A_NONE"), **numbers_of("F_NONE")}
    return re.sub(r"\b[AF]_[A-Z_]+\b", lambda m: str(number[m[0]]), text)


def city(folder):
    """Some made-up buildings along the demo flight's route."""
    feats = []
    for i in range(60):
        for j in range(45):
            x, y, h = -58.4175 + i * .00025, -34.5735 + j * .00022, (6, 9, 12, 15, 48, 9, 21)[(i * 7 + j * 3) % 7]
            if (i + j) % 5:
                ring = [[x + a, y + b] for a, b in ((0, 0), (.00016, .00003), (.00013, .00014), (-.00003, .00011), (0, 0))]
                feats.append({"type": "Feature", "properties": {"height": h}, "geometry": {"type": "Polygon", "coordinates": [ring]}})
    f = folder / "city.geojson"
    f.write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    env = {**os.environ, "UAVMAP_DATA": str(folder)}
    subprocess.run([sys.executable, ROOT / "lib/build_city.py", f, "--source", "Example city"], env=env, check=True,
                   stdout=subprocess.DEVNULL, timeout=120)


def as_after_an_edit(data):
    """A line of sight with its rays in another order: those of the check before come first, then the new ones."""
    r = los_profiles.unpack(data)
    [(ids, block)] = r["prof"].parts
    n = len(ids)
    rows = [np.arange(n)[k] for k in (slice(n // 3, None, 2), slice(0, n // 3), slice(n // 3 + 1, None, 2))]
    r["prof"] = los_profiles.Profiles(r["prof"].bin_m, [(ids[k], block.take(k)) for k in rows])
    return b"".join(bytes(b) for b in los_profiles.pack(r))


def colours(f):
    """How many colours a BMP of the window has, and its size."""
    b = f.read_bytes()
    at, w, h, bits = struct.unpack_from("<I", b, 10)[0], *struct.unpack_from("<ii", b, 18), struct.unpack_from("<H", b, 28)[0]
    n = bits // 8
    return len({b[i:i + 3] for i in range(at, len(b) - n, n * 7)}), (w, abs(h)), zlib.crc32(b)


def png(w, h, rgba):
    """A picture of one colour."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\0" + bytes(rgba) * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class Between:
    """Between the window and uavmap: writes down what the window asks for (`asked`: path, from, to), and answers map
    squares only after `late` s. Streets are made up here (never from the internet)."""
    STREETS = png(256, 256, (90, 90, 90, 255))

    def __init__(self, port, late):
        self.asked, lock, me = [], threading.Lock(), self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"   # the answer ends with the connection: also /stream

            def log_message(self, *a):
                pass

            def go(self):
                n, start = int(self.headers.get("Content-Length") or 0), time.monotonic()
                body = self.rfile.read(n) if n else None
                try:
                    if self.path.split("?")[0].endswith(".png"):
                        time.sleep(late)
                    if self.path.startswith("/basemap/"):
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(me.STREETS)))
                        self.end_headers()
                        self.wfile.write(me.STREETS)
                        return
                    to = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
                    to.request(self.command, self.path, body, {k: v for k, v in self.headers.items() if k.lower() not in ("connection", "host")})
                    a = to.getresponse()
                    self.send_response(a.status)
                    for k, v in a.getheaders():
                        if k.lower() not in ("connection", "keep-alive", "transfer-encoding"):
                            self.send_header(k, v)
                    self.end_headers()
                    while True:
                        b = a.read1(65536)
                        if not b:
                            break
                        self.wfile.write(b)
                        self.wfile.flush()
                except OSError:   # the window went
                    pass
                finally:
                    with lock:
                        me.asked.append((self.path, start, time.monotonic()))
            do_GET = do_POST = go

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class WithApp(unittest.TestCase):
    """uavmap runs behind these, with a small city."""
    FAKE = True  # made-up heights; no: everything as with Earth Engine (pretend_ee.py)
    WAITS = ()   # some of its answers come this late (s), by chance but always the same (pretend_ee.py)

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.folder = Path(cls.tmp.name)
        city(cls.folder)
        video = f"[video]\nenabled = yes\nprogram = {ROOT / 'test' / 'fake_video.py'}\nstats = yes\n" if not window_app.WINDOWS else ""
        (cls.folder / "config.ini").write_text("[adsb]\nenabled = no\n" + video, encoding="utf-8")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        program = [ROOT / "app.py", "--fake-obstacles"] if cls.FAKE else [ROOT / "test" / "pretend_ee.py"]
        cls.app = subprocess.Popen([sys.executable, *program, "--port", str(cls.port)], stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                                   env={**os.environ, "UAVMAP_DATA": cls.tmp.name, "UAVMAP_LATE": " ".join(map(str, cls.WAITS))})
        cls.addClassCleanup(cls.stop)
        for _ in range(120):
            if window_app.running(cls.port):
                return
            time.sleep(0.25)
        raise RuntimeError("uavmap did not start")

    @classmethod
    def stop(cls):
        cls.app.terminate()
        cls.app.wait(20)

    def post(self, path, body):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=60) as a:
            return a.read()

    def screen(self):
        """A screen for the window: Xvfb where there is one, else SDL's own that shows nothing."""
        env = dict(os.environ)
        if window_app.WINDOWS:
            return env
        env.pop("WAYLAND_DISPLAY", None)
        if shutil.which("Xvfb"):
            r, w = os.pipe()
            x = subprocess.Popen(["Xvfb", "-displayfd", str(w), "-screen", "0", "1400x900x24", "-nolisten", "tcp"], pass_fds=(w,), stderr=subprocess.DEVNULL)
            self.addCleanup(lambda: (x.terminate(), x.wait(10)))
            os.close(w)
            with os.fdopen(r) as said:
                env["DISPLAY"] = ":" + said.readline().strip()
        else:
            env["SDL_VIDEODRIVER"] = "dummy"
        return env

    def steps(self, text, env, port=None):
        f = self.folder / "steps.txt"
        f.write_text(text, encoding="utf-8")
        r = subprocess.run([PROGRAM, "--port", str(port or self.port), "--steps", f], cwd=self.folder, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, timeout=90)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:])
        self.assertEqual(r.stdout, "")   # it says nothing when all is well

    def missions(self):
        """New mission, waypoints added, moved, changed, put in and deleted, a re-check and Save mission, all in the window."""
        env = self.screen()
        self.post("/api/view", {"window": {"side": 1, "open": 0, "lat": -34.57, "lon": -58.41, "zoom": 14, "scope": 0, "hud_folded": 1}})
        start, new, changed = self.folder / "start.mission", self.folder / "new.mission", self.folder / "changed.mission"
        self.steps(steps_text(f"""size 1280 800\nwait 3\nclick 700 420 3\npress A_NEW_AT 0\nwait .3\nkey Return\nwait 1\npress A_WP_FOLD 0\nkey Escape
save {self.folder / "never.mission"}\nwait .3\ntwice 740 180\nwait .3\ntwice 860 350\nwait .3\nkey Escape\nsave {start}\nwait 3\nshot made.bmp
wpdrag 1 40 60\nwait .3\nwp 1\nwait .2\npress A_WP_STEP 5\npress A_FIELD F_WP_SPEED\ntype 7.5\npress A_SELECT F_WP_TYPE\npress A_OPTION 1\nwait .2
press A_FIELD F_WP_HOLD\nkey End\nkey Backspace\nkey Backspace\nkey Backspace\ntype 45\nkey Return\nwait .2\nsave {new}\nwait .5
press A_WP_INS 1\nwait .3\npress A_FIELD F_WP_ALT\nkey End\nkey Backspace\nkey Backspace\nkey Backspace\ntype 90\npress A_WP_GO 3\nwait .3
press A_WP_DEL 0\nwait .3\nkey Escape\nsave {changed}\nwait 1\nshot changed.bmp\nquit\n"""), env)

        def points(f):
            _, wps, _ = analysis.read_route(f.read_text(encoding="utf-8"))
            items = [n for n in ElementTree.fromstring(f.read_text(encoding="utf-8")) if n.get("action")]
            return wps, items
        self.assertFalse((self.folder / "never.mission").exists())   # one waypoint is no route
        one, _ = points(start)
        two, items = points(new)
        three, _ = points(changed)
        self.assertEqual((len(one), len(two), len(three)), (3, 3, 3))
        self.assertEqual({w["alt"] for w in one}, {one[0]["alt"]})   # new ones at the height of the one before
        self.assertLess(two[1]["lat"], one[1]["lat"])                # dragged down and to the right
        self.assertGreater(two[1]["lon"], one[1]["lon"])
        self.assertEqual((two[0], two[2]), (one[0], one[2]))
        self.assertEqual(two[1]["alt"], one[1]["alt"] + 5)
        self.assertEqual((items[1].get("action"), items[1].get("parameter1"), items[1].get("parameter2")), ("POSHOLD_TIME", "45", "750"))
        self.assertEqual((three[1], three[2]["alt"]), (two[1], 90))   # the last one is gone, the new one stays
        made, after = (colours(self.folder / f"{n}.bmp") for n in ("made", "changed"))
        self.assertGreater(made[0], 100)
        self.assertNotEqual(made[2], after[2])


@unittest.skipUnless(PROGRAM, "no window for this system (native/window/build.py)")
class SlowTest(WithApp):
    """A slow computer: an answer that comes late must not bring back what was there before the last change."""
    FAKE, WAITS = False, (0, 0, .1, .4, 1.2, 3)

    def test_missions_are_made_and_changed(self):
        self.missions()


@unittest.skipUnless(PROGRAM, "no window for this system (native/window/build.py)")
class RealTest(WithApp):
    """As with real data: a check after an edit reuses the rays of the one before, and what was checked is saved."""
    FAKE = False

    def test_line_of_sight_after_an_edit(self):
        told = [self.folder / f"told{i}.txt" for i in range(6)]
        self.post("/api/view", {"window": {"open": 0, "scope": 0, "hud_folded": 1, "list": 0, "card": 0}})
        self.steps(steps_text(f"""size 1280 800\nopen {ROOT / "demo" / "demo_flight.mission"}\ntold {told[0]}
wpdrag 1 30 20\ntold {told[1]}\nwp 2\npress A_WP_INS 1\ntold {told[2]}\npress A_WP_DEL 0\ntold {told[3]}\nkey Escape
act A_CALC 0\ntold {told[4]}\nact A_SECTION 0\nact A_SECTION 0\nwait 1\nact A_SAVED 0\ntold {told[5]}\nquit\n"""), self.screen())
        rays = []
        for i, f in enumerate(told):
            with self.subTest(step=i):
                banner, line_of_sight, n = f.read_text(encoding="utf-8").splitlines()
                self.assertRegex(banner, "^(CLEAR|CAUTION|UNSAFE)")
                self.assertEqual(line_of_sight, "")
                self.assertGreater(int(n), 100)
                rays.append(int(n))
        self.assertGreater(len(set(rays)), 1)


@unittest.skipUnless(PROGRAM, "no window for this system (native/window/build.py)")
class ProgramTest(WithApp):
    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_the_measured_video_delay_is_the_pages(self):
        """Key D in the video window and the page's /delay: the same flashes and pictures, the same delay."""
        import random
        r = random.Random(3)
        for late, gap, noise in ((0, 40, 5), (137, 40, 30), (304, 20, 60), (900, 33.4, 10), (200, 40, None)):
            flips, seen, t, on = [], [], 1000.0, 0
            while t < 14000:
                on ^= 1
                flips.append([round(t, 2), on])
                t += 350 + r.random() * 550
            t = 1000.0
            while t < 14000:
                then = [f[1] for f in flips if f[0] <= t - late]
                seen.append([round(t, 2), 80 if noise is None else round(60 + 90 * (then[-1] if then else 0) + noise * (r.random() - .5), 3)])
                t += gap
            js = "const r=require('./static/delay.js').find(...JSON.parse(require('fs').readFileSync(0)));console.log(r.ms.toFixed(0),r.fit.toFixed(6),r.other.toFixed(6))"
            page = subprocess.run(["node", "-e", js], input=json.dumps([flips, seen]), stdout=subprocess.PIPE, text=True, cwd=ROOT, timeout=60, check=True).stdout.split()
            here = subprocess.run([PROGRAM, "--delay"], input="".join(f"{k} {a} {b}\n" for k, l in (("f", flips), ("p", seen)) for a, b in l),
                                  stdout=subprocess.PIPE, text=True, timeout=60, check=True).stdout.split()
            self.assertEqual(here[0], page[0], (late, gap))
            self.assertAlmostEqual(float(here[1]), float(page[1]), places=4)
            self.assertAlmostEqual(float(here[2]), float(page[2]), places=4)
            if noise is not None:
                self.assertLess(abs(float(here[0]) - late), gap / 2 + 8)

    def test_numbers_are_the_pages(self):
        joined = beside = 0   # obstacles of several buildings, numbers beside a part that would hit one
        low = "".join(f'<missionitem no="{k}" action="WAYPOINT" lat="{lat}" lon="{lon}" alt="25" parameter1="0" parameter2="0" parameter3="0" flag="{165 if k == 3 else 0}"/>'
                      for k, (lat, lon) in enumerate(((-34.5690, -58.4180), (-34.5640, -58.4030), (-34.5735, -58.4030)), 1))
        for name in ("demo/demo_flight.mission", "test/close_waypoints.mission", "low"):   # low: behind one tower after the other
            text = f'<?xml version="1.0"?><mission>{low}</mission>' if name == "low" else (ROOT / name).read_text(encoding="utf-8")
            body = {"mission": text, "preset": "AUTO", "mission_no": 1}
            check, los = self.folder / "a.check", self.folder / "a.los"
            check.write_bytes(self.post("/api/analyze", body))
            los.write_bytes(self.post("/api/los", {**body, "alt_mode": "auto", "home_alt": None, "home_ground": None, "page": "test"}))
            mixed = self.folder / "mixed.los"
            mixed.write_bytes(as_after_an_edit(los.read_bytes()))
            for file, *choice in ((los, "city", 0, 10, "-", "auto"), (los, "ob", 1, 25, 31.5, "auto"), (los, "max", 2, 0, "-", "asl"), (mixed, "max", 0, 10, "-", "auto")):
                with self.subTest(mission=name, file=file.name, choice=choice):
                    words = [str(w) for w in (check, file, *choice, self.port)]
                    page = subprocess.run(["node", ROOT / "test/window_page.js", *words], stdout=subprocess.PIPE, timeout=120, check=True)
                    here = subprocess.run([PROGRAM, "--numbers", *words], stdout=subprocess.PIPE, timeout=60, check=True)
                    page, here = json.loads(page.stdout), json.loads(here.stdout)
                    self.assertGreater(len(page["clr"]), 100)
                    joined += len(page["tower_lat"]) - len(page["peak_len"])
                    beside += sum(map(any, zip(page["shift_x"], page["shift_y"])))
                    for key, want in page.items():
                        got, near = here[key], 0.01 if key == "bars" else 1e-5   # bars: 4 byte numbers, only drawn
                        a, b = (want, got) if isinstance(want, list) else ([want], [got])
                        self.assertEqual(len(a), len(b), key)
                        for i, (x, y) in enumerate(zip(a, b)):
                            if x != y:
                                self.assertTrue(isinstance(x, (int, float)) and isinstance(y, (int, float)) and abs(x - y) <= near, f"{key}[{i}]: page {x}, window {y}")
        self.assertGreater(joined, 0)
        self.assertGreater(beside, 0)

    def test_a_flight(self):
        env = self.screen()
        self.post("/api/demo_flight", {})
        time.sleep(1)
        self.post("/api/replay", {"action": "seek", "value": 60})
        menus = "\n".join(f"act A_SECTION {i}\nwait .1" for i in (1, 2, 3, 4, 5, 6, 7) * 2)
        self.steps(steps_text(f"""size 1280 800\nwait 3\nshot flight.bmp\nwait .5\nshot later.bmp\n{menus}
drag 500 300 300 200\nwheel 1 400 300\nwheel -1 400 300\nmove 400 600\nmove 420 640\nclick 420 640\nclick 500 300 3\nkey Escape
act A_THEME 0\nwait .3\nshot light.bmp\nact A_THEME 0\nkey F11\nwait .3\nkey F11\nsize 700 420\nwait .3\nsize 1280 800\nkey F\nkey C\nkey Space\nwait .3\nquit\n"""), env)
        flight, later, light = (colours(self.folder / f"{n}.bmp") for n in ("flight", "later", "light"))
        self.assertEqual(flight[1], (1280, 800))
        self.assertGreater(flight[0], 200)
        self.assertGreater(light[0], 200)
        self.assertNotEqual(flight[2], later[2])   # it flies
        view = json.loads((self.folder / "view.json").read_text(encoding="utf-8"))
        self.assertIn("<mission", view["mission"]["mission"])   # the recording's own, kept for the next start
        self.assertEqual(view["window"]["light"], 0)

    def test_a_replay_chosen_again_keeps_the_changes(self):
        """The source away from a replay and back: the mission flown in it is not opened again over what was changed."""
        env = self.screen()
        self.post("/api/view", {"window": {"side": 1, "open": 0, "scope": 0, "hud_folded": 1, "list": 0, "card": 0}})
        self.post("/api/demo_flight", {})
        time.sleep(1)
        self.post("/api/replay", {"action": "pause"})
        kept = self.folder / "kept.mission"
        self.steps(steps_text(f"""size 1280 800\nwait 3\nwpdrag 2 40 60\nwait 1.5\nact A_SOURCE 1\nwait 2.5\nact A_SOURCE 2\nwait 3
save {kept}\nwait .5\nquit\n"""), env)
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                f"http://127.0.0.1:{self.port}/api/recording_mission?name=flight_demo.jsonl", timeout=20) as a:
            flown = json.loads(a.read())["mission"]
        _, before, _ = analysis.read_route(flown)
        _, after, _ = analysis.read_route(kept.read_text(encoding="utf-8"))
        self.assertEqual(len(before), len(after))
        self.assertNotEqual((before[2]["lat"], before[2]["lon"]), (after[2]["lat"], after[2]["lon"]))   # moved, and still moved
        self.assertEqual(before[1], after[1])

    def test_a_map_square_is_asked_for_once(self):
        """Squares that come slowly: each is asked for once, not again (by another thread) while it is on its way."""
        env = self.screen()
        self.post("/api/view", {"window": {"side": 1, "open": 0, "lat": -34.6, "lon": -58.45, "zoom": 15, "scope": 0, "hud_folded": 1}})
        self.addCleanup(self.post, "/api/view", {"window": {"streets": 0}})
        between = Between(self.port, late=0.4)
        self.addCleanup(between.close)
        self.steps(steps_text("size 1280 800\nact A_STREETS 1\nwait 5\ndrag 900 400 400 400\nwait 5\nact A_STREETS 0\nquit\n"), env, between.port)
        asked = [p for p, _, _ in between.asked if p.startswith("/basemap/")]
        self.assertGreater(len(set(asked)), 25)
        self.assertEqual(sorted(p for p in set(asked) if asked.count(p) > 1), [])

    def test_the_left_panel_works(self):
        """Typed, chosen and ticked in the window's left panel: uavmap and its files have it."""
        env = self.screen()
        self.post("/api/view", {"window": {"side": 1, "open": 0}})
        small = self.folder / "Small town.geojson"
        ring = [[-58.5, -34.7], [-58.4998, -34.7], [-58.4998, -34.6998], [-58.5, -34.7]]
        small.write_text(json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"height": 12}, "geometry": {"type": "Polygon", "coordinates": [ring]}}]}), encoding="utf-8")
        self.steps(steps_text(f"""size 1280 860\nwait 1.5\nshot folded.bmp
press A_SECTION 3\npress A_FIELD F_MARGIN\nkey End\nkey Backspace\nkey Backspace\ntype 25\nkey Return
press A_FIELD F_RECHECK\nkey End\nkey Backspace\ntype 7\nkey Return\npress A_LOS 0\npress A_SELECT F_RADIO\npress A_OPTION 1\npress A_SECTION 3
press A_SECTION 4\npress A_SELECT F_FROM\npress A_OPTION 1\nwait .5\npress A_FIELD F_UDP\nkey End\nkey Backspace\ntype 9\nkey Return\npress A_SECTION 4
press A_SECTION 5\npress A_SELECT F_SHOWS\npress A_OPTION 2\nwait .3\npress A_SECTION 5
press A_SECTION 6\nimport {small}\nwait 1.5\npress A_SELECT F_BLD_MODE\npress A_OPTION 1\npress A_BLD_GO 0\nwait 4\npress A_BLD_UP 1\nwait 3\npress A_SECTION 6
press A_SECTION 7\nwait .5\npress A_FIELD F_CFG\nkey Up\nkey Home\ntype # typed in the window\nkey Return\npress A_CFG_SAVE 0\nwait 1
shot open.bmp\npress A_SIDE 0\nwait .3\nshot hidden.bmp\nquit\n"""), env)
        view = json.loads((self.folder / "view.json").read_text(encoding="utf-8"))
        self.assertEqual((view["margin"], view["radio"], view["window"]["side"]), (25, 1, 0))
        self.addCleanup(self.post, "/api/los_switch", {"on": True})
        config = [r.strip() for r in (self.folder / "config.ini").read_text(encoding="utf-8").splitlines()]
        for line in ("# typed in the window", "recheck_delay_s = 7", "line_of_sight = no", "building_layers = city"):
            self.assertTrue(line in config, f"not in config.ini: {line}")
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{self.port}/api/telemetry", timeout=20) as a:
            settings = json.loads(a.read())["settings"]
        self.assertEqual((settings["source"], settings["udp_port"]), ("udp", 14559))
        kept = json.loads((self.folder / "city_sources/list.json").read_text(encoding="utf-8"))
        self.assertEqual([k["source"].split(" (")[0] for k in kept], ["Smalltown", "Example city"])   # the second dataset, moved up
        self.assertEqual(len({colours(self.folder / f"{n}.bmp")[2] for n in ("folded", "open", "hidden")}), 3)

    def test_missions_are_made_and_changed(self):
        self.missions()

    def test_the_flight_panel_in_its_own_window(self):
        env = self.screen()
        self.post("/api/view", {"window": {"side": 1, "open": 0}})
        self.post("/api/demo_flight", {})
        time.sleep(1)
        self.post("/api/replay", {"action": "seek", "value": 60})
        self.steps(steps_text("size 1280 800\nwait 2.5\npress A_PANEL_WINDOW 0\nwait 1\npanel first.bmp\nshot folded.bmp\npanelsize 450 1000\npanel big.bmp\n"
                              "wait 1\npanel later.bmp\npress A_PANEL_WINDOW 0\nwait .3\nshot back.bmp\nquit\n"), env)
        first, big, later, folded, back = (colours(self.folder / f"{n}.bmp") for n in ("first", "big", "later", "folded", "back"))
        self.assertGreater(first[0], 60)
        self.assertGreater(big[1][0], first[1][0])
        self.assertAlmostEqual((big[1][1] - 38) / big[1][0], (first[1][1] - 38) / first[1][0], delta=0.02)   # the window takes the panel's shape (its top bar is 38 high)
        self.assertNotEqual(big[2], later[2])   # it flies
        self.assertNotEqual(folded[2], back[2])
        place = json.loads((self.folder / "view.json").read_text(encoding="utf-8"))["window"]
        self.assertEqual((place["pw"], place["ph"], place["hud_folded"]), (*big[1], 0))

    def test_the_page_when_there_is_no_window(self):
        class Enough(Exception):
            pass
        asked = []
        with patch.object(window_app.webbrowser, "open", asked.append), patch.object(window_app.time, "sleep", side_effect=Enough), patch("builtins.print"):
            with self.assertRaises(Enough):
                window_app.browser_instead(1)
        for _ in range(50):
            if asked:
                break
            time.sleep(0.05)
        self.assertEqual(asked, ["http://127.0.0.1:1/#window"])

    @unittest.skipIf(window_app.WINDOWS, "the made-up video is a Python file")
    def test_video(self):
        env = self.screen()
        self.post("/api/video", {"on": True})
        self.addCleanup(self.post, "/api/video", {"on": False})
        self.steps(steps_text("size 1280 800\nwait 2.5\nshot panel.bmp\nact A_PANEL_WINDOW 0\nwait .7\npanel panel1.bmp\nact A_VIDEO_WINDOW 0\nwait 1\nvideo own.bmp\npanel panel2.bmp\nshot without.bmp\n"
                              "act A_PANEL_WINDOW 0\nact A_VIDEO_WINDOW 0\nwait .5\nquit\n"), env)
        panel, own, without = (colours(self.folder / f"{n}.bmp") for n in ("panel", "own", "without"))
        self.assertEqual(own[1], (640, 512))
        self.assertGreater(own[0], 5)
        self.assertNotEqual(panel[2], without[2])   # one picture at a time: the panel has none meanwhile

    @unittest.skipIf(window_app.WINDOWS, "the made-up video is a Python file")
    def test_only_the_sound(self):
        """Quality = Sound only: the panel keeps its flight display and the video window says why it is black."""
        env = self.screen()
        self.addCleanup(self.post, "/api/video", {"on": False, "settings": {"quality": "low"}})
        self.post("/api/video", {"on": False})
        steps = "size 1280 800\nwait 2\nact A_VIDEO_WINDOW 0\nwait .7\nvideo {0}.bmp\nwait .5\nvideo {0}2.bmp\nact A_VIDEO_WINDOW 0\nwait .5\nquit\n"
        self.steps(steps_text(steps.format("off")), env)
        self.post("/api/video", {"settings": {"quality": "sound"}})
        self.post("/api/video", {"on": True})
        self.steps(steps_text(steps.format("only")), env)
        off, only, later = (colours(self.folder / f"{n}.bmp")[2] for n in ("off", "only", "only2"))
        self.assertNotEqual(off, only)
        self.assertEqual(only, later)   # no static, no picture

    @unittest.skipIf(window_app.WINDOWS, "the made-up video is a Python file")
    def test_the_video_comes_back_to_the_panel(self):
        """A window that closes says "hidden" once it is gone: the main window took that for itself, and its panel had no video any more."""
        env = {**self.screen(), "SDL_VIDEODRIVER": "dummy"}   # no "exposed" from the screen, which hid the mistake (Windows sends none either)
        self.addCleanup(self.post, "/api/video", {"on": False})
        for window in ("A_VIDEO_WINDOW", "A_PANEL_WINDOW"):
            with self.subTest(window):
                self.post("/api/video", {"on": True})
                self.steps(steps_text(f"size 1280 800\nwait 2.5\nact {window} 0\nwait 1\nact {window} 0\nwait 1.5\nshot back1.bmp\nwait .5\nshot back2.bmp\n"
                                      "act A_VIDEO 0\nwait 1.5\nshot off1.bmp\nwait .5\nshot off2.bmp\nact A_VIDEO 0\nwait 3\nshot on1.bmp\nwait .5\nshot on2.bmp\nquit\n"), env)
                crc = {n: colours(self.folder / f"{n}.bmp")[2] for n in ("back1", "back2", "off1", "off2", "on1", "on2")}
                self.assertNotEqual(crc["back1"], crc["back2"], "no moving picture after the window closed")
                self.assertEqual(crc["off1"], crc["off2"])        # nothing else moves on the screen
                self.assertNotEqual(crc["on1"], crc["on2"], "no moving picture after the camera button")


if __name__ == "__main__":
    unittest.main()
