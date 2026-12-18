#!/usr/bin/env python3
"""Made-up FPV pictures in kp_live's --frames format (raw rgb0), to try the panel's video without a card.

config.ini [video]: program = /full/path/to/test/fake_video.py (and enabled = yes or auto). The app passes
the same options and KP_ settings as to kp_live; this uses KP_FRAME_W, KP_FRAME_H and KP_GREY only.
Standalone: python3 test/fake_video.py | ffplay -f rawvideo -pixel_format rgb0 -video_size 720x576 -i -
"""
import libpath  # noqa: F401  (lib/ on the path)
import os
import sys
import time

W = int(os.environ.get("KP_FRAME_W", 720))
H = int(os.environ.get("KP_FRAME_H", 576))
FPS = 25
grey = bool(os.environ.get("KP_GREY"))
out = sys.stdout.buffer
print(f"fake_video: {W}x{H} at {FPS} a second, {'black and white' if grey else 'colour'}", file=sys.stderr)


def row(r, g, b):
    return bytes((r, g, b, 0)) * W


sky = row(150, 170, 190) if not grey else row(170, 170, 170)
ground = row(90, 80, 60) if not grey else row(80, 80, 80)
bar = row(255, 255, 255)
n = 0
t0 = time.monotonic()
try:
    while True:
        horizon = H // 2 + int((n % 100 - 50) * H / 400)   # the horizon goes up and down
        mark = (n * 4) % (H - 2)                            # and a white line runs down the picture
        pic = bytearray(sky * horizon + ground * (H - horizon))
        pic[mark * W * 4:(mark + 2) * W * 4] = bar * 2
        out.write(pic)
        out.flush()
        n += 1
        time.sleep(max(0, t0 + n / FPS - time.monotonic()))
except (BrokenPipeError, KeyboardInterrupt):
    pass
