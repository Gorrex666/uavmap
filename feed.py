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


def publish(**values):
    with lock:
        state.update(values)
        state["seq"] += 1
        state["time"] = time.time()  # when the feed last got an update
        lock.notify_all()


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
                        body = json.dumps(state)
                    msg = f"data: {body}\n\n" if changed else ": keepalive\n\n"
                    self.wfile.write(msg.encode())
                    self.wfile.flush()
                    # at most 10 updates a second per window: the radio sends one message at a
                    # time (up to ~50/s); the next update carries everything that arrived meanwhile
                    time.sleep(0.1)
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
