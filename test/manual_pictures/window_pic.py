#!/usr/bin/env python3
"""The manual's picture of the standalone version: manuals/img/window.png. How (folder names are examples):
  1. the made-up city and mission: see make_city.py (city.geojson imported into the data folder /tmp/pics/data)
  2. cd /tmp/pics && ~/uavmap/.venv/bin/python ~/uavmap/test/manual_pictures/window_pic.py
It starts uavmap (radio over WiFi, no Earth Engine), test/fake_flight.py and the window's program, without a screen."""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib"))
import window_app  # noqa: E402

DATA, PORT, UDP = Path(os.environ.get("UAVMAP_DATA", "data")).resolve(), 8773, 14561
MISSION, OUT = Path("example.mission").resolve(), REPO / "manuals" / "img" / "window.png"
SIZE = (1440, 880)
BADGES = {1: (81, 30), 2: (178, 30), 3: (263, 30), 4: (392, 30), 5: (874, 34), 6: (263, 148), 7: (1060, 66), 8: (118, 812), 9: (1403, 34)}


def post(path, body):
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=30).read()


def main():
    os.environ["UAVMAP_DATA"] = str(DATA)
    config = DATA / "config.ini"
    old = config.read_text(encoding="utf-8") if config.exists() else None
    config.write_text(f"[telemetry]\nudp_port = {UDP}\n[adsb]\nenabled = no\n", encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        app = subprocess.Popen([sys.executable, REPO / "app.py", "--fake-obstacles", "--source", "udp", "--port", str(PORT)], stdout=subprocess.DEVNULL)
        try:
            while not window_app.running(PORT):
                time.sleep(0.3)
            post("/api/view", {"mission": {"mission": MISSION.read_text(encoding="utf-8"), "name": MISSION.name, "preset": "AUTO", "mission_no": 1}, "margin": 10})
            fly = subprocess.Popen([sys.executable, REPO / "test/fake_flight.py", "--mission", MISSION, "--port", str(UDP), "--arm-away", "0",
                                    "--fast", "4", "--ground", "20", "--cruise", "60", "--max", "60"], stdout=subprocess.DEVNULL)
            steps = Path(tmp) / "steps.txt"
            steps.write_text(f"size {SIZE[0]} {SIZE[1]}\nwait 45\nshot {tmp}/w.bmp\nquit\n")
            subprocess.run([window_app.program(), "--port", str(PORT), "--steps", steps], env={**os.environ, "SDL_VIDEODRIVER": "dummy"}, check=True)
            fly.kill()
            picture = Image.open(f"{tmp}/w.bmp").convert("RGB")
        finally:
            app.terminate()
            app.wait()
            config.unlink() if old is None else config.write_text(old, encoding="utf-8")
    font = ImageFont.truetype(str(REPO / "native/window/fonts/DejaVuSans-Bold.ttf"), 14)
    d = ImageDraw.Draw(picture)
    for n, (x, y) in BADGES.items():
        d.ellipse((x - 13, y - 13, x + 13, y + 13), fill="#ffeb3b", outline="black", width=2)
        d.text((x, y), str(n), font=font, fill="black", anchor="mm")
    picture.save(OUT, optimize=True)
    print(OUT)


if __name__ == "__main__":
    main()
