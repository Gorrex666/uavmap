#!/usr/bin/env python3
"""Live telemetry straight from the radio (CRSF).

Two ways in, chosen in the page (Telemetry source):
  usb  EdgeTX radio on USB, set to "Serial (VCP)" with
       System > Hardware > USB-VCP = Telemetry Mirror (e.g. /dev/ttyACM0)
  udp  radio over WiFi (ELRS backpack), UDP port (config.ini [telemetry] udp_port, 14550 by default)

Listen-only: nothing is ever sent to the radio or the aircraft.
Optionally a copy of every valid frame goes to mwp on UDP (what crsf_bridge.py
did), if you want mwp open too:  mwp -d udp://:3000 -a --no-poll

Publishes position, speed, sats, home, attitude, battery, link quality and
flight mode for the map page and the telemetry panel.
Home: INAV does not send its home over CRSF, so it is taken here the same way
INAV takes it: the GPS position at the moment the aircraft arms.
"""
import collections
import json
import re
import math
import os
import select
import socket
import struct
import threading
import time
from pathlib import Path

import feed
import config_file
from paths import APP, DATA, WINDOWS

SETTINGS_FILE = DATA / "telemetry_settings.json"
DEFAULTS = {"source": "usb", "usb_dev": "COM3" if WINDOWS else "/dev/ttyACM0", "udp_port": 14550,
            "to_mwp": False, "mwp_port": 3000, "home_rule": "FIRST_ARM", "replay_file": ""}
settings = dict(DEFAULTS)
gen = 0                       # bumped on every settings change: readers restart
status = {"open": False, "error": None, "frames": 0, "rate": {}, "forwarded": 0,
          "from": None}
_lock = threading.Lock()


class Clock:
    """time.time() that never goes back. A laptop without internet can have a wrong clock: when it
    is corrected in flight (set back), the recording and the decoder go on from the last time."""

    def __init__(self):
        self.shift, self.last = 0.0, 0.0

    def __call__(self, wall=None):
        now = (time.time() if wall is None else wall) + self.shift
        if now < self.last:
            self.shift += self.last - now
            now = self.last
        self.last = now
        return now


clock = Clock()

SYNC = (0xC8, 0xEA, 0xEE, 0xEC)
DISARMED = {"WAIT", "!ERR", "OK"}          # INAV telemetry/crsf.c, disarmed texts
TX_MW = [0, 10, 25, 100, 500, 1000, 2000, 250, 50]
NO_DATA_S = 3          # no valid frame for this long: "not connected"
POWER_OFF_S = 30       # no frame for this long: treat as a battery change (new first arm)
FORWARD_SKIP = {0x3A}  # radio-sync frames mwp has no use for (as crsf_bridge.py)


def _crc8_of(b):
    for _ in range(8):
        b = ((b << 1) ^ 0xD5) & 0xFF if b & 0x80 else (b << 1) & 0xFF
    return b


CRC8 = bytes(_crc8_of(b) for b in range(256))   # DVB-S2, as CRSF


def crc8(data):
    c = 0
    for b in data:
        c = CRC8[c ^ b]
    return c


def frames(buf):
    """Take complete CRC-valid CRSF frames out of buf (bytearray, consumed).
    Works on raw serial bytes and on UDP data with or without a wrapper."""
    out, i = [], 0
    while len(buf) - i >= 4:
        n = buf[i + 1]
        if buf[i] not in SYNC or not 2 <= n <= 62:
            i += 1
            continue
        end = i + 2 + n
        if end > len(buf):
            break
        if crc8(buf[i + 2:end - 1]) == buf[end - 1]:
            out.append(bytes(buf[i:end]))
            i = end
        else:
            i += 1
    del buf[:i]
    return out


def dbm(b):
    """RSSI byte to dBm. CRSF spec: positive, meaning -dBm (60 = -60 dBm).
    ExpressLRS sends it already negative as a signed byte (248 = -8 dBm)."""
    return b - 256 if b > 127 else -b


class Decoder:
    """Turns CRSF frames into feed updates, and works out home and vario."""

    def __init__(self, home_rule=None):
        self.home_rule = home_rule   # replay uses the recorded rule; live follows settings
        self.mode = None          # last flight mode text
        self.armed = None
        self.armed_once = False   # since power-on (for INAV's FIRST_ARM)
        self.gps = None           # (time, lat, lon, alt) of the last good fix
        self.want_home = False    # armed without a fix: take the next fix
        self.last_frame = 0.0
        self.vario_time = 0.0     # last real vario frame
        self.alt_hist = []        # (time, alt) for vario from GPS height
        self.connected = False
        self.after_gap = False    # long silence: the next flight mode tells new battery or link loss

    def frame(self, f, now):
        kind, p = f[2], f[3:-1]
        if now - self.last_frame > POWER_OFF_S and self.last_frame:
            # Long silence: a new battery, or the radio link lost in flight. Old fixes are not
            # used; home and the last position stay on the map (needed to find the aircraft).
            # The first flight mode decides (mode_frame).
            self.after_gap = True
            self.armed = None
            self.gps = None
            self.alt_hist.clear()
            if self.want_home:   # INAV may have set home during the silence: not known where
                self.want_home = False
                feed.publish(home_note="no telemetry before the GPS fix: home unknown")
        self.last_frame = now
        if not self.connected:
            self.connected = True
            feed.publish(connected=True)
        try:
            handler = HANDLERS.get(kind)
            if handler:
                handler(self, p, now)
        except (struct.error, IndexError):
            pass   # short frame: ignore (a short battery frame used to stop telemetry until restart)

    def tick(self, now):
        """Called about once a second, also when nothing arrives."""
        if self.connected and now - self.last_frame > NO_DATA_S:
            self.connected = False
            feed.publish(connected=False)

    # ---- frame types ---------------------------------------------------------
    def gps_frame(self, p, now):
        lat, lon, spd, hdg, alt, sats = struct.unpack(">iiHHHB", p[:15])
        lat, lon, alt = lat / 1e7, lon / 1e7, alt - 1000   # alt: metres ASL
        good = not (lat == 0 and lon == 0)
        # one update for the whole message (the page gets it at once); 0,0 (no fix) is not plotted.
        # CRSF has no fix type: count a position with 4+ satellites as 3D
        feed.position(lat, lon, alt, speed_ms=round(spd / 36, 2), course_deg=hdg / 100, sats=sats,
                      fix=3 if good and sats >= 4 else 0)
        if not good or sats < 4:
            self.gps = None
            self.alt_hist.clear()
            return
        self.gps = (now, lat, lon, alt)
        if self.want_home:
            self.want_home = False
            self.armed_once = True
            self.set_home(lat, lon, "first fix after arming")
        # vario from GPS height when the FC sends no vario frame
        self.alt_hist = [(t, a) for t, a in self.alt_hist if now - t <= 3] + [(now, alt)]
        if now - self.vario_time > 3 and len(self.alt_hist) >= 3:
            t0, a0 = self.alt_hist[0]
            if now - t0 >= 1.5:
                feed.publish(vario_ms=round((alt - a0) / (now - t0), 1))

    def vario_frame(self, p, now):
        (v,) = struct.unpack(">h", p[:2])
        self.vario_time = now
        feed.publish(vario_ms=v / 100)

    def battery_frame(self, p, now):
        v, a = struct.unpack(">HH", p[:4])
        mah = int.from_bytes(p[4:7], "big")
        feed.publish(volt_v=v / 10, amp_a=a / 10, mah=mah, batt_pct=p[7])

    def link_frame(self, p, now):
        r1, r2, lq, snr, ant, mode, pwr, drssi, dlq, dsnr = struct.unpack(">BBBbBBBBBb", p[:10])
        feed.publish(lq_up=lq, lq_down=dlq, rssi_up_dbm=dbm(r2 if ant else r1),
                     snr_up=snr, rssi_down_dbm=dbm(drssi), snr_down=dsnr, rf_mode=mode,
                     tx_mw=TX_MW[pwr] if pwr < len(TX_MW) else None, link_time=time.time())

    def attitude_frame(self, p, now):
        pitch, roll, yaw = struct.unpack(">hhh", p[:6])   # radians * 10000
        deg = lambda r: math.degrees(r / 10000)
        feed.publish(pitch_deg=round(deg(pitch), 1), roll_deg=round(deg(roll), 1),
                     heading_deg=round(deg(yaw) % 360, 1))

    def mode_frame(self, p, now):
        text = p.split(b"\0")[0].decode("ascii", "replace").strip()
        armed = not (text.rstrip("*") in DISARMED or text.endswith("*"))
        was = self.armed
        self.mode, self.armed = text, armed
        if self.after_gap:
            self.after_gap = False
            if not armed:   # maybe a new battery: the next arm may be INAV's first (FIRST_ARM)
                self.armed_once = False
            # still armed: the link was lost in flight and INAV kept its home, so does the app
        if not armed and self.want_home:
            self.want_home = False
            feed.publish(home_note="disarmed before GPS fix: home unknown")
        if not armed and text == "WAIT":
            # INAV shows WAIT after power-on while it waits for the GPS: a new battery.
            # Like INAV, forget the old home (the next arm sets it) and count the next
            # arm as the first one (FIRST_ARM)
            self.armed_once = False
            self.gps = None
            if feed.state["home_lat"] is not None:
                feed.publish(home_lat=None, home_lon=None, home_note="none yet: new power-on (WAIT)")
        feed.publish(flight_mode=text, armed=armed)
        if armed and was is False:   # seen disarmed, now armed: INAV sets home now
            first = not self.armed_once
            if first or (self.home_rule or settings["home_rule"]) == "EACH_ARM":
                g = self.gps
                if g and now - g[0] <= 2:
                    self.armed_once = True
                    self.set_home(g[1], g[2], "arm point")
                else:
                    self.want_home = True
                    feed.publish(home_lat=None, home_lon=None, home_note="armed without GPS: home at the next fix")
        elif armed and was is None and feed.state["home_lat"] is None:
            feed.publish(home_note="already armed when the app started listening: "
                                   "home unknown (set it on the map)")

    def set_home(self, lat, lon, how):
        feed.publish(home_lat=lat, home_lon=lon,
                     home_note=f"{how} {time.strftime('%H:%M:%S')}")


HANDLERS = {0x02: Decoder.gps_frame, 0x07: Decoder.vario_frame,
            0x08: Decoder.battery_frame, 0x14: Decoder.link_frame,
            0x1E: Decoder.attitude_frame, 0x21: Decoder.mode_frame}


# ---- readers -------------------------------------------------------------------
class Forward:
    """Copy of every frame to mwp (one frame per datagram, like crsf_bridge.py)."""

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, f):
        if settings["to_mwp"] and f[2] not in FORWARD_SKIP:
            try:
                self.sock.sendto(f, ("127.0.0.1", int(settings["mwp_port"])))
                status["forwarded"] += 1
            except OSError:
                pass


def open_serial(path):
    """Linux: a raw file descriptor. Windows: a pyserial port (COM3...), read with a timeout."""
    if WINDOWS:
        import serial   # pyserial
        return serial.Serial(path, 115200, timeout=0.5)   # USB VCP: the speed is not used
    import termios
    import tty
    fd = os.open(path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        tty.setraw(fd)   # raw: no byte translation
        a = termios.tcgetattr(fd)
        a[6][termios.VMIN], a[6][termios.VTIME] = 1, 0
        termios.tcsetattr(fd, termios.TCSANOW, a)
    except termios.error:
        pass   # not a terminal (e.g. a test pipe): read it as is
    return fd


def run(my_gen):
    """Read the chosen radio input until the settings change."""
    src = settings["source"]
    dec, fwd, counts = DEC, Forward(), {}
    rec = Recorder(src)
    fd = sock = None
    bufs = {}
    last_report = clock()
    status.update(open=False, error=None, frames=0, rate={}, forwarded=0, **{"from": None})
    try:
        while gen == my_gen:
            now = clock()
            if fd is None and sock is None:   # (re)open
                try:
                    if src == "usb":
                        fd = open_serial(settings["usb_dev"])
                    else:
                        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                        if not WINDOWS:   # on Windows this would let two programs share the port
                            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                        sock.bind(("0.0.0.0", int(settings["udp_port"])))
                    status.update(open=True, error=None)
                except OSError as e:
                    fd = sock = None
                    hint = ""
                    if src == "usb" and WINDOWS:
                        hint = " (radio not plugged in, not in USB Serial (VCP) mode, or another COM port: see Device Manager)"
                    elif src == "usb" and e.errno == 13:
                        hint = " (run once: sudo usermod -aG dialout $USER, then log out and in)"
                    elif src == "usb" and e.errno == 2:
                        hint = " (radio not plugged in, or not in USB Serial (VCP) mode)"
                    elif src == "udp" and e.errno in (98, 10048):   # address in use: Linux, Windows
                        hint = " (another program uses this port, e.g. mwp: close it, or start it on another port and tick 'Also send to mwp')"
                    status.update(open=False, error=f"{e.strerror or e}{hint}")
                    dec.tick(now)
                    for _ in range(20):
                        if gen != my_gen:
                            return
                        time.sleep(0.1)
                    continue
            data = None
            if fd is not None and WINDOWS:   # pyserial: waits up to 0.5 s, b"" = nothing yet
                data = fd.read(fd.in_waiting or 1)
                r = bool(data)
            else:
                r, _, _ = select.select([fd if fd is not None else sock], [], [], 0.5)
            now = clock()
            if r:
                if fd is not None:
                    if data is None:
                        data = os.read(fd, 1024)
                        if not data:
                            raise OSError(0, "radio disconnected")
                    key = "usb"
                else:
                    data, addr = sock.recvfrom(4096)
                    key = addr[0]
                    status["from"] = f"{addr[0]}:{addr[1]}"
                buf = bufs.setdefault(key, bytearray())
                buf.extend(data)
                if len(buf) > 8192:
                    del buf[:-1024]
                for f in frames(buf):
                    status["frames"] += 1
                    counts[f[2]] = counts.get(f[2], 0) + 1
                    with _lock:
                        if gen != my_gen:
                            return
                        dec.frame(f, now)
                    fwd.send(f)
                    rec.frame(f, now, dec.armed)
            with _lock:
                if gen != my_gen:
                    return
                dec.tick(now)
            rec.tick(now)
            if now - last_report >= 5:
                status["rate"] = {f"0x{k:02X}": round(n / (now - last_report), 1)
                                  for k, n in sorted(counts.items())}
                counts.clear()
                last_report = now
    except OSError as e:   # pyserial's SerialException is an OSError too
        status.update(open=False, error=e.strerror or str(e))
        time.sleep(1)
    finally:
        rec.close()
        fwd.sock.close()
        if fd is not None:
            if WINDOWS:
                fd.close()
            else:
                os.close(fd)
        if sock is not None:
            sock.close()


# ---- flight recording ---------------------------------------------------------------
# Every flight is saved (config.ini [recording] record_flights) as JSON lines:
#   first line  {"type": "header", ...}  with the mission loaded in the app at arming
#   then        {"t": seconds, "x": "<CRSF frame as hex>"}  every frame as received
REC_DIR = DATA / "recordings"
REC_BEFORE_S, REC_AFTER_S = 30, 10
REC_RETRY_S = 30   # a recording that failed (the disk is full) is tried again after this
mission_text = lambda: None   # app.py sets this: the mission loaded in the page
recording_now = {"name": None}


class Recorder:
    def __init__(self, source):
        self.source = source
        self.pre = collections.deque()   # last REC_BEFORE_S seconds, while not recording
        self.fh, self.t0, self.stop_at, self.last = None, None, None, 0.0
        self.retry_at = -math.inf        # after a failure (the disk is full): not before this time

    def frame(self, f, now, armed):
        self.last = now
        if self.fh:
            self.write(f, now)
            if not self.fh:   # it failed
                return
            if armed:
                self.stop_at = None
            elif self.stop_at is None:
                self.stop_at = now + REC_AFTER_S
            elif now >= self.stop_at:
                self.close()
            return
        self.pre.append((now, f))
        while self.pre and now - self.pre[0][0] > REC_BEFORE_S:
            self.pre.popleft()
        if armed and now >= self.retry_at and config().get("record_flights", True):
            self.open(now)

    def open(self, now):
        name = time.strftime("flight_%Y%m%d_%H%M%S.jsonl")
        self.t0 = self.pre[0][0] if self.pre else now
        try:
            mission = mission_text()
        except Exception:
            mission = None
        selection = mission if isinstance(mission, dict) else {"text": mission}
        start = time.time() - (now - self.t0)   # by the computer's clock as it is now, like the file name
        header = json.dumps({"type": "header", "version": 2, "start": start,
                             "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start)),
                             "source": self.source, "home_rule": settings["home_rule"],
                             "mission": selection.get("text"), "mission_no": selection.get("mission", 1)})
        try:
            REC_DIR.mkdir(exist_ok=True)
            self.fh = open(REC_DIR / name, "w", buffering=1)
            self.fh.write(header + "\n")
        except OSError as e:
            self.failed(e, now)
            try:
                (REC_DIR / name).unlink()   # nothing in it
            except OSError:
                pass
            return
        recording_now["name"] = name
        for t, f in self.pre:
            self.write(f, t)
            if not self.fh:
                return
        self.pre.clear()
        print("Recording the flight:", name)

    def write(self, f, t):
        try:
            self.fh.write(json.dumps({"t": round(t - self.t0, 3), "x": f.hex()}) + "\n")
        except OSError as e:
            self.failed(e, self.last)

    def failed(self, e, now):
        """The telemetry goes on without a recording; a new file is tried in a while."""
        print("Cannot record the flight:", e)
        self.retry_at = now + REC_RETRY_S
        self.close()

    def tick(self, now):
        # 10 s after disarming (even if the radio went quiet), or telemetry gone for good
        if self.fh and ((self.stop_at is not None and now >= self.stop_at) or now - self.last > POWER_OFF_S):
            self.close()

    def close(self):
        if self.fh:
            try:
                self.fh.close()
            except OSError:
                pass
            if recording_now["name"]:
                print("Recording saved:", recording_now["name"])
            self.fh, self.stop_at = None, None
            recording_now["name"] = None


_infos = {}   # name -> (size and date of the file, its recording_info): the page asks for the list every few seconds


def recording_info(path):
    """Header, length and arm / disarm times of a recording (None if unreadable)."""
    try:
        st = path.stat()
        stamp = st.st_mtime_ns, st.st_size
        if _infos.get(path.name, (None,))[0] != stamp:
            _infos[path.name] = stamp, _read_info(path)
        info = _infos[path.name][1]
        return info and dict(info)
    except OSError:
        return None


def _read_info(path):
    try:
        with open(path, "rb") as fh:
            head = json.loads(fh.readline())
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 400))
            tail = fh.read().decode("ascii", "replace").strip().splitlines()
        dur = 0
        for line in reversed(tail):
            try:
                t = float(json.loads(line)["t"])
                if math.isfinite(t) and t >= 0:
                    dur = t
                    break
            except (ValueError, TypeError, KeyError, OverflowError):
                continue
        return {"name": path.name, "started": head.get("started", path.stem), "dur": dur,
                "mission": bool(head.get("mission"))}
    except (OSError, ValueError, IndexError, AttributeError):
        return None


def list_recordings():
    if not REC_DIR.is_dir():
        return []
    out = [recording_info(p) for p in sorted(REC_DIR.glob("flight_*.jsonl"), reverse=True)]
    return [r for r in out if r and r["name"] != recording_now["name"]]


def recording_selection(name):
    p = REC_DIR / Path(name).name
    try:
        with open(p, encoding="utf-8") as fh:
            head = json.loads(fh.readline())
        n = head.get("mission_no")
        return {"mission": head.get("mission"), "mission_no": n if type(n) is int and n >= 1 else None}
    except (OSError, ValueError, AttributeError):
        return {"mission": None, "mission_no": None}


def recording_mission(name):
    return recording_selection(name)["mission"]


# ---- demo flight -------------------------------------------------------------------------
# A recorded flight that ships with the app (demo/, made with test/fake_flight.py on
# demo/demo_flight.mission). "Load demo flight" copies it into the recordings and replays it.
DEMO_FILE = APP / "demo" / "demo_flight.jsonl"
DEMO_NAME = "flight_demo.jsonl"


def load_demo():
    """Copy the demo recording into recordings/ (if missing or changed) and replay it."""
    if not DEMO_FILE.is_file():
        raise ValueError("the demo flight is missing from this install")
    REC_DIR.mkdir(parents=True, exist_ok=True)
    dst = REC_DIR / DEMO_NAME
    data = DEMO_FILE.read_bytes()
    if not dst.is_file() or dst.read_bytes() != data:
        dst.write_bytes(data)
    if settings["source"] == "replay" and settings["replay_file"] == DEMO_NAME and replay["file"] == DEMO_NAME:
        replay_control("seek", 0)   # already loaded: play it again from the start
        return replay_control("play")
    # not saved: the next start comes back to the source chosen before (radio), not the demo
    return apply({"source": "replay", "replay_file": DEMO_NAME}, save=False)


# ---- replay -----------------------------------------------------------------------------
replay = {"file": None, "frames": [], "dur": 0.0, "pos": 0.0, "playing": False, "speed": 1,
          "marks": [], "mission": False, "skipped": 0, "error": None, "seek": None, "start": 0.0, "home_rule": None}
_replay_lock = threading.Lock()


def load_replay(name):
    replay.update(file=name, frames=[], dur=0.0, pos=0.0, playing=False, marks=[], mission=False,
                  error=None, seek=None, skipped=0)
    try:
        with open(REC_DIR / name, "rb") as fh:
            head = json.loads(fh.readline())
            if not isinstance(head, dict):
                raise ValueError("invalid recording header")
            start = float(head.get("start", 0))
            if not math.isfinite(start):
                raise ValueError("invalid start time")
            raw = []   # [(time as written, frame)]
            skipped = 0
            for line in fh:
                try:
                    d = json.loads(line)
                    t, frame = float(d["t"]), bytes.fromhex(d["x"])
                    if not math.isfinite(t):
                        raise ValueError("invalid frame time")
                    if len(frame) < 4 or frame[1] + 2 != len(frame) or frames(bytearray(frame)) != [frame]:
                        raise ValueError("invalid frame")
                    if raw and t < raw[-1][0]:
                        before = raw[-2][0] if len(raw) > 1 else 0.0
                        if t >= before and raw[-1][0] - before > POWER_OFF_S:
                            raw.pop()   # one time far ahead of both its neighbours: that line is damaged
                            skipped += 1
                    raw.append((t, frame))
                except (ValueError, KeyError, TypeError, OverflowError):
                    skipped += 1
            # Frames are in the order they came in. Before 0.579 their times could jump back (the
            # computer's clock was corrected in flight): the replay goes on from the last time.
            follow = Clock()
            frs = [(follow(t), frame) for t, frame in raw]
            replay["skipped"] = skipped
            if not frs:
                raise ValueError("no valid telemetry frames")
    except (OSError, ValueError, TypeError, OverflowError) as e:
        replay["error"] = f"cannot read {name}: {e}"
        return
    marks, armed = [], None
    for t, f in frs:   # arm / disarm moments for the timeline
        if f[2] == 0x21:
            text = f[3:-1].split(b"\0")[0].decode("ascii", "replace").strip()
            a = not (text.rstrip("*") in DISARMED or text.endswith("*"))
            if armed is not None and a != armed:
                marks.append([t, "arm" if a else "disarm"])
            armed = a
    replay.update(frames=frs, dur=frs[-1][0] if frs else 0.0, marks=marks,
                  home_rule=head.get("home_rule") if head.get("home_rule") in ("FIRST_ARM", "EACH_ARM") else None,
                  mission=bool(head.get("mission")), start=start, playing=True)


def replay_control(action, value=None):
    with _replay_lock:
        if action == "play":
            if replay["pos"] >= replay["dur"]:
                replay["seek"] = 0.0
            replay["playing"] = True
        elif action == "pause":
            replay["playing"] = False
        elif action == "speed":
            v = float(value)
            if v not in (1, 2, 4, 8, 16):
                raise ValueError("speed must be 1, 2, 4, 8 or 16")
            replay["speed"] = v
        elif action == "seek":
            replay["seek"] = max(0.0, min(float(value), replay["dur"]))
        else:
            raise ValueError("unknown replay action")
    return info()


def run_replay(my_gen):
    """Play a recording through the same decoder as live telemetry (nothing is sent anywhere)."""
    name = settings["replay_file"]
    status.update(open=False, error=None, frames=0, rate={}, forwarded=0, **{"from": None})
    if not name:
        status["error"] = "choose a recording"
        while gen == my_gen:
            time.sleep(0.2)
        return
    if replay["file"] != name or not replay["frames"]:
        load_replay(name)
    if replay["error"]:
        status["error"] = replay["error"]
        while gen == my_gen:
            time.sleep(0.2)
        return
    status.update(open=True, **{"from": name})
    frs, idx = replay["frames"], 0

    def restart():
        global DEC
        DEC = Decoder(replay["home_rule"])
        feed.reset("replay")
        return 0

    idx = restart()
    replay["pos"] = 0.0
    last = time.monotonic()
    while gen == my_gen:
        with _replay_lock:
            seek, replay["seek"] = replay["seek"], None
            playing, speed = replay["playing"], replay["speed"]
        if seek is not None:
            if seek < replay["pos"]:
                idx = restart()
            while idx < len(frs) and frs[idx][0] <= seek:   # fast forward, no waiting
                DEC.frame(frs[idx][1], replay["start"] + frs[idx][0])
                idx += 1
            replay["pos"] = seek
        now = time.monotonic()
        if playing:
            replay["pos"] = min(replay["dur"], replay["pos"] + (now - last) * speed)
            while idx < len(frs) and frs[idx][0] <= replay["pos"]:
                DEC.frame(frs[idx][1], replay["start"] + frs[idx][0])
                status["frames"] += 1
                idx += 1
            if idx >= len(frs):
                replay["playing"] = False
        last = now
        DEC.tick(replay["start"] + replay["pos"])
        time.sleep(0.02)


DEC = Decoder()   # kept across reconnects (arm state, first arm); new on source change


def worker():
    while True:
        my_gen = gen
        try:
            if settings["source"] == "replay":
                run_replay(my_gen)
                continue
            run(my_gen)
        except Exception:   # a bug must not stop telemetry for the rest of the session
            import traceback
            traceback.print_exc()
            status.update(open=False, error="telemetry reader error (see the terminal): trying again")
            time.sleep(1)
        if gen == my_gen:   # device lost: report it and try again
            feed.publish(connected=False)


# ---- settings ------------------------------------------------------------------
def clean(new):
    s = dict(settings)
    for k, v in (new or {}).items():
        if k not in DEFAULTS:
            continue
        if k == "source" and v not in ("usb", "udp", "replay"):
            raise ValueError("source must be usb, udp or replay")
        if k == "replay_file":
            v = str(v)
            if v and (Path(v).name != v or not v.endswith(".jsonl") or not (REC_DIR / v).is_file()):
                raise ValueError("unknown recording")
        if k == "home_rule" and v not in ("FIRST_ARM", "EACH_ARM"):
            raise ValueError("home rule must be FIRST_ARM or EACH_ARM")
        if k in ("udp_port", "mwp_port"):
            v = int(v)
            if not 1 <= v <= 65535:
                raise ValueError("port must be 1-65535")
        if k == "usb_dev":
            v = str(v).strip()
            if WINDOWS and not re.fullmatch(r"COM\d{1,3}", v, re.I):
                raise ValueError("USB port must be like COM3 (see Device Manager > Ports)")
            if not WINDOWS and not v.startswith("/dev/"):
                raise ValueError("USB device must be like /dev/ttyACM0")
        if k == "to_mwp":
            v = bool(v)
        s[k] = v
    if s["source"] == "udp" and s["to_mwp"] and s["udp_port"] == s["mwp_port"]:
        raise ValueError("mwp needs a different port than the radio")
    return s


def apply(new, save=True):
    global settings, gen
    s = clean(new)
    with _lock:
        endpoint = {"usb": "usb_dev", "udp": "udp_port", "replay": "replay_file"}[s["source"]]
        changed_src = s["source"] != settings["source"] or s[endpoint] != settings[endpoint]
        settings = s
        if changed_src:
            gen += 1
            status.update(open=False, error=None, frames=0, rate={}, forwarded=0, **{"from": None})
            if feed.state["source"] != "demo":
                global DEC
                DEC = Decoder()
                feed.reset(s["source"])
    if save:
        try:
            SETTINGS_FILE.write_text(json.dumps(settings, indent=1))
        except OSError:
            pass
    return info()


# ---- config.ini: settings you edit by hand (created on the first start) ----------
CONFIG_FILE = DATA / "config.ini"
MARKER_TEXT = """
# Waypoint altitude marker (pfd style): a magenta copy of the altitude box on the
# altitude tape, at the altitude of one waypoint of the loaded mission. It starts on
# the closest waypoint (WP1 if the mission ends at home and the UAV is still there),
# stays while the UAV gets closer, then moves to the next one in order:
#   marker_switch_after_m: once the UAV is this many metres further away than the
#                          closest it got
#   marker_switch_early:   yes = also as soon as it moves away and the next waypoint
#                          is closer (needed when waypoints are closer together than
#                          marker_switch_after_m)
#   marker_gps_jitter_m:   moving away by less than this does not count (GPS noise)
altitude_marker = yes
marker_mode = normal
marker_switch_after_m = 150
marker_switch_early = yes
marker_gps_jitter_m = 5
"""

RATE_TEXT = """
# How fast the page follows the aircraft. It updates the moment new data arrives,
# so it adapts by itself to your link (ELRS packet rate, telemetry ratio): faster
# telemetry = faster updates. These are only upper limits, in times per second;
# lower them if a slow computer struggles.
#   hud_max_rate:      telemetry panel (horizon, heading, speed, altitude, position),
#                      on each GPS or attitude message
#   waypoint_max_rate: distance to the next waypoint and the approach scope (zoomed
#                      map near a waypoint), on each new GPS position
#   map_max_rate:      aircraft on the map, clearance box and graph, on each new GPS
#                      position (the heaviest part: lower = less work)
hud_max_rate = 30
waypoint_max_rate = 30
map_max_rate = 10
"""

BATTERY_TEXT = """
[battery]
# The pack, for the battery box in the telemetry panel. Its colour shows the charge
# left: green above 66 %, orange 33-66 %, red below 33 %. The charge is worked out
# for Molicel P42A cells (datasheet resting curve, 23 C) from the volts per cell,
# with the voltage lost under load added back (current per cell x cell resistance).
# Cells in series (6 for 6S). 0 = guess from the highest voltage seen.
cells_series = 6
# Cells in parallel (2 for 6S2P): the current is shared between them.
cells_parallel = 2
# Resistance of one cell in milliohm (P42A datasheet: 16, DC 10 A / 1 s).
# 0 = no correction for the load.
cell_mohm = 16
"""

ADSB_TEXT = """# ===================================================================== AIRCRAFT (ADS-B)
[adsb]
# Real aircraft around an airport, from adsb.fi (free for personal, non-commercial use).
# Information only, not for avoiding traffic: many aircraft and drones send no ADS-B.
# The aircraft button on the map (above the theme button) turns it on and off and
# saves the choice here. no = no requests to adsb.fi.
enabled = yes
# The airport: ICAO code (4 letters, SABE = Aeroparque, SAEZ = Ezeiza) or IATA code
# (3 letters, AEP, EZE). Aircraft within 10 km of it and below 3000 m are shown.
# Codes: airports.csv.
airport = SABE
# All ADS-B settings: the README at the end of config.ini.
"""

# The file made at the first start: every setting, then a README with a note on each.
# config_layout.py holds the settings, their defaults and the notes.
import config_layout
CONFIG_TEXT = config_layout.render()
ALTITUDE_MODES = ("asl", "relative", "keep")   # [waypoints] altitude_mode, asl = default
_config = {"mtime": None, "values": {"invert_pitch": True, "invert_roll": False, "record_flights": True,
                                     "altitude_mode": "asl", "udp_port": None, "recheck_delay_s": 3.0,
                                     "trace": False, "panel_style": "pfd",
                                     "building_layers": ["city", "openbuildings"], "show_areas": False,
                                     "cells_series": 6, "cells_parallel": 2, "cell_mohm": 16.0,
                                     "hud_max_rate": 30.0, "waypoint_max_rate": 30.0, "map_max_rate": 10.0,
                                     "uav_icon_rate": 30.0,
                                     "altitude_marker": True, "marker_mode": "normal",
                                     "marker_switch_after_m": 150.0,
                                     "marker_switch_early": True, "marker_gps_jitter_m": 5.0},
           "error": None}


@config_file.synchronized
def _set_map_line(key, value):
    """Rewrite only the `key = value` line of config.ini [map] (comments and other settings stay)."""
    config()   # creates config.ini if it is missing
    config_file.write_text(CONFIG_FILE, config_file.with_option(config_file.read_text(CONFIG_FILE), "map", key, value))


def set_building_layers(value):
    """The page's "Map shows" choice: config.ini [map] building_layers."""
    layers = [v.strip().lower() for v in str(value or "").split(",") if v.strip()]
    if (not layers or len(set(layers)) != len(layers)
            or not (layers == ["all"] or set(layers) <= {"city", "openbuildings"})):
        raise ValueError("use city and/or openbuildings, in order, or all")
    _set_map_line("building_layers", ", ".join(layers))
    return {"ok": True, "building_layers": layers}


def set_show_areas(value):
    """The page's "Downloaded areas on the map" switch: config.ini [map] show_areas."""
    if not isinstance(value, bool):
        raise ValueError("show_areas must be true or false")
    _set_map_line("show_areas", "yes" if value else "no")
    return {"ok": True, "show_areas": value}


@config_file.synchronized
def config_text():
    """Return the editor text and an opaque revision for those exact bytes."""
    config()
    data, revision = config_file.snapshot(CONFIG_FILE)
    text = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    return {"text": text, "mtime": revision}



@config_file.synchronized
def save_config_text(text, mtime=None):
    """Write config.ini from the page's editor. Refused if it is not a valid ini file, or if the
    file changed on disk since the page loaded it (mtime), so no edit is lost silently."""
    import configparser
    if not isinstance(text, str) or len(text) > 200_000:
        raise ValueError("send the config.ini text (at most 200 kB)")
    try:
        configparser.ConfigParser(interpolation=None).read_string(text)
    except configparser.Error as e:
        raise ValueError("config.ini would have an error: " + str(e).splitlines()[0][:200]) from None
    if mtime is not None:
        try:
            _, revision = config_file.snapshot(CONFIG_FILE)
        except FileNotFoundError:
            revision = None
        if revision != str(mtime):
            raise ValueError("config.ini changed on disk since it was loaded: press Reload, then edit again")
    tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
    tmp.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    tmp.replace(CONFIG_FILE)
    return config_text()


@config_file.synchronized
def config():
    """Values from config.ini, re-read whenever the file changes."""
    import configparser
    try:
        if not CONFIG_FILE.exists():
            CONFIG_FILE.write_text(CONFIG_TEXT, encoding="utf-8", errors="surrogateescape")
        mtime = config_file.cache_stamp(CONFIG_FILE)
        if mtime != _config["mtime"]:
            original = CONFIG_FILE.read_bytes()   # the backup if this start converts it (below)
            cp = configparser.ConfigParser(interpolation=None)
            cp.read_string(config_file.read_text(CONFIG_FILE))
            if not cp.has_option("telemetry", "hud_max_rate"):   # from before the rate limits: add them once
                text = config_file.read_text(CONFIG_FILE)
                if cp.has_section("telemetry"):
                    text = re.sub(r"(?m)^(udp_port\s*=.*)$", lambda m: m.group(1) + "\n" + RATE_TEXT, text, count=1) \
                        if re.search(r"(?m)^udp_port\s*=", text) else \
                        re.sub(r"(?m)^\[telemetry\]\s*$", lambda m: "[telemetry]\n" + RATE_TEXT, text, count=1)
                else:
                    text += "\n[telemetry]\n" + RATE_TEXT
                CONFIG_FILE.write_text(text, encoding="utf-8", errors="surrogateescape")
                cp = configparser.ConfigParser(interpolation=None)
                cp.read_string(text)
                mtime = config_file.cache_stamp(CONFIG_FILE)
            if cp.has_section("horizon") and not cp.has_option("horizon", "altitude_marker"):
                # from before the waypoint altitude marker: add its settings once, after panel_style
                text = config_file.read_text(CONFIG_FILE)
                if re.search(r"(?m)^panel_style\s*=", text):
                    text = re.sub(r"(?m)^(panel_style\s*=.*)$", lambda m: m.group(1) + "\n" + MARKER_TEXT, text, count=1)
                else:
                    text = re.sub(r"(?m)^\[horizon\]\s*$", lambda m: "[horizon]\n" + MARKER_TEXT, text, count=1)
                CONFIG_FILE.write_text(text, encoding="utf-8", errors="surrogateescape")
                cp = configparser.ConfigParser(interpolation=None)
                cp.read_string(text)
                mtime = config_file.cache_stamp(CONFIG_FILE)
            if cp.has_option("telemetry", "map_max_rate") and not cp.has_option("telemetry", "waypoint_max_rate"):
                # written by the version before the split: add the waypoint limit; a map limit still at
                # that version's 30 becomes the new 10 (the waypoint part keeps 30)
                text = config_file.read_text(CONFIG_FILE)
                text = re.sub(r"(?m)^#   map_max_rate: aircraft on the map, clearance, distance to the next waypoint and\n"
                              r"#\s+the approach scope, on each new GPS position.*\n", "", text, count=1)
                text = re.sub(r"(?m)^map_max_rate\s*=\s*(\S+).*$",
                              lambda m: ("# waypoint_max_rate: distance to the next waypoint and the approach scope\n"
                                         "waypoint_max_rate = 30\n# map_max_rate: aircraft on the map, clearance, graph\n"
                                         "map_max_rate = " + ("10" if m.group(1) in ("30", "30.0") else m.group(1))),
                              text, count=1)
                CONFIG_FILE.write_text(text, encoding="utf-8", errors="surrogateescape")
                cp = configparser.ConfigParser(interpolation=None)
                cp.read_string(text)
                mtime = config_file.cache_stamp(CONFIG_FILE)
            if not cp.has_section("battery"):   # config.ini from before [battery]: add it once
                with CONFIG_FILE.open("a", encoding="utf-8", errors="surrogateescape") as f:
                    f.write("\n" + BATTERY_TEXT)
                cp.read_string(BATTERY_TEXT)
                mtime = config_file.cache_stamp(CONFIG_FILE)
            if not cp.has_section("adsb"):   # config.ini from before [adsb]: add it once
                with CONFIG_FILE.open("a", encoding="utf-8", errors="surrogateescape") as f:
                    f.write("\n" + ADSB_TEXT)
                cp.read_string(ADSB_TEXT)
                mtime = config_file.cache_stamp(CONFIG_FILE)
            new_layout = config_layout.migrate(config_file.read_text(CONFIG_FILE))
            if new_layout:
                # once: every setting in order with its default, notes at the end. Every value set
                # and every line this version does not use are kept; the old file is saved first.
                backup = CONFIG_FILE.with_name("config.ini.bak")
                n = 1
                while backup.exists():
                    n += 1
                    backup = CONFIG_FILE.with_name(f"config.ini.bak{n}")
                backup.write_bytes(original)   # the file as it was, before any step above
                tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
                tmp.write_text(new_layout, encoding="utf-8", errors="surrogateescape")
                tmp.replace(CONFIG_FILE)
                print(f"config.ini: all settings listed in order, notes at the end (old file: {backup.name})")
                cp = configparser.ConfigParser(interpolation=None)
                cp.read_string(new_layout)
                mtime = config_file.cache_stamp(CONFIG_FILE)
            h = cp["horizon"] if cp.has_section("horizon") else {}
            vals = {
                "invert_pitch": cp.getboolean("horizon", "invert_pitch", fallback=True) if h else True,
                "invert_roll": cp.getboolean("horizon", "invert_roll", fallback=False) if h else False,
                "record_flights": cp.getboolean("recording", "record_flights", fallback=True),
                "altitude_mode": cp.get("waypoints", "altitude_mode", fallback="asl").strip().lower(),
                "udp_port": cp.getint("telemetry", "udp_port", fallback=None),
                "recheck_delay_s": cp.getfloat("waypoints", "recheck_delay_s", fallback=3.0),
                "trace": cp.getboolean("debug", "trace", fallback=False),
                "panel_style": cp.get("horizon", "panel_style", fallback="pfd").strip().lower(),
                "altitude_marker": cp.getboolean("horizon", "altitude_marker", fallback=True),
                "marker_mode": cp.get("horizon", "marker_mode", fallback="normal").strip().lower(),
                "marker_switch_after_m": cp.getfloat("horizon", "marker_switch_after_m", fallback=150.0),
                "marker_switch_early": cp.getboolean("horizon", "marker_switch_early", fallback=True),
                "marker_gps_jitter_m": cp.getfloat("horizon", "marker_gps_jitter_m", fallback=5.0),
                "building_layers": [v.strip().lower() for v in cp.get(
                    "map", "building_layers", fallback="city, openbuildings").split(",") if v.strip()],
                "show_areas": cp.getboolean("map", "show_areas", fallback=False),
                "cells_series": cp.getint("battery", "cells_series", fallback=6),
                "cells_parallel": cp.getint("battery", "cells_parallel", fallback=2),
                "cell_mohm": cp.getfloat("battery", "cell_mohm", fallback=16.0),
                "hud_max_rate": cp.getfloat("telemetry", "hud_max_rate", fallback=30.0),
                "waypoint_max_rate": cp.getfloat("telemetry", "waypoint_max_rate", fallback=30.0),
                "map_max_rate": cp.getfloat("telemetry", "map_max_rate", fallback=10.0),
                "uav_icon_rate": cp.getfloat("map", "uav_icon_rate", fallback=30.0)}
            # check everything first: a wrong value keeps the last good settings
            if not 0 <= vals["recheck_delay_s"] <= 600:
                raise ValueError(f"recheck_delay_s = {vals['recheck_delay_s']:g} must be 0-600 seconds")
            port = vals["udp_port"]
            if port is not None and not 1 <= port <= 65535:
                raise ValueError(f"udp_port = {port} must be 1-65535")
            layers = vals["building_layers"]
            if (not layers or len(set(layers)) != len(layers)
                    or not (layers == ["all"] or set(layers) <= {"city", "openbuildings"})):
                raise ValueError(f"building_layers = {', '.join(layers)} unknown "
                                 "(use city and/or openbuildings, in order, or all)")
            if not 0 <= vals["cells_series"] <= 16:
                raise ValueError(f"cells_series = {vals['cells_series']} must be 0-16 (0 = guess)")
            if not 1 <= vals["cells_parallel"] <= 20:
                raise ValueError(f"cells_parallel = {vals['cells_parallel']} must be 1-20")
            if not 0 <= vals["cell_mohm"] <= 500:
                raise ValueError(f"cell_mohm = {vals['cell_mohm']:g} must be 0-500")
            for k in ("hud_max_rate", "waypoint_max_rate", "map_max_rate", "uav_icon_rate"):
                if not 1 <= vals[k] <= 60:
                    raise ValueError(f"{k} = {vals[k]:g} must be 1-60 times a second")
            if not 10 <= vals["marker_switch_after_m"] <= 5000:
                raise ValueError(f"marker_switch_after_m = {vals['marker_switch_after_m']:g} must be 10-5000 m")
            if not 0 <= vals["marker_gps_jitter_m"] <= 50:
                raise ValueError(f"marker_gps_jitter_m = {vals['marker_gps_jitter_m']:g} must be 0-50 m")
            if vals["marker_mode"] not in ("normal", "strg"):
                raise ValueError(f"marker_mode = {vals['marker_mode']} unknown (use normal or strg)")
            if vals["panel_style"] not in ("classic", "pfd"):
                raise ValueError(f"panel_style = {vals['panel_style']} unknown (use classic or pfd)")
            _config["values"] = vals
            feed.STREAM_MAX_HZ = vals["hud_max_rate"]
            if vals["altitude_mode"] not in ALTITUDE_MODES:
                bad = vals["altitude_mode"]
                vals["altitude_mode"] = "asl"
                _config["mtime"] = mtime
                _config["error"] = f"config.ini: altitude_mode = {bad} unknown (use asl, relative or keep); using asl"
                print(_config["error"])
                return dict(_config["values"])
            first = _config["mtime"] is None
            _config["mtime"], _config["error"] = mtime, None
            if (not first and port is not None and port != _config.get("port_applied")
                    and port != settings["udp_port"]):
                threading.Thread(target=_apply_config_port, args=(port,), daemon=True).start()
            _config["port_applied"] = port
    except (OSError, ValueError, configparser.Error) as e:
        _config["error"] = f"config.ini: {e}"   # keep the last good values
    return dict(_config["values"])


def _apply_config_port(port):
    """config.ini udp_port changed while running: switch the reader to it."""
    try:
        apply({"udp_port": port})
        print(f"config.ini: listening on UDP port {port}")
    except ValueError as e:
        _config["error"] = f"config.ini: udp_port {port}: {e}"


def info():
    r = {k: replay[k] for k in ("file", "dur", "pos", "playing", "speed", "marks", "mission", "skipped", "error")}
    return {"settings": settings, "status": dict(status), "config": config(),
            "config_error": _config["error"], "replay": r, "recording": recording_now["name"]}


def start(source=None, demo=False):
    """Load saved settings and start the reader thread."""
    global settings
    try:
        settings = clean(json.loads(SETTINGS_FILE.read_text()))
    except (OSError, ValueError):
        pass
    if settings["source"] == "replay" and settings["replay_file"] == DEMO_NAME:
        # 0.51-0.523 saved the demo as the telemetry source: never start on it
        settings = clean({"source": DEFAULTS["source"], "replay_file": ""})
        try:
            SETTINGS_FILE.write_text(json.dumps(settings, indent=1))
        except OSError:
            pass
    if source:
        settings = clean({"source": source})
    port = config().get("udp_port")   # also creates config.ini on the first start
    if port is not None:
        try:
            settings = clean({"udp_port": port})
        except ValueError as e:
            _config["error"] = f"config.ini: udp_port {port}: {e}"
    if demo:
        feed.state["source"] = "demo"
        return
    feed.state["source"] = settings["source"]
    threading.Thread(target=worker, daemon=True).start()
