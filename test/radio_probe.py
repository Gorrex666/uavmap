#!/usr/bin/env python3
"""Listen-only probe for radio telemetry on UDP. Never sends anything.

Usage: python3 radio_probe.py [--port 14550] [--seconds 90]
Close mwp and uavmap first (they would hold the port). Ctrl+C stops early.
Writes two files here: radio_report_<time>.txt (the summary) and
radio_capture_<time>.jsonl (every packet, for checking later).
"""
import libpath  # noqa: F401  (lib/ on the path)
import argparse
import collections
import json
import math
import socket
import struct
import time

SYNC = (0xC8, 0xEA, 0xEE, 0xEC)
NAMES = {0x02: "GPS", 0x07: "vario", 0x08: "battery", 0x09: "baro alt",
         0x0A: "airspeed", 0x14: "link stats", 0x1E: "attitude",
         0x21: "flight mode", 0x3A: "radio sync"}
DISARMED = {"WAIT", "!ERR", "OK"}   # INAV telemetry/crsf.c
IP_PKTINFO = getattr(socket, "IP_PKTINFO", 8)   # 8 on Linux


def crc8(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0xD5) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def frames(buf):
    """Take complete CRSF frames out of buf (a bytearray), keep the rest."""
    i = 0
    while len(buf) - i >= 4:
        length = buf[i + 1]
        if buf[i] not in SYNC or not 2 <= length <= 62:
            i += 1
            continue
        end = i + 2 + length
        if end > len(buf):
            break
        if crc8(buf[i + 2:end - 1]) != buf[end - 1]:
            i += 1
            continue
        yield buf[i + 2], bytes(buf[i + 3:end - 1])
        i = end
    del buf[:i]


def decode_gps(p):
    lat, lon, spd, hdg, alt, sats = struct.unpack(">iiHHHB", p[:15])
    return {"lat": lat / 1e7, "lon": lon / 1e7, "speed_kmh": round(spd / 10, 1),
            "course_deg": hdg / 100, "alt_asl_m": alt - 1000, "sats": sats}


def dbm(b):
    return b - 256 if b > 127 else -b


def destination(ancdata):
    for level, kind, data in ancdata:
        if level == socket.IPPROTO_IP and kind == IP_PKTINFO:
            return socket.inet_ntoa(data[8:12])
    return "unknown"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=14550)
    ap.add_argument("--seconds", type=float, default=90)
    args = ap.parse_args()

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.IPPROTO_IP, IP_PKTINFO, 1)
    try:
        s.bind(("0.0.0.0", args.port))
    except OSError as e:
        raise SystemExit(f"Cannot open UDP {args.port}: {e}. Is mwp or uavmap still running?")
    s.settimeout(0.5)

    stamp = time.strftime("%Y%m%d_%H%M%S")
    cap_name, rep_name = f"radio_capture_{stamp}.jsonl", f"radio_report_{stamp}.txt"
    sources, dests = collections.Counter(), collections.Counter()
    types, heads = collections.Counter(), collections.Counter()
    bufs = collections.defaultdict(bytearray)
    packets, mode, gps, att, link = 0, None, None, None, None
    pitch_rng, roll_rng = [999, -999], [999, -999]
    modes = []
    start = time.time()
    print(f"Listening on UDP {args.port} for {args.seconds:.0f} s (Ctrl+C stops early) ...", flush=True)

    with open(cap_name, "w") as out:
        try:
            while time.time() - start < args.seconds:
                try:
                    data, anc, _, src = s.recvmsg(4096, socket.CMSG_SPACE(12))
                except socket.timeout:
                    continue
                t = time.time() - start
                dst = destination(anc)
                if packets == 0:
                    print(f"{t:6.1f} s  first packet from {src[0]} (sent to {dst})", flush=True)
                packets += 1
                sources[f"{src[0]}:{src[1]}"] += 1
                dests[dst] += 1
                heads[data[:2].hex()] += 1
                out.write(json.dumps({"t": round(t, 3), "src": src[0],
                                      "dst": dst, "hex": data.hex()}) + "\n")
                buf = bufs[src]
                buf.extend(data)
                for kind, payload in frames(buf):
                    types[kind] += 1
                    try:
                        if kind == 0x21:
                            text = payload.split(b"\0")[0].decode("ascii", "replace")
                            if text != mode:
                                mode = text
                                state = "disarmed" if text in DISARMED else "ARMED"
                                modes.append(f"{t:6.1f} s  '{text}' ({state})")
                                print(f"{t:6.1f} s  flight mode '{text}' -> {state}", flush=True)
                        elif kind == 0x02 and len(payload) >= 15:
                            gps = decode_gps(payload)
                        elif kind == 0x1E and len(payload) >= 6:
                            p, r, y = (math.degrees(v / 10000) for v in struct.unpack(">hhh", payload[:6]))
                            att = {"pitch": round(p, 1), "roll": round(r, 1), "yaw": round(y % 360, 1)}
                            pitch_rng = [min(pitch_rng[0], p), max(pitch_rng[1], p)]
                            roll_rng = [min(roll_rng[0], r), max(roll_rng[1], r)]
                        elif kind == 0x14 and len(payload) >= 10:
                            r1, r2, lq, snr, ant, _, _, dr, dlq, _ = struct.unpack(">BBBbBBBBBb", payload[:10])
                            link = {"uplink_lq": lq, "uplink_rssi_dbm": dbm(r2 if ant else r1),
                                    "downlink_lq": dlq, "downlink_rssi_dbm": dbm(dr)}
                    except struct.error:
                        pass
        except KeyboardInterrupt:
            pass

    lines = ["===== REPORT =====", f"listened {time.time() - start:.0f} s on UDP {args.port}",
             f"packets: {packets}"]
    if not packets:
        lines.append("Nothing arrived. Check: PC on the radio's WiFi, telemetry on, mwp closed, "
                     "firewall (sudo ufw status).")
    else:
        shared = [d for d in dests if d.endswith(".255")]
        multi = [d for d in dests if d.split(".")[0].isdigit() and 224 <= int(d.split(".")[0]) <= 239]
        lines += [f"from: {dict(sources)}", f"sent to: {dict(dests)}",
                  "delivery: " + ("BROADCAST (several programs can listen)" if shared else
                                  "MULTICAST (several programs can listen)" if multi else
                                  "UNICAST (only one program can receive it)"),
                  f"packets per second: {packets / max(1, time.time() - start):.1f}",
                  f"first bytes: {dict(heads.most_common(6))}"]
        if types:
            lines.append("CRSF frames: " + str({f"0x{k:02X} {NAMES.get(k, '?')}": n for k, n in sorted(types.items())}))
        else:
            first = list(heads)[0] if heads else ""
            hint = " (looks like MAVLink)" if first[:2] in ("fe", "fd") else ""
            lines.append("No valid CRSF frames: the format is something else" + hint + ". Bring me the capture file.")
        lines += ["flight mode changes:"] + (modes or ["  none"])
        lines += [f"last GPS: {gps}", f"last attitude (deg): {att}",
                  f"pitch range seen (deg): {[round(v, 1) for v in pitch_rng] if att else '-'}",
                  f"roll range seen (deg): {[round(v, 1) for v in roll_rng] if att else '-'}",
                  f"last link: {link}"]
    lines += [f"capture saved: {cap_name}", f"report saved: {rep_name}"]
    print("\n" + "\n".join(lines))
    with open(rep_name, "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
