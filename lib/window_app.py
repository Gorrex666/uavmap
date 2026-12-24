#!/usr/bin/env python3
"""The standalone window (native/window, 0.602): map, flight panel, graph and video in a small program of its own
instead of the browser. uavmap (app.py) stays the same behind it: this file is what it does for the window.

  ./run.sh --window              # opens the window; uavmap ends when it is closed
  python3 lib/window_app.py      # says whether the window is ready on this computer

- View: the mission that is open and the settings of the page or the window, in DATA/view.json. The page writes it
  when it shows a mission or a setting changes (static/app.js shareView()), the window reads it: a mission checked
  in the browser is on the window a moment later, and is there again at the next start.
- Squares: map pictures from the internet (streets, Open Buildings roofs) for the window, kept on the disk: what was
  seen once is there without internet. The page gets its own from the browser.
"""
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from paths import APP, DATA, WINDOWS
from version import VERSION

STREETS = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
MAX_TEXT = 1_000_000


class View:
    """What is open: {"mission": what was sent to /api/analyze, "margin": ..., ...}. rev changes with it."""
    KEYS = {"mission": dict, "margin": (int, float), "radio": int, "source": str, "alt_mode": str, "home_alt": (int, float, type(None)),
            "target": (dict, type(None)), "window": dict}

    def __init__(self, file=None):
        self.file, self.lock, self.rev, self.data = file or DATA / "view.json", threading.Lock(), 1, {}
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            self.data = {k: v for k, v in data.items() if self.good(k, v)}
        except (OSError, ValueError, AttributeError):
            pass

    def good(self, key, value):
        kind = self.KEYS.get(key)
        return (kind is not None and isinstance(value, kind) and not isinstance(value, bool)
                and (key != "mission" or isinstance(value.get("mission"), str)))

    def set(self, values):
        """New values from the page or the window -> rev."""
        if not isinstance(values, dict) or not all(self.good(k, v) for k, v in values.items()):
            raise ValueError("send any of: " + ", ".join(self.KEYS))
        with self.lock:
            new = {**self.data, **values}
            if new == self.data:
                return self.rev
            if {k: v for k, v in new.items() if k != "window"} != {k: v for k, v in self.data.items() if k != "window"}:
                self.rev += 1   # its own window's place and size are nobody else's business
            self.data = new
            tmp = self.file.with_name(self.file.name + ".tmp")
            try:
                tmp.write_text(json.dumps(new), encoding="utf-8")
                tmp.replace(self.file)
            except OSError as e:   # disk full: only not kept for the next start
                print("The open mission is not kept for the next start:", e)
            return self.rev


VIEW = View()


class Squares:
    """Map squares from the internet, kept in a folder. get() -> the picture, None = not there, or an OSError."""
    AGAIN_S = 60        # after a failure the same square is not asked for before this
    LIMIT = 400 << 20   # bytes on the disk; the oldest go first, at start

    def __init__(self, name, days, folder=None):
        self.name, self.days = name, days
        self.folder = folder or DATA / "map_squares" / name
        self.failed, self.lock = {}, threading.Lock()

    def get(self, z, x, y, url):
        """url: the address, or a function that gives it."""
        f = self.folder / str(z) / str(x) / f"{y}.png"
        try:
            age = time.time() - f.stat().st_mtime
        except OSError:
            age = None
        if age is not None and abs(age) < self.days * 86400:   # below 0: the computer's clock was corrected since
            return f.read_bytes()
        key = (z, x, y)
        if time.monotonic() - self.failed.get(key, float("-inf")) < self.AGAIN_S:
            if age is not None:
                return f.read_bytes()   # an old one is better than none
            raise OSError("not there a moment ago")
        try:
            at = url() if callable(url) else url
            if at is None:
                return None
            ask = urllib.request.Request(at.format(z=z, x=x, y=y), headers={"User-Agent": f"uavmap/{VERSION}"})
            with urllib.request.urlopen(ask, timeout=20) as r:
                body = r.read(4 << 20)
            if not body.startswith(b"\x89PNG"):
                raise OSError("not a picture")
        except Exception as e:
            with self.lock:
                if len(self.failed) > 5000:
                    self.failed.clear()
                self.failed[key] = time.monotonic()
            if age is not None:
                return f.read_bytes()
            raise e if isinstance(e, OSError) else OSError(f"{type(e).__name__}: {e}")
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f"{y}.{threading.get_ident()}.tmp")
            tmp.write_bytes(body)
            tmp.replace(f)
        except OSError:   # disk full: shown, not kept
            pass
        return body

    def tidy(self):
        """Once at start: not more than LIMIT on the disk."""
        found = []
        for f in self.folder.glob("*/*/*"):
            try:
                s = f.stat()
                found.append((s.st_mtime, s.st_size, f))
            except OSError:
                pass
        size = sum(s for _, s, _ in found)
        for _, s, f in sorted(found, key=lambda t: t[0]):
            if size <= self.LIMIT and not f.name.endswith(".tmp"):
                continue
            try:
                f.unlink()
                size -= s
            except OSError:
                pass


BASEMAP, ROOFS = Squares("streets", 60), Squares("roofs", 60)
_roofs = {"url": None, "at": float("-inf"), "failed": float("-inf")}
_roofs_lock = threading.Lock()


def roof_url(ask):
    """The address of Earth Engine's Open Buildings picture. It is good for some hours; ask() gets one."""
    with _roofs_lock:
        now = time.monotonic()
        if _roofs["url"] is None or now - _roofs["at"] > 3 * 3600:
            if now - _roofs["failed"] < 60:
                raise OSError("Earth Engine did not answer a moment ago")
            try:
                _roofs.update(url=ask(), at=now)
            except Exception as e:
                _roofs["failed"] = now
                raise OSError(f"{type(e).__name__}: {e}"[:200])
        return _roofs["url"]


# ---- the program
FOLDER = APP / "native"
SOURCES = APP / "native" / "window"


def stamp():
    """Which sources a program was made from: it carries this, and one made from other sources is not started."""
    h = hashlib.sha256()
    for f in sorted([*SOURCES.glob("*.[ch]"), *SOURCES.glob("fonts/*.ttf"), *SOURCES.glob("plutovg/*.[ch]")], key=lambda f: f.name):
        h.update(f.name.encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n") if f.suffix in (".c", ".h") else f.read_bytes())
    return h.hexdigest()[:16]


def program():
    """The window's program for this system, or None."""
    import platform
    if WINDOWS:
        names = [f"uavmap-window-{64 if sys.maxsize > 1 << 32 else 32}bit.exe"]
    else:
        machine = {"AMD64": "x86_64", "x86_64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}.get(platform.machine(), platform.machine())
        names = [f"uavmap-window-{sys.platform}-{machine}"]
    for f in (FOLDER / n for n in names):
        if f.is_file():
            if SOURCES.is_dir() and any(SOURCES.glob("*.c")) and f"built-from-{stamp()}".encode() not in f.read_bytes():
                print(f"{f.name} was made from other sources (native/window/build.py makes a new one)")
                if not os.environ.get("UAVMAP_ANY_WINDOW"):
                    continue
            return f
    return None


CONNECTED = [0]   # browser pages connected to /stream now
ASKED = [0.0]     # when a window last asked (answer()): one that is open does so every second or two
_count = threading.Lock()


def connected(come):
    with _count:
        CONNECTED[0] += 1 if come else -1


def start(port, more=()):
    """The window, connected to the uavmap on this port -> its process, or None (not there, or it cannot run)."""
    f = program()
    if f is None:
        print("The standalone window is not here for this system: use the browser version (run.sh), "
              "or make it with native/window/build.py")
        return None
    if not WINDOWS and not os.access(f, os.X_OK):
        try:
            f.chmod(f.stat().st_mode | 0o111)
        except OSError:
            pass
    try:
        return subprocess.Popen([str(f), "--port", str(port), *more], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace")
    except OSError as e:
        print("The window could not be started:", e)
        return None


WAIT_S = 2.5


def running(port):
    """Is the program on this port a uavmap that knows the window?"""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/api/window?rev=-1", timeout=5) as r:
            return "version" in json.loads(r.read())
    except (OSError, ValueError):
        return False


def run(port, p=None):
    """Waits until the window (p, from start(); None: opened now) is closed. What it prints goes to our terminal and log.
    A browser page that is still open does not keep uavmap running (a forgotten tab did, unseen: 0.602), another window
    does. -> True: it was open; False: it could not be shown."""
    began = time.monotonic()
    p = p or start(port)
    if p is None:
        return False
    def words():
        for line in p.stdout:
            print(line.rstrip()[:500])
    try:
        said = threading.Thread(target=words, daemon=True)
        said.start()
        code = p.wait()
        said.join(1)
        if code and time.monotonic() - began < 10:
            print(f"The window stopped at once (code {code}).")
            return False
        if code:
            print(f"The window stopped by an error (code {code}).")
        last, told = time.monotonic(), False
        while time.monotonic() - last < WAIT_S:   # another window asks every second or two
            if ASKED[0] > last + 0.1:
                last = time.monotonic()
                if not told:
                    print("The window is closed. uavmap goes on for the other window that is open (Ctrl+C stops it).")
                    told = True
            time.sleep(0.2)
        return True
    finally:
        if p.poll() is None:   # Ctrl+C in the terminal
            p.terminate()


def browser_instead(port):
    """The window cannot be shown: the page. It may have been started from an icon without a terminal, so uavmap ends
    here too when the page is closed (or was never there)."""
    print(f"The page is opened instead: http://127.0.0.1:{port}")
    threading.Thread(target=webbrowser.open, args=(f"http://127.0.0.1:{port}/#window",), daemon=True).start()   # with what the window had open: static/app.js openView()
    last, left = time.monotonic(), 180
    while time.monotonic() - last < left:
        if CONNECTED[0] > 0:
            last, left = time.monotonic(), 20
        time.sleep(0.5)


def answer(rev, info):
    """For the window's question every second or two: what changed, and what it shows of the app."""
    ASKED[0] = time.monotonic()
    out = dict(info, rev=VIEW.rev)
    if rev != VIEW.rev:
        with VIEW.lock:
            out["view"] = VIEW.data
    return out


if __name__ == "__main__":
    found = program()
    if found is None:
        print("The standalone version (its own window) is not here for this system; the browser version is all there.\n"
              "To make it: python3 native/window/build.py (what it needs: at its top)")
    elif not WINDOWS and subprocess.run([str(found), "--version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        sys.exit(f"The standalone version does not run on this system: {found.name}")
    else:
        print("The standalone version: OK")
