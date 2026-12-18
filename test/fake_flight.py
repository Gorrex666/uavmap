#!/usr/bin/env python3
"""Fake radio for testing uavmap at the desk: flies a mission and sends
the telemetry the way the radio does over WiFi (CRSF frames over UDP).

  1. Start the app. In the left panel: Telemetry from the radio = Radio over WiFi (UDP),
     port 14550 (close mwp, or it holds that port).
  2. Load the same mission in the app (Choose File: it is analyzed by itself).
     Keep "Follow UAV home" ticked. The aircraft shows on the graph when it is within
     30 m of the route (not on the legs from and back to home).
  3. In a terminal:  python3 test/fake_flight.py

Missions: test/dummy_mission.mission (short, 1.5 km) or, with
  --mission test/dummy_mission_south.mission, a 14 km loop over the south of the city.
  test/close_waypoints.mission: 20 waypoints 100 m apart, a turn at each, 2 km loop
  back to home. Fly it slowly, slowing for every waypoint (approach scope, distance):
    python3 test/fake_flight.py --mission test/close_waypoints.mission \
        --cruise 30 --turn-speed 10 --slow-dist 20 --arm-away 0
  = 30 km/h, down to 10 km/h from 20 m before each waypoint, about 6 minutes.

What it does (--fast 4 makes it 4 times quicker):
  waits for GPS (WAIT), ready (OK), ARMS 40 m from the planned home (so the app moves
  home and re-analyzes), climbs straight up, flies the waypoints (WP), returns (RTH),
  lands, disarms.
It only sends to this PC (127.0.0.1). Nothing goes to a radio or aircraft.

Speed: cruises at 60 km/h; on legs of 2 km or more it speeds up to 120 km/h and slows
  again before the waypoint (speeds up and slows at 2.5 m/s per second). It brakes in
  time to be at --turn-speed (36 km/h) from --slow-dist (5 m) before each waypoint, and
  speeds up again after it.
Options: --port 14550  --cruise 60  --max 120 (km/h)  --sprint-leg 2000 (m)  --fast 1
         --turn-speed 36 (km/h)  --slow-dist 5 (m)
         --arm-away 40 (m, 0 = at planned home)
         --vario (also send a vario frame; your UAV does not, so off by default)
         --ground 25 (m ASL, ground height at the arm point)
"""
import libpath  # noqa: F401  (lib/ on the path)
import argparse
import math
import re
import socket
import struct
import sys
import time
from pathlib import Path

G = 9.81
GROUND_ASL = 25           # ground height around the home (metres above sea level)
CLIMB_MS, SINK_MS = 3.0, 2.0
HZ = 10
TURN_DEG_S = 45           # how fast it can turn (a small quad turns quickly)
ACCEL = 2.5               # m/s per second, speeding up and slowing down


def crc8(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0xD5) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def frame(kind, payload):
    body = bytes([kind]) + payload
    return bytes([0xC8, len(body) + 1]) + body + bytes([crc8(body)])


def gps(lat, lon, speed_ms, course, alt, sats):
    return frame(0x02, struct.pack(">iiHHHB", round(lat * 1e7), round(lon * 1e7),
                                   round(speed_ms * 36), round(course % 360 * 100) % 36000,
                                   max(0, round(alt + 1000)), sats))


def battery(volt, amp, mah, pct):
    return frame(0x08, struct.pack(">HH", round(volt * 10), round(amp * 10))
                 + int(mah).to_bytes(3, "big") + bytes([pct]))


def attitude(pitch, roll, yaw):
    # pitch: nose up positive here; INAV sends it with the opposite sign, so do the same
    pitch = -pitch
    r = lambda d: round(math.radians(d) * 10000)
    yaw = (yaw + 180) % 360 - 180
    return frame(0x1E, struct.pack(">hhh", r(pitch), r(roll), r(yaw)))


def link(dist_m):
    # rough: closer = stronger. ExpressLRS sends RSSI as a negative signed byte.
    up = max(-110, min(-20, -38 - 20 * math.log10(max(dist_m, 10) / 10)))
    down = up - 3
    lq = 100 if up > -95 else max(30, int(100 - (-95 - up) * 6))
    s = lambda v: int(v) & 0xFF
    return frame(0x14, struct.pack(">BBBbBBBBBb", s(up), s(up - 2), lq, 9, 0, 6, 3,
                                   s(down), max(0, lq - 2), 7))


def mode(text):
    return frame(0x21, text.encode() + b"\0")


def vario(ms):
    return frame(0x07, struct.pack(">h", round(ms * 100)))


# ---- flat-earth helpers (fine over a few km) ----
def to_xy(lat, lon, ref):
    k = 111320
    return (lon - ref[1]) * k * math.cos(math.radians(ref[0])), (lat - ref[0]) * k


def to_ll(x, y, ref):
    k = 111320
    return ref[0] + y / k, ref[1] + x / (k * math.cos(math.radians(ref[0])))


def read_mission(path):
    text = Path(path).read_text()
    wps = []
    for item in re.findall(r"<missionitem\b[^>]*>", text, re.I):
        a = {k.lower(): v for k, v in re.findall(r'(\w+)\s*=\s*"([^"]*)"', item)}
        if a.get("action", "").upper() not in ("WAYPOINT", "POSHOLD_TIME", "LAND"):
            continue
        wps.append((float(a["lat"]), float(a["lon"]), float(a["alt"]), int(float(a.get("parameter3", 0)))))
    m = re.search(r'home-x="([-\d.]+)"\s+home-y="([-\d.]+)"', text)
    home = (float(m.group(2)), float(m.group(1))) if m else wps[0][:2]
    return home, wps


class Sender:
    def __init__(self, host, port, fast, send_vario):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addr = (host, port)
        self.fast, self.send_vario = fast, send_vario
        self.t = 0.0            # simulated seconds
        self.mah = 0.0
        self.home = None

    def tick(self, s):
        """Send one moment of telemetry and wait 1/HZ (divided by --fast)."""
        dt = 1 / HZ
        self.mah += s["amp"] * dt * 1000 / 3600
        volt = 25.0 - self.mah / 1000 * 0.9 - s["amp"] * 0.02          # 6S pack sagging under load
        dist = math.hypot(*to_xy(s["lat"], s["lon"], self.home)) if self.home else 0
        data = (gps(s["lat"], s["lon"], s["speed"], s["course"], s["alt"], s["sats"])
                + attitude(s["pitch"], s["roll"], s["course"] + s.get("crab", 0))
                + battery(volt, s["amp"], self.mah, max(0, min(100, int(100 - self.mah / 30))))
                + link(dist) + mode(s["mode"]))
        if self.send_vario:
            data += vario(s["vs"])
        self.sock.sendto(data, self.addr)
        self.t += dt
        time.sleep(dt / self.fast)


def main():
    global GROUND_ASL
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mission", default=str(here / "dummy_mission.mission"))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=14550)
    ap.add_argument("--cruise", "--speed", type=float, default=60, help="cruise ground speed in km/h")
    ap.add_argument("--max", type=float, default=120, help="top speed in km/h, used on long legs")
    ap.add_argument("--sprint-leg", type=float, default=2000, help="legs at least this long (m) are flown at --max")
    ap.add_argument("--turn-speed", type=float, default=36, help="speed at the waypoints, km/h")
    ap.add_argument("--slow-dist", type=float, default=5,
                    help="be at --turn-speed from this many metres before each waypoint")
    ap.add_argument("--fast", type=float, default=1, help="run this many times quicker than real time")
    ap.add_argument("--arm-away", type=float, default=40,
                    help="arm this many metres east of the planned home (0 = at it)")
    ap.add_argument("--vario", action="store_true", help="also send vario frames")
    ap.add_argument("--ground", type=float, default=GROUND_ASL,
                    help="ground height at the arm point, m above sea level")
    args = ap.parse_args()
    GROUND_ASL = args.ground
    if args.host not in ("127.0.0.1", "localhost"):
        sys.exit("This test only sends to this PC (127.0.0.1).")

    planned, wps = read_mission(args.mission)
    print(f"Mission: {Path(args.mission).name} - load this same file in the app.")
    ref = planned
    tx = Sender(args.host, args.port, args.fast, args.vario)
    cruise, top = args.cruise / 3.6, max(args.cruise, args.max) / 3.6
    turn_v = min(args.turn_speed, args.cruise) / 3.6
    ax, ay = args.arm_away, 0.0                       # arm point, metres from the planned home
    x, y, alt = ax, ay, GROUND_ASL
    course = 0.0
    state = dict(sats=5, speed=0, course=0, pitch=0, roll=0, vs=0, amp=1.2, mode="WAIT")

    def send(**kw):
        state.update(kw)
        la, lo = to_ll(x, y, ref)
        state.update(lat=la, lon=lo, alt=alt)
        tx.tick(state)

    print(f"Sending to UDP {args.host}:{args.port}, cruise {args.cruise:.0f} km/h, top {args.max:.0f} km/h, "
          f"{turn_v * 3.6:.0f} km/h from {args.slow_dist:.0f} m before each waypoint  (Ctrl+C to stop)")
    print("Waiting for GPS (WAIT)...")
    for i in range(HZ * 6):
        send(sats=5 + i // (HZ // 2) if i < HZ * 5 else 14, mode="WAIT")
    print("Ready (OK), disarmed")
    for _ in range(HZ * 4):
        send(sats=15, mode="OK")
    print(f"ARMED {args.arm_away:.0f} m from the planned home: the app should set home here")
    tx.home = to_ll(x, y, ref)
    for _ in range(HZ * 3):
        send(mode="ANGL", amp=6)

    # route: each waypoint at its altitude (ASL if parameter3 bit 0, else above the arm point)
    targets = []
    for lat, lon, a, p3 in wps:
        tx_, ty_ = to_xy(lat, lon, ref)
        targets.append((tx_, ty_, a if p3 & 1 else GROUND_ASL + a, None))
    targets.append((ax, ay, max(t[2] for t in targets), "RTH"))   # back over the arm point

    first_alt = targets[0][2]
    print(f"Taking off: climbing to {first_alt:.0f} m ASL over the arm point (ANGL)")
    while alt < first_alt - 0.5:
        vs = min(CLIMB_MS, max(0.5, (first_alt - alt) * 0.5))
        alt += vs / HZ
        send(mode="ANGL", speed=0, roll=0, pitch=2, vs=vs, amp=22)

    last_course = None
    v = 0.0
    for n, (tx_, ty_, talt, name) in enumerate(targets, 1):
        label = name or f"WP{n}"
        leg = math.hypot(tx_ - x, ty_ - y)
        want_v = top if leg >= args.sprint_leg else cruise
        print(f"Flying to {label} at {talt:.0f} m ASL, {leg / 1000:.2f} km at {want_v * 3.6:.0f} km/h")
        while True:
            dx, dy = tx_ - x, ty_ - y
            d = math.hypot(dx, dy)
            # target speed, braking in time to be at the turn speed --slow-dist before the waypoint
            limit = math.sqrt(turn_v ** 2 + 2 * ACCEL * max(0, d - args.slow_dist))
            goal = min(want_v, limit)
            v += max(-ACCEL / HZ, min(ACCEL / HZ, goal - v))
            v = max(min(3, turn_v), v)
            if d < max(3, v * 0.5):           # waypoint reached (INAV also switches a little early)
                break
            want = math.degrees(math.atan2(dx, dy)) % 360
            # turn at up to TURN_DEG_S, bank from the turn rate
            diff = (want - course + 540) % 360 - 180
            turn = max(-TURN_DEG_S / HZ, min(TURN_DEG_S / HZ, diff))
            course = (course + turn) % 360
            omega = math.radians(turn * HZ)
            roll = math.degrees(math.atan(v * omega / G))
            step = v / HZ
            x += step * math.sin(math.radians(course))
            y += step * math.cos(math.radians(course))
            vs = max(-SINK_MS, min(CLIMB_MS, (talt - alt) * 0.5))
            alt += vs / HZ
            send(mode="RTH" if name else "WP", speed=v, course=course, roll=roll,
                 pitch=3 + vs * 2, vs=vs, amp=18 + vs * 4)
            last_course = course

    print("Landing")
    while alt > GROUND_ASL + 0.3:
        vs = -min(SINK_MS, max(0.5, (alt - GROUND_ASL) * 0.3))
        alt += vs / HZ
        send(mode="RTH", speed=0, course=last_course or 0, roll=0, pitch=0, vs=vs, amp=10)
    alt = GROUND_ASL
    print("Disarmed (OK)")
    for _ in range(HZ * 5):
        send(mode="OK", speed=0, roll=0, pitch=0, vs=0, amp=1.2)
    print(f"Done. Simulated flight {tx.t / 60:.1f} min, {tx.mah:.0f} mAh used.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
