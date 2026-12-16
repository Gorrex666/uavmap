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
came = {"pos": None, "link": None}   # time.monotonic() of the last position and link numbers


def reset(source):
    """Switch source: forget everything the old source reported."""
    with lock:
        for k in DATA:
            state[k] = None
        state["connected"] = False
        state["source"] = source
        came.update(pos=None, link=None)
    publish()


# The page gets an update the moment flight data arrives (attitude and heading, GPS
# position, altitude, speed: same priority), so the rate is the time between any two of
# them: GPS every 100 ms and attitude every 100 ms in between -> an update every 50 ms.
# At most STREAM_MAX_HZ a second (config.ini [telemetry] hud_max_rate). Anything else (battery, link, vario, mode) goes with the
# next update, or after at most 1 / STREAM_MIN_HZ s. Each update carries everything that
# arrived meanwhile.
STREAM_MIN_HZ, STREAM_MAX_HZ = 10, 30
FLIGHT_KEYS = {"pitch_deg", "roll_deg", "heading_deg", "lat", "lon", "alt_asl_m",
               "speed_ms", "course_deg"}
flight = {"seq": 0}   # counts flight data messages (one radio message = one publish)


def publish(**values):
    with lock:
        if FLIGHT_KEYS & values.keys():
            flight["seq"] += 1
        state.update(values)
        for k in came:
            if k + "_time" in values:
                came[k] = time.monotonic()
        state["seq"] += 1
        state["time"] = time.time()  # when the feed last got an update
        lock.notify_all()


def snapshot(**more):
    """Under the lock: the state for a page, with the age (s) of the position and the link numbers. The
    page must not work them out from pos_time: after the computer's clock was set back, an old position
    would not show as old (STALE) until the clock had caught up."""
    now = time.monotonic()
    ages = {k + "_age": None if t is None else round(now - t, 2) for k, t in came.items()}
    return json.dumps({**state, **ages, **more})


def stream_wait(seen, seen_flight, sent):
    """Under the lock: wait until the next page update is due (or 5 s for a keepalive).
    sent: time.monotonic() of the last one. Not time.time(): when the computer's clock was set back
    (it got internet, in flight too) the page got nothing until it had caught up.
    Returns (changed, seq, flight seq)."""
    give_up = time.monotonic() + 5
    while True:
        now = time.monotonic()
        fl, ch = flight["seq"] != seen_flight, state["seq"] != seen
        if (fl and now - sent >= 1 / STREAM_MAX_HZ) or (ch and now - sent >= 1 / STREAM_MIN_HZ):
            return True, state["seq"], flight["seq"]
        if now >= give_up:
            return False, seen, seen_flight
        due = sent + (1 / STREAM_MAX_HZ if fl else 1 / STREAM_MIN_HZ) if ch else give_up
        lock.wait(max(0.001, min(due, give_up) - now))


def position(lat, lon, alt, **more):
    # Without a GPS fix the position is 0,0: do not plot that.
    if lat == 0 and lon == 0:
        lat = lon = alt = None
    publish(lat=lat, lon=lon, alt_asl_m=alt, connected=True,
            pos_time=time.time(), **more)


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
                body = snapshot()
            self.start("application/json")
            self.wfile.write(body.encode())
        elif self.path == "/stream":
            self.start("text/event-stream")
            seen = seen_flight = -1
            sent = float("-inf")
            times = []   # when the last updates went out: the rate shown on the panel
            try:
                while True:
                    with lock:
                        changed, seen, seen_flight = stream_wait(seen, seen_flight, sent)
                        if changed:
                            sent = time.monotonic()
                            times = [t for t in times if sent - t < 2] + [sent]
                            hz = round((len(times) - 1) / (times[-1] - times[0])) if len(times) > 2 else None
                            body = snapshot(stream_hz=hz)
                    msg = f"data: {body}\n\n" if changed else ": keepalive\n\n"
                    self.wfile.write(msg.encode())
                    self.wfile.flush()
            except ConnectionError:   # page closed (Windows: ConnectionAbortedError)
                pass
        else:
            self.send_error(404)


def demo():
    t = 0.0
    while True:
        a = t / 10
        position(-34.6000 + 0.002 * math.cos(a),
                 -58.4000 + 0.0024 * math.sin(a),
                 round(60 + 15 * math.sin(t / 7)),
                 speed_ms=22, course_deg=int(math.degrees(a) + 90) % 360, sats=14, fix=3)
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
