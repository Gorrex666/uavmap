"""FPV video from Kepyur's kp_live (a Wi-Fi card used as a 5.8 GHz analog receiver) for the telemetry panel.

The receiver is started and stopped by hand, with the video button of the panel (POST /api/video), and runs
until that button stops it or the app ends; every panel then shows the video. kp_live writes raw pictures on its
standard output (--frames), since 0.602 only the dots the page shows (makes_small()); they go to the page as they
are, without packing: on this computer that costs less than any picture format.

  GET /api/video          settings the page needs, and what kp_live is doing
  POST /api/video         {"on": true} starts kp_live, {"on": false} stops it
  GET /video/stream       the pictures: per picture a 16-byte header (HEADER) then the pixels,
                          1 byte a pixel (black and white) or 4 (r, g, b, 0); at most max_fps a second.
                          Between them kp_live's signal (radio_status()), when a new one comes (once a second, also
                          without a lock, when no pictures come): a header with MAGIC_STATUS and the length of the
                          JSON in place of the picture number, then the JSON

When it fails, the terminal gets one short line (cause(); the same one again only after SAME_S), the page only
the state (the flight panel shows no error text, the user's choice); what kp_live said goes to the session log.

Settings: config.ini [video] (config_layout.py; read through los_settings.py). The kp_live options
KP_GREY, KP_RATE, KP_EVERY, KP_FRAME_H, KP_LITE, KP_COMB, KP_SMALL, KP_BYTES, KP_GROUP, KP_SOUND and KP_SOUND_ONLY are
environment variables of the user's patched kp_live; an unpatched one ignores them. Listen only: nothing is sent to the aircraft.

Sound (KP_SOUND, off by default): kp_live plays it on this computer's speakers itself, so it is the same with the
page and the standalone window, once however many of them show the video, and no browser can block it. sound_note()
and SoundLine say what came of it, in the terminal and beside "Running" in the settings window (the user's choice: nowhere else).
Quality "sound" = only the sound (KP_SOUND_ONLY): kp_live decodes no picture, sends none and the pages show none:
it takes a third of the processor time of 20 MS/s with picture and sound (the user's choice, for a slow computer in the field).
The sound then has the lowest latency the computer can do (kp_live does that by itself: speaker.h).
"""
import collections
import functools
import json
import os
import re
import shlex
import signal
import struct
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import los_settings
import session_log
from paths import APP, DATA, WINDOWS

import numpy as np

HEADER = struct.Struct("<4sHHBBHI")   # 16 bytes: b"UMV1", width, height, bytes a pixel, 0, 0, picture number
MAGIC = b"UMV1"
MAGIC_STATUS = b"UMS1"
RATES = {"max": "1", "full": None, "low": "3", "lowest": "4", "sound": None}   # quality -> KP_RATE (1 = 40 MS/s, 2 = 20, 3 = 10, 4 = 5)
SOUND_RATES = ("max", "full", "sound")   # the sound is 5.5 to 6.5 MHz beside the picture: 10 MS/s has 5 MHz to each side
NO_SOUND = "Sound: the transmitter sends none, or the signal is too weak"
AGAIN_S, AGAIN_WAITS = 300, (0.5, 5)   # a kp_live that ran and ended is started again: for so long, after so many seconds (the first time, later)
LOST = "Sound breaks off: data from the card gets lost (is this computer too busy?)"   # kp_live began its stream again LOST_N times in LOST_S seconds
LOST_N, LOST_S = 3, 10
SLOW = ("Video: this computer is too slow for this quality now (hot, or busy?), so pictures are skipped and the video is not late. "
        "Lighter: Video receiver… > Quality 10 MS/s, black and white")
SLOW_N, SLOW_S = 10, 10   # kp_live left out so many pictures in so many seconds (rules.h: Behind)
LATE_S = 6   # ... and so long it waits to know how late the sound alone is ("speaker_ms": what waits in kp_live and the system)
SOUND_S, NO_SOUND_S = 2, 10   # the terminal says what it hears after so many seconds, and that there is none
LOG = DATA / "logs" / "kp_live.log"
SETUP = "sh packaging/linux/2video_setup.sh"   # Linux: makes kp_live and gives this user the card
PATCH = APP / "packaging" / "windows" / "kepyur" / "kepyur-windows.patch"   # what SETUP builds kp_live with
OLD = f"kp_live was built for an older uavmap (it takes more of the processor than it has to). Build it again, in the app folder: {SETUP}"
MADE = ".made-by-uavmap"   # in the Kepyur folder SETUP made: "<Kepyur commit> <cksum of PATCH>"
CARDS = {("2357", "0115"), ("2357", "012d"), ("2357", "0138"), ("0bda", "b812")}   # USB IDs kp_live knows (RTL8812BU)
SAME_S = 300   # the same failure again within this time: only in the log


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


def sound_only(s):
    return s["quality"] == "sound"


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
    if avx2 and NO_AVX2:   # not the AVX2 build again (it ended at once, and was started again, without end): not found
        return p.with_name(stem + ".exe")
    return p if p.suffix else p.with_suffix(".exe")


BUNDLED = APP / "kepyur"   # Windows installer: packaging/windows/kepyur (kp_live-avx2.exe, kp_live.exe)
NO_AVX2 = False   # kp_live-avx2.exe said this processor has no AVX2: kp_live.exe from then on
# how kp_live-avx2.exe ends there: code 3, or (one built before 0.604, on a processor without AVX at all) an illegal
# instruction, 0xC000001D, before it could say anything
NO_AVX2_CODES = (3, 0xC000001D, 0xC000001D - (1 << 32))


def command(s=None):
    """(argv, environment, folder) to start kp_live with the settings."""
    s = s or settings()
    prog = program(s)
    argv = [str(prog), "--watch", str(int(s["channel_mhz"])), "--kind", s["kind"] or "analog"]
    if int(s["antennas"]) > 1:
        argv += ["--antennas", str(int(s["antennas"]))]
    if not s["dc_repair"]:
        argv.append("--no-undc")
    try:
        argv += shlex.split(s["extra_options"])
    except ValueError as e:   # typed in config.ini with a quote left open (the page refuses it)
        raise ValueError(f"[video] extra_options: {e}") from None
    only = sound_only(s)
    if not only:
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
    if makes_small(prog):
        if s["page_size"] == "half":
            env["KP_SMALL"] = "1"
        if not s["colour"]:
            env["KP_BYTES"] = "1"
    # its threads take the card's data four pieces at a time (1 ms later, a quarter less work); the sound
    # alone eight: they are thrown at it 1.6 ms apart (16 at a time came 6.5 ms apart: speaker.h would have to wait longer)
    env["KP_GROUP"] = "8" if only else "4"
    if not WINDOWS and not only:   # Linux: looks for the card's data every so many us, not at each of its 6,000 to 12,000
        # pieces a second, and without the kernel's copy of it (the sound alone: kp_live sets its own). At 20 MS/s
        # data was lost with 1500
        env["KP_USB_NAP"], env["KP_USB_DIRECT"] = "1500" if RATES[s["quality"]] in ("3", "4") else "500", "1"
    if s["light_decoder"]:
        env["KP_LITE"] = "1"
    if s["comb_filter"]:
        env["KP_COMB"] = "1"
    if only or s["sound"] and s["quality"] in SOUND_RATES:
        env["KP_SOUND"] = "1"
    if only:
        env["KP_SOUND_ONLY"] = "1"
    if s["raw_io"] and WINDOWS:
        env["KP_RAW_IO"] = "1"
    return argv, env, Path(os.path.expanduser(s["kepyur_folder"]))


def _crc_table():
    t = []
    for i in range(256):
        c = i << 24
        for _ in range(8):
            c = ((c << 1) ^ 0x04C11DB7 if c & 0x80000000 else c << 1) & 0xFFFFFFFF
        t.append(c)
    return t


CRC = _crc_table()


def cksum(data):
    """What the POSIX cksum command prints for these bytes, without the file name: "CRC SIZE"."""
    crc = 0
    for b in bytes(data) + len(data).to_bytes(8, "little").rstrip(b"\0"):
        crc = ((crc << 8) & 0xFFFFFFFF) ^ CRC[(crc >> 24) ^ b]
    return f"{crc ^ 0xFFFFFFFF} {len(data)}"


@functools.lru_cache(maxsize=4)
def _patch_sum(stamp):
    return cksum(PATCH.read_bytes()).split()


def outdated(s=None):
    """Linux: kp_live was built by SETUP from an older PATCH (or the build did not finish), so it lacks uavmap's
    newer changes (before 0.600: no picture at 5 MS/s; before 0.602: half as much work again; up to 0.603: 5 MS/s twice
    the work of 10). SETUP builds it again. False when it is not SETUP's."""
    if WINDOWS:
        return False
    s = s or settings()
    folder = Path(os.path.expanduser(s["kepyur_folder"]))
    try:
        program(s).relative_to(folder)
        made = (folder / MADE).read_text().split()
        st = PATCH.stat()
        return made[1:] != _patch_sum((st.st_mtime_ns, st.st_size))
    except (OSError, ValueError):
        return False


@functools.lru_cache(maxsize=8)
def _knows(path, stamp, what):
    return what in Path(path).read_bytes()


def knows(prog, what):
    """Whether this kp_live reads the KP_ setting `what` (its name is in the program's file)."""
    try:
        st = prog.stat()
        return _knows(str(prog), (st.st_mtime_ns, st.st_size), what)
    except OSError:
        return False


def makes_small(prog):
    """kp_live sends the pictures as the page gets them (KP_SMALL, KP_BYTES; since 0.602), and draws no more than
    that. One built before knows nothing of it: it sends whole ones, and shrink() makes them small here."""
    return knows(prog, b"KP_SMALL")


def sound_note(s, prog, said=None):
    """One line on the sound, None when it is off. said = kp_live's last status while it runs:
    "sound" = the carriers it hears (MHz), "speaker" = why it cannot play ("" = it plays)."""
    if not s["sound"] and not sound_only(s):
        return None
    if s["quality"] not in SOUND_RATES:
        return "Sound needs Quality 20 or 40 MS/s"
    if prog.is_file() and not knows(prog, b"KP_SOUND"):
        return "Sound: this kp_live is too old for it"
    if not isinstance(said, dict) or not isinstance(said.get("sound"), dict):   # not running, or no picture yet
        return None
    if said.get("speaker"):
        return f"Sound: {said['speaker']}"
    mhz = [f"{x:.1f}" for x in said["sound"].get("mhz") or [] if number(x) is not None]
    return f"Sound: {' + '.join(mhz)} MHz" if mhz else NO_SOUND


class SlowLine:
    """The line in the terminal when kp_live has to leave pictures out because the computer is too slow for it."""

    def __init__(self):
        self.left_out = collections.deque([0], maxlen=SLOW_S + 1)
        self.said = None

    def next(self, st, now):
        self.left_out.append(number((st.get("watch") or {}).get("left_out")) or 0)
        if self.left_out[-1] - self.left_out[0] < SLOW_N or self.said is not None and now - self.said < SAME_S:
            return None
        self.said = now
        return SLOW


class SoundLine:
    """sound_note(), one per start of kp_live: said when it changes and stays so (a weak signal comes and goes).
    Without a picture nothing is said of the transmitter's sound: there is none then. With only the sound nobody
    looks for a picture: it is always said. `now` = the same for the settings window: with how late the sound is at
    this moment (the terminal says that once, and only of the sound alone), None = nothing to say now."""
    def __init__(self, s):
        self.s, self.prog = s, program(s)
        self.said = self.new = None   # the line in the terminal, and the one that may follow it
        self.times = 0                # how many statuses in a row had the new one
        self.restarts = collections.deque(maxlen=LOST_S)   # of the card's stream, as the last statuses counted them
        self.now = None

    def next(self, st):
        """A status of kp_live (once a second): the line to print now, or None."""
        note = sound_note(self.s, self.prog, st)
        self.restarts.append(number(st.get("restarts")) or 0)
        if note and not st.get("speaker") and self.restarts[-1] - self.restarts[0] >= LOST_N:   # also when the carrier is heard: it comes in pieces
            note = LOST
        always = sound_note(self.s, self.prog)   # the quality, an old kp_live: known without listening
        if note is None or not (always or sound_only(self.s) or st.get("speaker") or (st.get("watch") or {}).get("locked")):
            self.now = None
            return None
        self.times = self.times + 1 if note == self.new else 1
        self.new = note
        late, only = number(st.get("speaker_ms")) if note.endswith("MHz") else None, sound_only(self.s)
        new = note != self.said and self.times >= (1 if always else NO_SOUND_S if note == NO_SOUND else SOUND_S)
        if new and only and late is not None and late < 0 and self.times < LATE_S:   # not known yet
            new = False
        if new:
            self.said = note
        ms = f", {late:.0f} ms late" if late is not None and late >= 0 else ""
        self.now = self.said and self.said + (ms if self.said.endswith("MHz") else "")
        return note + (ms if only else "") if new else None


def available(s=None):
    """Whether the panel shows its video button: [video] enabled, auto = when kp_live is there."""
    s = s or settings()
    return s["enabled"] == "yes" or (s["enabled"] == "auto" and program(s).is_file())


def card(sysfs="/sys/bus/usb/devices"):
    """Linux: the folder in /sys of the first card kp_live can use, or None."""
    for d in sorted(Path(sysfs).glob("*/idProduct")):
        try:
            if ((d.parent / "idVendor").read_text().strip(), d.read_text().strip()) in CARDS:
                return d.parent
        except OSError:   # unplugged just now
            pass
    return None


def speed_of(dev):
    try:
        return (dev / "speed").read_text().strip()
    except OSError:
        return ""


def usb3(folder, log):
    """The card back on USB 3 if it came up on USB 2 (kp_live cannot lock there): wsdr_usbmode, as by hand."""
    dev = card()
    speed = speed_of(dev) if dev else "5000"
    if speed not in ("12", "480"):   # none, or on USB 3 already
        return
    tool = folder / "build" / "desktop" / "wsdr_usbmode"
    bus, _, port = dev.name.partition("-")
    if not tool.is_file() or not port:
        log.write(f"uavmap: the card is on USB {speed} Mbit/s, {tool} not found\n".encode())
        return
    log.write(f"uavmap: the card is on {speed} Mbit/s: switching it to USB 3\n".encode())
    log.flush()
    subprocess.run([str(tool), "--bus", bus, "--port", port, "--to", "3"], cwd=folder,
                   stdout=log, stderr=log, timeout=30)
    end = time.monotonic() + 6   # it unplugs itself and comes back, usually in 1 or 2 s; then this user must get it
    while time.monotonic() < end:
        time.sleep(0.2)
        dev = card()
        if dev and speed_of(dev) not in ("", "12", "480"):
            try:
                node = "/dev/bus/usb/%03d/%03d" % tuple(int((dev / n).read_text()) for n in ("busnum", "devnum"))
            except (OSError, ValueError):
                continue
            if os.access(node, os.R_OK | os.W_OK):
                time.sleep(0.3)
                return


class Video:
    def __init__(self):
        self.lock = threading.Condition()
        self.launch = threading.Lock()   # one start at a time gets the card ready
        self.on = None         # off, or the mark of this start: from start() until kp_live ends or stop()
        self.proc = None       # kp_live; None while the card is being made ready
        self.frame = None      # (header bytes, pixels) of the newest picture
        self.number = 0
        self.watchers = 0      # pages reading the pictures now
        self.error = None
        self.ran = None        # when kp_live last ran, if it ended by itself since the button was pressed
        self.fps = None
        self.only = False      # this start: only the sound, no pictures come
        self.said = None, 0.0  # the last failure in the terminal, and when it came last
        self.told_old = False  # outdated() said in the terminal (once a run)
        self._times = []
        self.sound = None      # what the settings window says of the sound (SoundLine.now)
        self.delay = None      # ms in the receiver, as kp_live says it
        self.radio = None      # (number, packet for the page) of kp_live's last status, None before the first
        self.radio_n = 0       # grows with every status, never goes back (the pages compare it)

    # ---- the kp_live process -----------------------------------------------------------------
    def _start(self):
        """Under the lock. Only what takes no time: the rest is done by _run(), so pages are answered meanwhile."""
        s = settings()
        size = size_of(s["picture_size"])
        self.number, self.frame, self.fps, self._times, self.radio, self.sound, self.delay = 0, None, None, [], None, None, None
        if not size:
            return self._failed(f"picture size {s['picture_size']}: use width x height, like 720x576")
        if not program(s).is_file():
            return self._failed(f"kp_live not found ({program(s)})" + ("" if WINDOWS else f". To set it up: {SETUP}"))
        self.only = sound_only(s)
        if self.only and not knows(program(s), b"KP_SOUND_ONLY"):
            return self._failed("this kp_live is too old for Sound only" + ("" if WINDOWS else f". Build it again, in the app folder: {SETUP}"))
        self.error = None
        # a thread that calculates keeps Python's lock 5 ms each time another asks for it, and a picture asks three times
        sys.setswitchinterval(0.001)
        if outdated(s) and not self.told_old:
            self.told_old = True
            print(f"Video receiver: {OLD}")
        self.on = mark = object()
        threading.Thread(target=self._run, args=(mark, s, size), daemon=True, name="kp_live").start()

    def _failed(self, why, log=""):
        """Under the lock: kp_live is not running any more, and nobody asked it to stop."""
        what = "stopped" if self.number else "did not start"
        self.on = self.proc = self.frame = self.radio = None
        self.error = why
        if log:
            session_log.error("kp_live said:\n" + log)
        line, now = f"Video receiver {what}: {why}", time.monotonic()
        if line == self.said[0] and now - self.said[1] < SAME_S:
            session_log.error(line)   # the button pressed again: the terminal has it already
        else:
            print(line)
        self.said = line, now
        self.lock.notify_all()

    def _run(self, mark, s, size):
        """One start: the card ready, kp_live, its pictures until it ends."""
        try:
            with self.launch:
                proc, small = self._open(mark, s) or (None, False)
            if proc:
                errs = threading.Thread(target=self._errors, args=(mark, proc, SoundLine(s)), daemon=True, name="kp_live errors")
                errs.start()
                self._read(mark, proc, size, not s["colour"], s["page_size"] == "half", small, int(s["channel_mhz"]), errs)
        except (OSError, ValueError) as e:   # ValueError: command()
            with self.lock:
                if self.on is mark:
                    self._failed(f"{getattr(e, 'strerror', None) or e}")
        except Exception as e:   # a mistake here: said, and kp_live stopped (it would wait for ever with a full pipe)
            session_log.error("Video receiver: " + traceback.format_exc())
            with self.lock:
                if self.on is mark:
                    proc = self.proc
                    self._failed(f"{type(e).__name__}: {e}")
                    if proc and proc.poll() is None:
                        proc.kill()

    def _open(self, mark, s):
        """(kp_live started, whether it sends the pictures as the page gets them), or None: turned off meanwhile."""
        argv, env, folder = command(s)
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "wb") as log:
            if self.on is not mark:
                return None
            if s["switch_usb3"] and sys.platform.startswith("linux"):   # Windows: kp_live.exe does it itself
                try:
                    usb3(folder, log)
                except (OSError, subprocess.SubprocessError) as e:
                    log.write(f"uavmap: USB 3 switch failed: {e}\n".encode())
            leftovers(log)
            line = " ".join(f"{k}={v}" for k, v in env.items() if k.startswith("KP_")) + " " + shlex.join(argv)
            log.write(f"uavmap: {line}\n".encode())
            log.flush()
            session_log.note("Video receiver: " + line)
            with self.lock:
                if self.on is not mark:   # turned off meanwhile
                    return None
                proc = self.proc = subprocess.Popen(
                    argv, cwd=folder if folder.is_dir() else None, env=env,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    bufsize=0, start_new_session=not WINDOWS,
                    creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
                # if the app is killed, kp_live's next picture finds the pipe closed and it ends (SIGPIPE);
                # its standard error: _errors()
        try:   # Linux: a 1 MB pipe, so kp_live waits less for this side to take its picture
            import fcntl
            fcntl.fcntl(proc.stdout.fileno(), 1031, 1 << 20)   # F_SETPIPE_SZ
        except (ImportError, OSError):
            pass
        return proc, "KP_SMALL" in env or "KP_BYTES" in env

    def _runs(self, what):
        """Under the lock: the first picture, or without pictures the first status."""
        self.number = 1
        print(f"Video receiver on, {what}")
        self.said = None, 0.0   # it worked: the next failure is a new one

    def _errors(self, mark, proc, sound):
        """kp_live's standard error: into its log, as it says it; its status (a line of JSON once a second) also
        kept for the pages (radio_status()), and what it says of the sound goes to the terminal and the settings window."""
        slow = SlowLine()
        with open(LOG, "ab") as log:
            for line in iter(proc.stderr.readline, b""):
                log.write(line)
                log.flush()   # read at once when it fails (last_lines())
                if not line.startswith(b"{"):
                    continue
                try:
                    st = parse_status(line)
                    said = radio_status(st)
                    body = json.dumps(said, separators=(",", ":")).encode()
                    heard, late = sound.next(st), slow.next(st, time.monotonic())
                except (ValueError, TypeError, AttributeError):
                    continue   # cut, or another program's: not a status
                with self.lock:
                    if self.on is mark:
                        self.radio_n += 1
                        if self.only and not self.number:   # no pictures come: it runs when it says so
                            self._runs(f"{int(sound.s['channel_mhz'])} MHz, only the sound")
                        self.radio = self.radio_n, HEADER.pack(MAGIC_STATUS, 0, 0, 0, 0, 0, len(body)) + body
                        self.sound, self.delay = sound.now, said["lat"] or None   # (0: no picture yet)
                        if heard:
                            print(heard)
                        if late:
                            print(late)
        proc.stderr.close()

    def _read(self, mark, proc, size, grey, half, small, mhz, errs):
        w, h = size
        pw, ph = ((w + 1) // 2, (h + 1) // 2) if half else (w, h)
        n = pw * ph * (1 if grey else 4) if small else w * h * 4
        buf = bytearray(n)
        while True:
            view = memoryview(buf)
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
            pixels = None if not self.watchers else buf if small else shrink(buf, w, h, grey, half)
            if small and pixels is not None:
                buf = bytearray(n)   # the pages are sent the one that came
            with self.lock:
                if self.on is not mark:
                    break
                if not self.number:
                    self._runs(f"{mhz} MHz")
                else:
                    self.number += 1
                self.frame = (HEADER.pack(MAGIC, pw, ph, 1 if grey else 4, 0, 0, self.number), pixels) \
                    if pixels is not None else None
                self._times = [t for t in self._times if now - t < 2] + [now]
                span = self._times[-1] - self._times[0]   # 0: all came within one tick of the clock (Windows: 15.6 ms)
                self.fps = round((len(self._times) - 1) / span, 1) if len(self._times) > 2 and span > 0 else None
                self.lock.notify_all()
        code = proc.wait()
        proc.stdout.close()
        errs.join(5)   # its last words in the log
        global NO_AVX2
        with self.lock:
            if self.on is not mark:
                return   # stopped by hand
            if code in NO_AVX2_CODES and Path(proc.args[0]).name.endswith("-avx2.exe"):
                NO_AVX2 = True   # no AVX2 here: the build for any processor, at once
                session_log.note("Video receiver: this processor has no AVX2, using kp_live.exe")
                self.on = self.proc = None
                return self._start()
            log, now = last_lines(12), time.monotonic()
            if self.number:
                self.ran = now
            if self.ran is not None and now - self.ran < AGAIN_S:
                self._again(cause(log, code), log)
            else:
                self._failed(cause(log, code), log)

    def _again(self, why, log):
        """Under the lock: kp_live ran and ended by itself. In flight nobody can press the button again: it is started
        again, at once and then every few seconds, until it runs, the button is pressed or AGAIN_S have passed."""
        ran = self.number
        session_log.error("kp_live said:\n" + log)
        (print if ran else session_log.error)(f"Video receiver stopped: {why}. Starting it again")
        self.proc = self.frame = self.radio = self.sound = self.fps = self.delay = None
        self.number = 0
        self.on = mark = object()
        self.lock.notify_all()

        def go():
            with self.lock:
                if self.on is mark:   # not turned off meanwhile
                    self._start()
        t = threading.Timer(AGAIN_WAITS[0 if ran else 1], go)
        t.daemon = True
        t.start()

    def _stop(self, wait=False):
        was, proc = self.on and self.number, self.proc
        self.on = self.proc = self.frame = self.radio = None
        self.lock.notify_all()
        if was:
            print("Video receiver off")
        if proc and proc.poll() is None:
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
            if self.on is None:
                self.ran = None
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
            while self.on is not None and (self.frame is None or self.number == seen):
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.lock.wait(left)
            if self.frame is None:
                return None
            return (self.number,) + self.frame

    def radio_now(self):
        """(number, packet) of kp_live's last status, or (0, None)."""
        return self.radio or (0, None)

    def status(self):
        s = settings()
        prog = program(s)
        with self.lock:
            running = self.on is not None
            return {"available": available(s), "running": running, "starting": running and not self.number,
                    "sound_only": running and self.only, "sound": self.sound if running else None, "watchers": self.watchers,
                    "fps": self.fps if running else None, "delay_ms": self.delay if running else None, "pictures": self.number if running else 0,
                    "size": s["picture_size"], "colour": s["colour"], "quality": s["quality"],
                    "max_fps": s["max_fps"], "error": None if running else self.error,
                    "program": str(prog), "found": prog.is_file(), "old": OLD if outdated(s) else None,
                    "windows": WINDOWS, "setup": None if WINDOWS else SETUP,
                    "settings": s, "warnings": [w for w in los_settings.get()[1] if w.startswith("[video]")]}


def parse_status(line):
    """One status line of kp_live. Its numbers are written by C++, which writes nan and inf as they are (not JSON):
    those become null."""
    text = line.decode("utf-8", "replace") if isinstance(line, bytes) else line
    return json.loads(re.sub(r"(?<=[:,\[])\s*-?(?:nan|inf)\b", "null", text, flags=re.I))


def number(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def radio_status(st):
    """What the pages show of a kp_live status: the signal bar and the video window's stats box.

    snr = signal over noise of the video carrier, dB, per antenna (one with one antenna; None = not known), active =
    the antenna receiving now ("best"), fps and lat (ms) of the picture, cpu = how busy the demodulator was
    (0 to 1), drop = data thrown away since the start (USB, decoder). Kepyur's own app shows the same (readout.js)."""
    w = st.get("watch") if isinstance(st.get("watch"), dict) else {}
    snr = st.get("ant_snr_db")
    if not isinstance(snr, list) or not snr:
        snr = [st["snr_db"]] if "snr_db" in st else []
    return {"locked": w.get("locked") is True, "poor": w.get("picture") == "poor",
            "snr": [round(x, 1) if number(x) is not None else None for x in snr],
            "active": number(st.get("ant_active")), "fps": number(w.get("fps")), "lat": number(w.get("latency_ms")),
            "cpu": number(st.get("dsp_load")), "drop": [number(st.get("dropped")), number(st.get("decode_dropped"))]}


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


def cause(log, code):
    """Why kp_live ended, in a few words, from what it said last. (It says 'udev rule missing?' on Windows too.)"""
    said = log.lower()
    if "adapter not found" in said:
        return "Wi-Fi card not found. Is it plugged in?"
    if "permission denied" in said or "libusb_error_access" in said:
        return ("another program has the card, or it needs the WinUSB driver (Zadig)" if WINDOWS
                else f"no permission for the card. Run once: {SETUP}")
    if "libusb_error_not_supported" in said:
        return "the card needs the WinUSB driver (Zadig)" if WINDOWS else "the card cannot be opened"
    if "adapter busy" in said or "libusb_error_busy" in said:
        return "another program has the card"
    if "libusb_error_no_device" in said:
        return "the card was unplugged"
    lines = [x.strip() for x in log.splitlines() if x.strip() and not x.startswith(("uavmap:", "{", "pictures "))]
    last = lines[-1].partition("failed: ")[2] or lines[-1] if lines else "it gave no reason"
    return f"{last[:100]} (kp_live, exit code {code})"


def last_lines(n=3):
    """The end of kp_live's log, without the lines it repeats (its state, once a second)."""
    try:
        lines = [x for x in LOG.read_text(errors="replace").splitlines()
                 if x.strip() and "re-phased" not in x and not x.startswith(("{", "uavmap: KP_"))]
    except OSError:
        return ""
    return "\n".join(x[:400] for x in lines[-n:])


assert HEADER.size == 16   # the page reads 16
VIDEO = Video()


class Pace:
    """Which pictures a page gets when it wants at most `fps` a second: the others are left out, and one that goes, goes
    the moment it is there. (Up to 0.615 each waited for a clock of its own: with 25 pictures a second and a limit
    of 25 the page got every one 20 ms late, up to 40.)"""
    def __init__(self, fps):
        self.gap, self.due = 1 / max(1, fps), 0.0

    def takes(self, now):
        if now < self.due - self.gap * 0.375:   # the camera's pictures do not come quite evenly
            return False
        self.due = self.due + self.gap if now - self.due < self.gap else now + self.gap
        return True


def serve(handler):
    """GET /video/stream: pictures while the receiver runs and somebody reads them (a folded panel stops)."""
    handler.send_response(200)
    handler.send_header("Content-Type", "application/octet-stream")
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    VIDEO.watch()
    seen, told, pace = 0, 0, Pace(settings()["max_fps"])
    try:
        while True:
            f = VIDEO.next_frame(seen, timeout=0.5)
            n, radio = VIDEO.radio_now()
            if radio and n != told:   # the signal: also while no pictures come (no lock)
                told = n
                handler.wfile.write(radio)
                handler.wfile.flush()
            if f is None:
                if VIDEO.on is None:
                    return   # kp_live stopped: the page reads /api/video, and asks again
                continue
            seen, head, pixels = f
            if pace.takes(time.monotonic()):
                handler.wfile.write(head)
                handler.wfile.write(pixels)
                handler.wfile.flush()
    except (ConnectionError, OSError):
        pass   # the page stopped reading
    finally:
        VIDEO.unwatch()
