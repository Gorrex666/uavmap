#!/usr/bin/env python3
"""Made-up FPV pictures in kp_live's --frames format (raw rgb0), to try the panel's video without a card.

config.ini [video]: program = /full/path/to/test/fake_video.py (and enabled = yes or auto). The app passes
the same options and KP_ settings as to kp_live; this uses KP_FRAME_W, KP_FRAME_H, KP_GREY, KP_SMALL, KP_BYTES,
KP_SOUND (only said in its status, nothing is played), KP_SOUND_ONLY (no pictures, as kp_live) and --antennas only.
Like kp_live it says its status on standard error once a second (a line of JSON). The signal goes round every
CYCLE_S seconds: strong, weaker, lost (no pictures, as kp_live without a lock), back.
Standalone: python3 test/fake_video.py | ffplay -f rawvideo -pixel_format rgb0 -video_size 720x576 -i -
"""
import libpath  # noqa: F401  (lib/ on the path)
import json
import os
import sys
import time

W = int(os.environ.get("KP_FRAME_W", 720))
H = int(os.environ.get("KP_FRAME_H", 576))
if os.environ.get("KP_SMALL"):   # every other dot of every other line
    W, H = (W + 1) // 2, (H + 1) // 2
BYTES = 1 if os.environ.get("KP_BYTES") else 4   # one byte a dot: black and white
FPS = 25
CYCLE_S = 40
TWO = "--antennas" in sys.argv and sys.argv[sys.argv.index("--antennas") + 1] in ("2", "best")
ONLY = bool(os.environ.get("KP_SOUND_ONLY"))
grey = bool(os.environ.get("KP_GREY"))
out = sys.stdout.buffer
print(f"fake_video: {W}x{H} at {FPS} a second, {'black and white' if grey else 'colour'}", file=sys.stderr)


def row(r, g, b):
    return bytes((r, g, b, 0)[:BYTES]) * W


sky = row(150, 170, 190) if not grey else row(170, 170, 170)
ground = row(90, 80, 60) if not grey else row(80, 80, 80)
bar = row(255, 255, 255)


def signal(t):
    """dB at t seconds: 20 s strong, falling for 10, 5 lost (None), coming back for 5."""
    t %= CYCLE_S
    return 34 if t < 20 else 34 - (t - 20) * 2.5 if t < 30 else None if t < 35 else 4 + (t - 35) * 6


def status(t, pictures):
    db = signal(t)
    st = {"open": True, "mode": "watch", "dsp_load": 0.46, "dropped": 0, "decode_dropped": int(t // 60),
          "gain_db": 12, "watch": {"mhz": 5800, "name": "F4", "locked": db is not None and not ONLY, "fps": pictures,
                                   "latency_ms": 38 if db is not None else 0, "picture": "poor" if db and db < 12 else "ok"}}
    if TWO:
        st["ant_snr_db"] = [db or 2, (db or 2) * 0.7]
        st["ant_active"] = 0
    else:
        st["snr_db"] = db or 2
    if os.environ.get("KP_SOUND"):
        st["sound"] = {"mhz": [6.5] if db and db > 8 else [], "db": [20] if db and db > 8 else []}
        st["speaker"], st["speaker_ms"] = "", 16 if ONLY else 95
    return json.dumps(st)


n = 0
start = t0 = time.monotonic()   # t0: when picture 0 would have come (moved on while there are none)
said, shown = t0, 0
try:
    while True:
        now = time.monotonic()
        if now - said >= 1:
            print(status(now - start, n - shown), file=sys.stderr, flush=True)
            said, shown = now, n
        if ONLY or signal(now - start) is None:   # no lock: no pictures
            time.sleep(1 / FPS)
            t0 += time.monotonic() - now
            continue
        horizon = H // 2 + int((n % 100 - 50) * H / 400)   # the horizon goes up and down
        mark = (n * 4) % (H - 2)                            # and a white line runs down the picture
        pic = bytearray(sky * horizon + ground * (H - horizon))
        pic[mark * W * BYTES:(mark + 2) * W * BYTES] = bar * 2
        out.write(pic)
        out.flush()
        n += 1
        time.sleep(max(0, t0 + n / FPS - time.monotonic()))
except (BrokenPipeError, KeyboardInterrupt):
    pass
