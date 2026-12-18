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
from paths import APP, DATA, WINDOWS

import numpy as np

HEADER = struct.Struct("<4sHHBBHI")   # 16 bytes: b"UMV1", width, height, bytes a pixel, 0, 0, picture number
MAGIC = b"UMV1"
RATES = {"max": "1", "full": None, "low": "3", "lowest": "4"}   # quality -> KP_RATE (1 = 40 MS/s, 2 = 20, 3 = 10, 4 = 5)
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
    p = p if p.is_absolute() else Path(os.path.expanduser(s["kepyur_folder"])) / p
    if WINDOWS:
        return windows_program(p, Path(os.path.expanduser(s["kepyur_folder"])))
    return p


def windows_program(p, folder):
    """Windows: the Windows builds of kp_live, wherever the usual places have them.

    The setting as it is first, then kp_live-avx2.exe (faster; exits with code 3 on a processor without AVX2)
    or kp_live.exe next to it, in the Kepyur folder, then the ones the installer brings (BUNDLED). Nowhere else."""
    avx2 = p.name.endswith("-avx2.exe")
    if p.is_file() and not (avx2 and NO_AVX2):
        return p
    stem = p.name[:-len("-avx2.exe")] if avx2 else (p.stem if p.suffix.lower() == ".exe" else p.name)
    names = ([] if NO_AVX2 else [stem + "-avx2.exe"]) + [stem + ".exe"]
    if stem != "kp_live":
        names += ([] if NO_AVX2 else ["kp_live-avx2.exe"]) + ["kp_live.exe"]
    for d in dict.fromkeys((p.parent, folder, BUNDLED)):
        for n in names:
            if (d / n).is_file():
                return d / n
    return p if p.suffix else p.with_suffix(".exe")


BUNDLED = APP / "kepyur"   # Windows installer: packaging/windows/kepyur (kp_live-avx2.exe, kp_live.exe)
NO_AVX2 = False   # kp_live-avx2.exe said this processor has no AVX2: kp_live.exe from then on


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
    if s["raw_io"] and WINDOWS:
        env["KP_RAW_IO"] = "1"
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
            self.error = f"kp_live not found: {program(s)} (Telemetry box > Video receiver…: folder and program)"
            return
        LOG.parent.mkdir(parents=True, exist_ok=True)
        log = open(LOG, "wb")
        if s["switch_usb3"] and sys.platform.startswith("linux"):   # Windows: kp_live.exe does it itself
            try:
                usb3(folder, log)
            except (OSError, subprocess.SubprocessError) as e:
                log.write(f"uavmap: USB 3 switch failed: {e}\n".encode())
        leftovers(log)
        log.write(("uavmap: " + " ".join(f"{k}={v}" for k, v in env.items() if k.startswith("KP_"))
                   + " " + shlex.join(argv) + "\n").encode())
        log.flush()
        try:
            self.proc = subprocess.Popen(argv, cwd=folder if folder.is_dir() else None, env=env,
                                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log,
                                         bufsize=0, start_new_session=not WINDOWS,
                                         creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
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
        global NO_AVX2
        with self.lock:
            if self.proc is proc and code == 3 and Path(proc.args[0]).name.endswith("-avx2.exe"):
                NO_AVX2 = True   # no AVX2 here: the build for any processor, at once
                print("video: this processor has no AVX2, using kp_live.exe")
                self.proc = None
                self._start()
                return
            if self.proc is proc:
                self.proc = None
                self.frame = None
                self.error = f"kp_live stopped (exit code {code}). Last lines of {LOG}: " + last_lines() + hint(last_lines())
                print("video:", self.error)
                self.lock.notify_all()

    def _stop(self, wait=False):
        proc, self.proc = self.proc, None
        self.frame = None
        self.lock.notify_all()
        if proc and proc.poll() is None:
            print("video: kp_live stopped")
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (OSError, AttributeError):
                proc.terminate()
            if wait:
                return proc
            threading.Thread(target=_reap, args=(proc,), daemon=True).start()

    def stop(self, wait=False):
        """Stop kp_live: asked to end, killed if it has not after a moment. wait = return only when it is gone
        (at app exit: a thread left to finish it would end with the app)."""
        with self.lock:
            self.error = None
            proc = self._stop(wait)
        if proc:
            _reap(proc)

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
                    "program": str(program(s)), "found": program(s).is_file(), "windows": WINDOWS,
                    "settings": s, "warnings": [w for w in los_settings.get()[1] if w.startswith("[video]")]}


def shrink(buf, w, h, grey, half):
    """The pixels the page gets from one rgb0 picture: black and white = one byte a pixel (r = g = b);
    half = every other pixel of every other line (a quarter of the data: the panel is about 300 px wide)."""
    if not half:
        return bytes(buf[0::4]) if grey else bytes(buf)
    if grey:
        return np.frombuffer(buf, np.uint8).reshape(h, w, 4)[::2, ::2, 0].tobytes()
    return np.frombuffer(buf, np.uint32).reshape(h, w)[::2, ::2].tobytes()   # a pixel = 4 bytes, moved whole


def save_settings(new):
    """The settings popup of the page: {key: value} into config.ini [video], each checked first (nothing is
    written if one is wrong). Used at the next start of the receiver."""
    if not isinstance(new, dict) or not new:
        raise ValueError("send the settings to change")
    lines = {}
    for key, value in new.items():
        rule = los_settings.RANGES.get(("video", key))
        if rule is None:
            raise ValueError(f"unknown video setting: {key}")
        kind, lo, hi = rule
        if kind == "yesno":
            if not isinstance(value, bool):
                raise ValueError(f"{key}: true or false")
            text = "yes" if value else "no"
        elif kind.startswith("choice:"):
            if value not in kind[7:].split("|"):
                raise ValueError(f"{key}: one of {kind[7:].replace('|', ', ')}")
            text = value
        elif kind == "num":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
                raise ValueError(f"{key}: a number from {lo:g} to {hi:g}")
            text = f"{value:g}"
        else:
            if not isinstance(value, str) or any(c in value for c in "\r\n#") or len(value) > 500:
                raise ValueError(f"{key}: one line of text, without #")
            text = value.strip()
            if key == "picture_size" and not size_of(text):
                raise ValueError("picture size: width x height, like 720x576")
            if key == "extra_options":
                try:
                    shlex.split(text)
                except ValueError as e:
                    raise ValueError(f"more kp_live options: {e}") from None
        lines[key] = text
    for key, text in lines.items():
        los_settings.set_option("video", key, text)


def _reap(proc):
    try:
        proc.wait(2)
    except subprocess.TimeoutExpired:   # kp_live did not take the hint
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, AttributeError):
            proc.kill()
        proc.wait()


def leftovers(log):
    """Close a kp_live still running from before (a crash, a terminal, another app): only one can hold the card,
    and two fight for a slow processor. Only this user's, only programs named kp_live."""
    if WINDOWS:
        cmds = [["taskkill", "/F", "/IM", name] for name in ("kp_live-avx2.exe", "kp_live.exe")]
    else:
        cmds = [["pkill", "-KILL", "-u", str(os.getuid()), "-x", "kp_live"]]
    for cmd in cmds:
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=10,
                               creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
            if r.returncode == 0:
                log.write(f"uavmap: closed a {cmd[-1]} that was still running\n".encode())
                time.sleep(0.5)   # the card is let go
        except (OSError, subprocess.SubprocessError):
            pass


def hint(lines):
    """What to do, where kp_live's own words are about Linux (it says 'udev rule missing?' on Windows too)."""
    if WINDOWS and "permission denied" in lines:
        return (" | Windows: another program has the card (another kp_live, or Windows itself because the card "
                "still has its Wi-Fi driver). Close it, or give the card the WinUSB driver with Zadig "
                "(kepyur\\README.txt in uavmap's program folder), unplug it and plug it in again.")
    return ""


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
