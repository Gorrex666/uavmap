#!/usr/bin/env python3
"""Live UAV state shared by the radio reader and the web page (local HTTP).

  python3 feed.py --demo    # fake circling aircraft, to try the page

  http://127.0.0.1:8766/latest  newest sample as JSON
  http://127.0.0.1:8766/stream  Server-Sent Events, one JSON sample per message
"""
import argparse
import json
import math
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

lock = threading.Condition()
state = {"seq": 0, "time": None, "connected": False, "lat": None, "lon": None,
         "alt_asl_m": None, "speed_ms": None, "course_deg": None,
         "sats": None, "fix": None, "demo": False, "pos_time": None,
         "home_lat": None, "home_lon": None,   # home = arm point (taken when the UAV arms)
         # where the data comes from: "usb" or "udp" (radio), "demo"
         "source": "usb",
         "armed": None, "flight_mode": None, "home_note": None,
         "pitch_deg": None, "roll_deg": None, "heading_deg": None, "vario_ms": None,
         "volt_v": None, "amp_a": None, "mah": None, "batt_pct": None,
         "lq_up": None, "lq_down": None, "rssi_up_dbm": None, "snr_up": None,
         "rssi_down_dbm": None, "snr_down": None, "tx_mw": None, "rf_mode": None, "link_time": None}
DATA = [k for k in state if k not in ("seq", "time", "demo", "source")]


def reset(source):
    """Switch source: forget everything the old source reported."""
    with lock:
        for k in DATA:
            state[k] = None
        state["connected"] = False
        state["source"] = source
    publish()


# The page is updated as fast as flight data arrives (attitude and heading, GPS position,
# altitude, speed, vario: all the same priority), between STREAM_MIN_HZ and STREAM_MAX_HZ
# updates a second. Battery, link and mode messages do not count. Each update carries
# everything that arrived meanwhile (the radio sends one message at a time, up to ~50 a second).
STREAM_MIN_HZ, STREAM_MAX_HZ = 10, 30
FLIGHT_KEYS = {"pitch_deg", "roll_deg", "heading_deg", "lat", "lon", "alt_asl_m",
               "speed_ms", "course_deg", "vario_ms"}
flight = {"last": None, "gap": None}   # when flight data last came, average time between messages


def publish(**values):
    with lock:
        now = time.time()
        if FLIGHT_KEYS & values.keys():
            last = flight["last"]
            if last is None or now - last >= 0.005:   # closer: the same radio message (GPS = 2-3 calls)
                if last is not None and now - last < 2:
                    g = flight["gap"]
                    flight["gap"] = now - last if g is None else g + 0.2 * (now - last - g)
                flight["last"] = now
        state.update(values)
        state["seq"] += 1
        state["time"] = now  # when the feed last got an update
        lock.notify_all()


def stream_gap():
    """Seconds between page updates: the flight data rate, kept within STREAM_MIN/MAX_HZ."""
    last, g = flight["last"], flight["gap"]
    if last is None or g is None or time.time() - last > 1:
        return 1 / STREAM_MIN_HZ   # no flight data lately: 10 a second
    return min(1 / STREAM_MIN_HZ, max(1 / STREAM_MAX_HZ, g * 0.9))   # a little early: no message missed


def stream_hz():
    return round(1 / stream_gap())


def position(lat, lon, alt):
    # Without a GPS fix the position is 0,0: do not plot that.
    if lat == 0 and lon == 0:
        lat = lon = alt = None
    publish(lat=lat, lon=lon, alt_asl_m=alt, connected=True,
            pos_time=time.time())


def home(lat, lon):
    if lat == 0 and lon == 0:
        lat = lon = None
    publish(home_lat=lat, home_lon=lon)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def start(self, content_type):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        # Lets a browser app on another local port (or file://) read the feed.
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

    def do_GET(self):
        if self.path == "/latest":
            with lock:
                body = json.dumps(state)
            self.start("application/json")
            self.wfile.write(body.encode())
        elif self.path == "/stream":
            self.start("text/event-stream")
            seen = -1
            try:
                while True:
                    with lock:
                        lock.wait_for(lambda: state["seq"] != seen, timeout=5)
                        changed = state["seq"] != seen
                        seen = state["seq"]
                        body = json.dumps({**state, "stream_hz": stream_hz()})
                    msg = f"data: {body}\n\n" if changed else ": keepalive\n\n"
                    self.wfile.write(msg.encode())
                    self.wfile.flush()
                    time.sleep(stream_gap())   # follows the flight data rate, see STREAM_MIN_HZ
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            self.send_error(404)


def demo():
    t = 0.0
    while True:
        a = t / 10
        position(-34.6000 + 0.002 * math.cos(a),
                 -58.4000 + 0.0024 * math.sin(a),
                 round(60 + 15 * math.sin(t / 7)))
        publish(speed_ms=22, course_deg=int(math.degrees(a) + 90) % 360,
                sats=14, fix=3)
        time.sleep(0.2)
        t += 0.2


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--demo", action="store_true", help="fake data")
    p.add_argument("--port", type=int, default=8766)
    args = p.parse_args()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"feed on http://127.0.0.1:{args.port}/stream")
    state["demo"] = args.demo
    try:
        demo() if args.demo else threading.Event().wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
