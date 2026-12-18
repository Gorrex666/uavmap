#!/usr/bin/env python3
"""How often GPS positions arrive from the radio, in milliseconds. Listen-only:
never sends anything to the radio or the aircraft. Works offline.

Use it to compare ELRS telemetry ratios (1:2, 1:4 ... 1:128, set in the ELRS Lua script):
change the ratio, run the test, repeat. Each run adds one line to gps_rate_results.csv.

  python3 test/gps_rate_test.py --label 1:16                     radio over WiFi, UDP 14550
  python3 test/gps_rate_test.py --usb /dev/ttyACM0 --label 1:16  radio over USB
  options: --seconds 60 (how long), --port 14550

Close uavmap and mwp first: they would hold the port.
Measures:
  GPS frames  every CRSF GPS frame received (the flight controller may resend
              the same position)
  new coords  only frames whose latitude/longitude changed (what the map can show;
              keep the UAV moving or walk with it, standing still repeats coordinates)
  all frames  how many telemetry frames of each kind per second
"""
import libpath  # noqa: F401  (lib/ on the path)
import argparse
import collections
import csv
import os
import select
import socket
import statistics
import struct
import time
from pathlib import Path

SYNC = (0xC8, 0xEA, 0xEE, 0xEC)
NAMES = {0x02: "GPS", 0x07: "vario", 0x08: "battery", 0x14: "link", 0x1E: "attitude",
         0x21: "mode", 0x3A: "sync"}


def crc8(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0xD5) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def frames(buf):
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


def open_usb(path):
    import termios
    import tty
    fd = os.open(path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        tty.setraw(fd)
    except termios.error:
        pass
    return fd


def stats(gaps):
    """gaps in seconds -> dict in ms"""
    if not gaps:
        return None
    ms = sorted(g * 1000 for g in gaps)
    p95 = ms[min(len(ms) - 1, int(round(0.95 * (len(ms) - 1))))]
    mean = statistics.mean(ms)
    return {"n": len(ms), "mean": mean, "median": statistics.median(ms), "min": ms[0],
            "max": ms[-1], "p95": p95, "hz": 1000 / mean if mean else 0}


def line(name, s):
    if not s:
        return f"  {name:11s} not enough data"
    return (f"  {name:11s} every {s['mean']:6.0f} ms on average ({s['hz']:4.1f} per second) | "
            f"median {s['median']:5.0f} | fastest {s['min']:5.0f} | slowest {s['max']:6.0f} | "
            f"95% within {s['p95']:5.0f} ms")


def main():
    ap = argparse.ArgumentParser(description="GPS update interval test (listen-only)")
    ap.add_argument("--label", default="", help="what you are testing, e.g. the telemetry ratio 1:16")
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--port", type=int, default=14550, help="UDP port (WiFi)")
    ap.add_argument("--usb", metavar="DEVICE", help="read the radio's USB port instead, e.g. /dev/ttyACM0")
    args = ap.parse_args()

    fd = sock = None
    if args.usb:
        try:
            fd = open_usb(args.usb)
        except OSError as e:
            raise SystemExit(f"Cannot open {args.usb}: {e.strerror}")
        source = args.usb
    else:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(("0.0.0.0", args.port))
        except OSError as e:
            raise SystemExit(f"Cannot open UDP {args.port}: {e.strerror}. Close uavmap / mwp first.")
        source = f"UDP {args.port}"

    print(f"Listening on {source} for {args.seconds:.0f} s" + (f"  [{args.label}]" if args.label else "")
          + "  (Ctrl+C stops early)", flush=True)
    buf = bytearray()
    counts = collections.Counter()
    gps_t, new_t = [], []
    last_pos = None
    start = time.monotonic()
    next_print = start + 5
    try:
        while time.monotonic() - start < args.seconds:
            r, _, _ = select.select([fd if fd is not None else sock], [], [], 0.5)
            now = time.monotonic()
            if r:
                data = os.read(fd, 1024) if fd is not None else sock.recv(4096)
                buf.extend(data)
                for f in frames(buf):
                    counts[f[2]] += 1
                    if f[2] == 0x02 and len(f) >= 19:
                        lat, lon = struct.unpack(">ii", f[3:11])
                        gps_t.append(now)
                        if (lat, lon) != last_pos and (lat or lon):
                            new_t.append(now)
                            last_pos = (lat, lon)
            if now >= next_print:
                g = stats([b - a for a, b in zip(gps_t, gps_t[1:])])
                print(f"{now - start:5.0f} s  GPS frames {len(gps_t):5d}"
                      + (f"  every {g['mean']:.0f} ms (slowest {g['max']:.0f})" if g else "")
                      + f"  | new coords {len(new_t)}", flush=True)
                next_print += 5
    except KeyboardInterrupt:
        pass
    took = time.monotonic() - start

    g = stats([b - a for a, b in zip(gps_t, gps_t[1:])])
    n = stats([b - a for a, b in zip(new_t, new_t[1:])])
    out = ["", "===== GPS RATE REPORT =====",
           f"test: {args.label or '(no label)'}   source: {source}   listened {took:.0f} s",
           line("GPS frames", g), line("new coords", n),
           "  all frames  " + (", ".join(f"{NAMES.get(k, hex(k))} {v / took:.1f}/s" for k, v in sorted(counts.items()))
                                or "none")]
    if not gps_t:
        out.append("  No GPS frames: is telemetry on, the PC on the radio's WiFi (or the USB port set to "
                   "Telemetry Mirror), and nothing else using the port?")
    elif len(new_t) < 3:
        out.append("  Coordinates hardly changed: move the UAV (walk with it) to measure new coords.")
    print("\n".join(out))

    here = Path(__file__).resolve().parent
    csv_path = here / "gps_rate_results.csv"
    new_file = not csv_path.exists()
    with open(csv_path, "a", newline="") as fh:
        w = csv.writer(fh)
        if new_file:
            w.writerow(["date", "label", "source", "seconds", "gps_frames", "gps_mean_ms", "gps_median_ms",
                        "gps_max_ms", "gps_p95_ms", "new_coords", "new_mean_ms", "new_max_ms", "frames_per_s"])
        r = lambda s, k: f"{s[k]:.0f}" if s else ""
        w.writerow([time.strftime("%Y-%m-%d %H:%M"), args.label, source, f"{took:.0f}", len(gps_t),
                    r(g, "mean"), r(g, "median"), r(g, "max"), r(g, "p95"), len(new_t), r(n, "mean"), r(n, "max"),
                    f"{sum(counts.values()) / took:.1f}"])
    print(f"Added to {csv_path} (open it in a spreadsheet to compare runs).")


if __name__ == "__main__":
    main()
