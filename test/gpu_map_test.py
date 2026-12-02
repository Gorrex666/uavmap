#!/usr/bin/env python3
"""Compare the current map (Leaflet) with a GPU map (MapLibre GL) on this computer.

    python3 test/gpu_map_test.py

Then open the address it prints in your normal browser, maximize the window and wait
about 1.5 minutes without touching anything. The same city tiles and the same moving
aircraft are drawn by both maps, first with the map still, then with the map moving.
Measured: frames per second, slow frames, and the CPU use of the whole computer
(browser, its GPU process, everything), so close other programs first.

Uses the city map tiles uavmap has already drawn (city_tiles/), no internet, no app.
The result is shown on the page, printed here and saved in logs/gpu_map_test_<time>.json.
"""
import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from paths import APP, DATA  # noqa: E402

FILES = {
    "/": (HERE / "gpu_map" / "page.html", "text/html; charset=utf-8"),
    "/maplibre-gl.js": (HERE / "gpu_map" / "maplibre-gl.js", "text/javascript"),
    "/maplibre-gl.css": (HERE / "gpu_map" / "maplibre-gl.css", "text/css"),
    "/leaflet.js": (APP / "static" / "leaflet.js", "text/javascript"),
    "/leaflet.css": (APP / "static" / "leaflet.css", "text/css"),
}
ZOOM = 16   # the deepest zoom uavmap draws in advance: every tile is there


def tile_dir():
    """The city tile folder with the most zoom-16 tiles."""
    best, most = None, 0
    for d in (DATA / "city_tiles").glob("*"):
        n = sum(1 for _ in (d / str(ZOOM)).glob("*/*.png"))
        if n > most:
            best, most = d, n
    return best, most


def centre(d):
    """Middle of the drawn zoom-16 tiles (lat, lon)."""
    import math
    xs, ys = [], []
    for f in (d / str(ZOOM)).glob("*/*.png"):
        xs.append(int(f.parent.name)); ys.append(int(f.stem))
    xs.sort(); ys.sort()
    x, y = xs[len(xs) // 2] + 0.5, ys[len(ys) // 2] + 0.5
    n = 2 ** ZOOM
    lon = x / n * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lat, lon


def cpu_times():
    """(busy, total) jiffies of all cores together, from /proc/stat (Linux)."""
    try:
        v = [int(x) for x in Path("/proc/stat").read_text().split("\n")[0].split()[1:]]
    except (OSError, ValueError):
        return None
    idle = v[3] + (v[4] if len(v) > 4 else 0)   # idle + iowait
    return sum(v) - idle, sum(v)


marks = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in FILES:
            f, ctype = FILES[path]
            return self.send(f.read_bytes(), ctype)
        if path == "/info":
            d, n = tile_dir()
            info = {"tiles": n, "zoom": ZOOM, "cores": os.cpu_count()}
            if d:
                info["centre"] = centre(d)
            return self.send(json.dumps(info).encode(), "application/json")
        if path.startswith("/tiles/"):
            d, _ = tile_dir()
            parts = path.split("/")[2:]
            if d and len(parts) == 3 and all(p.replace(".png", "").isdigit() for p in parts):
                f = d / parts[0] / parts[1] / parts[2]
                if f.is_file():
                    return self.send(f.read_bytes(), "image/png")
            return self.send(b"no tile", "text/plain", 404)   # outside the drawn area: stays empty
        if path == "/mark":   # the page starts or ends a phase: note the CPU counters
            q = dict(p.split("=", 1) for p in self.path.split("?", 1)[1].split("&")) if "?" in self.path else {}
            marks[q.get("phase", "?") + "_" + q.get("at", "?")] = (cpu_times(), time.time())
            return self.send(b"ok", "text/plain")
        self.send(b"", "text/plain", 404)

    def do_POST(self):
        if self.path != "/result":
            return self.send(b"", "text/plain", 404)
        res = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        cores = os.cpu_count() or 1
        for row in res.get("rows", []):   # CPU of the whole computer during each phase
            a, b = marks.get(row["phase"] + "_start"), marks.get(row["phase"] + "_end")
            if a and b and a[0] and b[0]:
                busy, total = b[0][0] - a[0][0], b[0][1] - a[0][1]
                row["cpu_all_pct"] = round(100 * busy / total, 1) if total else None
                row["cpu_cores"] = round(cores * busy / total, 2) if total else None
        res["cores"] = cores
        out = DATA / "logs" / time.strftime("gpu_map_test_%Y-%m-%d_%H%M%S.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, indent=1))
        print("\nResult (CPU = whole computer, in cores busy; lower is better):")
        for row in res.get("rows", []):
            print(f"  {row['map']:9} {row['scenario']:16} {row.get('fps', 0):5.1f} fps  "
                  f"slow frames {row.get('slow_pct', 0):4.1f} %  CPU {row.get('cpu_cores')} cores  "
                  f"script {row.get('script_ms', 0):.2f} ms/update")
        if res.get("error"):
            print("  " + res["error"])
        print(f"Saved {out}")
        self.send(json.dumps(res).encode(), "application/json")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8770)
    args = ap.parse_args()
    d, n = tile_dir()
    if not n:
        raise SystemExit("No city map tiles yet: start uavmap once and let it draw them (City map tiles ready).")
    print(f"{n} zoom-{ZOOM} city tiles in {d}")
    print(f"Open http://127.0.0.1:{args.port} in your browser, maximize it, then wait ~1.5 min without touching.")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
