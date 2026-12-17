"""FPV video from Kepyur's kp_live (a Wi-Fi card used as a 5.8 GHz analog receiver) for the telemetry panel.

The receiver is started and stopped by hand, with the video button of the panel (POST /api/video), and runs
until that button stops it or the app ends; every panel then shows the video. kp_live writes raw rgb0 pictures on its standard output (--frames); they
go to the page as they are, without packing: on this computer that costs less than any picture format.

  GET /api/video          settings the page needs, and what kp_live is doing
  POST /api/video         {"on": true} starts kp_live, {"on": false} stops it
  GET /video/stream       the pictures: per picture a 16-byte header (HEADER) then the pixels,
                          1 byte a pixel (black and white) or 4 (r, g, b, 0); at most max_fps a second

Settings: config.ini [video] (config_layout.py; read through los_settings.py). The kp_live options
KP_GREY, KP_RATE, KP_EVERY, KP_FRAME_H, KP_LITE and KP_COMB are environment variables of the user's
patched kp_live; an unpatched one ignores them. Listen only: nothing is sent to the aircraft.
"""
import os
import shlex
import signal
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import los_settings
from paths import DATA

import numpy as np

HEADER = struct.Struct("<4sHHBBHI")   # 16 bytes: b"UMV1", width, height, bytes a pixel, 0, 0, picture number
MAGIC = b"UMV1"
RATES = {"full": None, "low": "3", "lowest": "4"}   # quality -> KP_RATE (2 = 20 MS/s, 3 = 10, 4 = 5)
LOG = DATA / "logs" / "kp_live.log"


def settings():
    v = los_settings.get()[0]
    return {k: v["video", k] for (s, k) in los_settings.RANGES if s == "video"}


def size_of(text):
    """'720x576' -> (720, 576), or None."""
    try:
        w, h = (int(x) for x in str(text).lower().replace(" ", "").split("x"))
    except ValueError:
        return None
    return (w, h) if 16 <= w <= 4096 and 16 <= h <= 4096 else None


def program(s=None):
    """The kp_live program as a Path (may not exist)."""
    s = s or settings()
    p = Path(os.path.expanduser(s["program"]))
    return p if p.is_absolute() else Path(os.path.expanduser(s["kepyur_folder"])) / p


def command(s=None):
    """(argv, environment, folder) to start kp_live with the settings."""
    s = s or settings()
    prog = program(s)
    argv = [str(prog), "--watch", str(int(s["channel_mhz"])), "--kind", s["kind"] or "analog"]
    if int(s["antennas"]) > 1:
        argv += ["--antennas", str(int(s["antennas"]))]
    if not s["dc_repair"]:
        argv.append("--no-undc")
    argv += shlex.split(s["extra_options"])
    argv.append("--frames")
    if prog.suffix == ".py":   # a test picture source (test/fake_video.py)
        argv.insert(0, sys.executable)
    env = {k: v for k, v in os.environ.items() if not k.startswith("KP_")}
    w, h = size_of(s["picture_size"]) or (720, 576)
    env["KP_FRAME_H"] = str(h)
    env["KP_FRAME_W"] = str(w)   # for test/fake_video.py; kp_live does not read it
    if not s["colour"]:
        env["KP_GREY"] = "1"
    if RATES[s["quality"]]:
        env["KP_RATE"] = RATES[s["quality"]]
    if int(s["picture_every"]) > 1:
        env["KP_EVERY"] = str(int(s["picture_every"]))
    if s["light_decoder"]:
        env["KP_LITE"] = "1"
    if s["comb_filter"]:
        env["KP_COMB"] = "1"
    return argv, env, Path(os.path.expanduser(s["kepyur_folder"]))


def available(s=None):
    """Whether the panel shows its video button: [video] enabled, auto = when kp_live is there."""
    s = s or settings()
    return s["enabled"] == "yes" or (s["enabled"] == "auto" and program(s).is_file())


def usb3(folder, log):
    """The card back on USB 3 if it came up on USB 2 (kp_live cannot lock there): wsdr_usbmode, as by hand."""
    for d in Path("/sys/bus/usb/devices").glob("*/idProduct"):
        try:
            if d.read_text().strip() != "0115":
                continue
            speed = (d.parent / "speed").read_text().strip()
        except OSError:
            continue
        if speed == "5000":
            return
        tool = folder / "build" / "desktop" / "wsdr_usbmode"
        bus, _, port = d.parent.name.partition("-")
        if not tool.is_file() or not port:
            log.write(f"uavmap: the card is on USB {speed} Mbit/s, {tool} not found\n".encode())
            return
        log.write(f"uavmap: the card is on {speed} Mbit/s: switching it to USB 3\n".encode())
        log.flush()
        subprocess.run([str(tool), "--bus", bus, "--port", port, "--to", "3"], cwd=folder,
                       stdout=log, stderr=log, timeout=30)
        time.sleep(5)
        return


class Video:
    def __init__(self):
        self.lock = threading.Condition()
        self.proc = None
        self.frame = None      # (header bytes, pixels) of the newest picture
        self.number = 0
        self.watchers = 0      # pages reading the pictures now
        self.started = None
        self.error = None
        self.fps = None
        self._times = []

    # ---- the kp_live process -----------------------------------------------------------------
    def _start(self):
        s = settings()
        size = size_of(s["picture_size"])
        if not size:
            self.error = f"[video] picture_size = {s['picture_size']}: use width x height, like 720x576"
            return
        argv, env, folder = command(s)
        if not program(s).is_file():
            self.error = f"kp_live not found: {program(s)} (config.ini [video] kepyur_folder and program)"
            return
        LOG.parent.mkdir(parents=True, exist_ok=True)
        log = open(LOG, "wb")
        if s["switch_usb3"] and sys.platform.startswith("linux"):
            try:
                usb3(folder, log)
            except (OSError, subprocess.SubprocessError) as e:
                log.write(f"uavmap: USB 3 switch failed: {e}\n".encode())
        log.write(("uavmap: " + " ".join(f"{k}={v}" for k, v in env.items() if k.startswith("KP_"))
                   + " " + shlex.join(argv) + "\n").encode())
        log.flush()
        try:
            self.proc = subprocess.Popen(argv, cwd=folder if folder.is_dir() else None, env=env,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log,
                                         bufsize=0, start_new_session=True)
            # if the app is killed, kp_live's next picture finds the pipe closed and it ends (SIGPIPE)
        except OSError as e:
            log.close()
            self.error = f"kp_live did not start: {e}"
            return
        log.close()
        try:   # Linux: a 1 MB pipe, so kp_live waits less for this side to take its picture
            import fcntl
            fcntl.fcntl(self.proc.stdout.fileno(), 1031, 1 << 20)   # F_SETPIPE_SZ
        except (ImportError, OSError):
            pass
        self.error = None
        self.started = time.monotonic()
        self.number = 0
        self.frame = None
        self._times = []
        print("video: kp_live started:", shlex.join(argv))
        threading.Thread(target=self._read, args=(self.proc, size, not s["colour"], s["page_size"] == "half"),
                         daemon=True).start()

    def _read(self, proc, size, grey, half):
        w, h = size
        n = w * h * 4
        buf = bytearray(n)
        view = memoryview(buf)
        pw, ph = ((w + 1) // 2, (h + 1) // 2) if half else (w, h)
        while True:
            got = 0
            while got < n:
                k = proc.stdout.readinto(view[got:])
                if not k:
                    break
                got += k
            if got < n:
                break
            now = time.monotonic()
            # no page reading: kp_live's picture is only taken off the pipe (it waits while the pipe is full)
            pixels = shrink(buf, w, h, grey, half) if self.watchers else None
            with self.lock:
                if self.proc is not proc:
                    break
                self.number += 1
                self.frame = (HEADER.pack(MAGIC, pw, ph, 1 if grey else 4, 0, 0, self.number), pixels) \
                    if pixels is not None else None
                self._times = [t for t in self._times if now - t < 2] + [now]
                self.fps = round((len(self._times) - 1) / (self._times[-1] - self._times[0]), 1) \
                    if len(self._times) > 2 else None
                self.lock.notify_all()
        code = proc.wait()
        proc.stdout.close()
        with self.lock:
            if self.proc is proc:
                self.proc = None
                self.frame = None
                self.error = f"kp_live stopped (exit code {code}). Last lines of {LOG}: " + last_lines()
                print("video:", self.error)
                self.lock.notify_all()

    def _stop(self):
        proc, self.proc = self.proc, None
        self.frame = None
        self.lock.notify_all()
        if proc and proc.poll() is None:
            print("video: kp_live stopped")
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (OSError, AttributeError):
                proc.terminate()
            threading.Thread(target=_reap, args=(proc,), daemon=True).start()

    def stop(self):
        with self.lock:
            self.error = None
            self._stop()

    def start(self):
        with self.lock:
            if self.proc is None:
                self._start()

    def watch(self):
        with self.lock:
            self.watchers += 1

    def unwatch(self):
        with self.lock:
            self.watchers -= 1

    def next_frame(self, seen, timeout=2.0):
        """The newest picture after picture number `seen`: (number, header, pixels), or None (none yet, stopped)."""
        end = time.monotonic() + timeout
        with self.lock:
            while self.proc is not None and (self.frame is None or self.number == seen):
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.lock.wait(left)
            if self.frame is None:
                return None
            return (self.number,) + self.frame

    def status(self):
        s = settings()
        with self.lock:
            running = self.proc is not None
            return {"available": available(s), "running": running, "watchers": self.watchers,
                    "fps": self.fps if running else None, "pictures": self.number if running else 0,
                    "size": s["picture_size"], "colour": s["colour"], "quality": s["quality"],
                    "max_fps": s["max_fps"], "error": None if running else self.error,
                    "program": str(program(s))}


def shrink(buf, w, h, grey, half):
    """The pixels the page gets from one rgb0 picture: black and white = one byte a pixel (r = g = b);
    half = every other pixel of every other line (a quarter of the data: the panel is about 300 px wide)."""
    if not half:
        return bytes(buf[0::4]) if grey else bytes(buf)
    if grey:
        return np.frombuffer(buf, np.uint8).reshape(h, w, 4)[::2, ::2, 0].tobytes()
    return np.frombuffer(buf, np.uint32).reshape(h, w)[::2, ::2].tobytes()   # a pixel = 4 bytes, moved whole


def _reap(proc):
    try:
        proc.wait(3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, AttributeError):
            proc.kill()
        proc.wait()


def last_lines(n=3):
    try:
        lines = [x for x in LOG.read_text(errors="replace").splitlines() if x.strip() and "re-phased" not in x]
    except OSError:
        return "(no log)"
    return " | ".join(lines[-n:])[-400:]


assert HEADER.size == 16   # the page reads 16
VIDEO = Video()


def serve(handler):
    """GET /video/stream: pictures while the receiver runs and the page reads them (a folded panel stops)."""
    handler.send_response(200)
    handler.send_header("Content-Type", "application/octet-stream")
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    VIDEO.watch()
    seen, sent = 0, 0.0
    gap = 1 / max(1, settings()["max_fps"])
    try:
        while True:
            wait = sent + gap - time.monotonic()
            if wait > 0:
                time.sleep(wait)   # then the newest picture: older ones are skipped
            f = VIDEO.next_frame(seen)
            if f is None:
                with VIDEO.lock:
                    if VIDEO.proc is None:
                        return   # kp_live stopped: the page reads /api/video for why, and asks again
                continue
            seen, head, pixels = f
            sent = time.monotonic()
            handler.wfile.write(head)
            handler.wfile.write(pixels)
            handler.wfile.flush()
    except (ConnectionError, OSError):
        pass   # the page stopped reading
    finally:
        VIDEO.unwatch()
