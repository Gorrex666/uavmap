#!/usr/bin/env python3
"""A made-up analog FPV transmitter (PAL, FM) as the RTL8812BU streams it, for trying kp_live's decoder without a card.
Not a test: a hand-run tool. Needs numpy and scipy. Kepyur's kp_replay (built in ~/kepyur) decodes what it writes:

  python3 test/fake_vtx.py /tmp/vtx --depth 1.6 --off 0.3 --secs 1
  ~/kepyur/build/desktop/kp_replay /tmp/vtx/n5.cs16 --offset 0.3e6      (lines locked: 97 % is all of them)

--sound 6.5 (or 6.0 6.5): the transmitter's sound too, on carriers so many MHz above the picture: tones of 1 kHz (the first
one) and 1.6 kHz; --level: how far a sound carrier swings the picture's, MHz; --swing: how far the tone swings the
sound's, kHz. kp_replay --sound FILE writes what is heard (s16, 50 kS/s). Made for sound.h of Dec 2026.
--colour: the bars and the ramp in colour (PAL: burst, U and V on 4.43 MHz), for the colour decoding.
--depth: the sync depth in MHz (transmitters have 1.3 to 2.0), --off: the carrier's distance from the card's centre
in MHz (what kp_live calls "beside it"), --cnr: carrier to noise in dB in 18 MHz. Files (.cs16 + .json), one per model
of the card: r20 = 20 MS/s (BW20 filter, every 2nd sample), n10 = 10 MS/s (the 10 MHz channel), n5 = 5 MS/s (the
5 MHz channel: flat to --cut5 MHz, --floor dB outside, measured 17 to 20; --taps: fewer = softer slopes), w5 = 5 MS/s
of the 20 MHz channel (folded), raw40 = 40 MS/s with no filter (for kp_sim: KP_SIM_FILE, KP_SIM_CENTRE=5865e6),
box5 = 5 MS/s as kp_sim makes it (every 8 samples averaged). Made for the 5 MS/s work of Dec 2026 (kepyur-windows.patch,
native/dsp/unwrap.h): there 135 of 140 cases (5 filters, depths 1.3 to 2.3, carriers 1.5 under to 3.5 over) locked.
"""
import argparse, json, os
import numpy as np
from scipy import signal

ap = argparse.ArgumentParser()
ap.add_argument("out"); ap.add_argument("--depth", type=float, default=1.6)
ap.add_argument("--secs", type=float, default=2.0); ap.add_argument("--cnr", type=float, default=30)
ap.add_argument("--off", type=float, default=0.3); ap.add_argument("--peak", type=float, default=0)
ap.add_argument("--seed", type=int, default=1); ap.add_argument("--models", default="r20,n10,n5,w5")
ap.add_argument("--floor", type=float, default=-18); ap.add_argument("--taps", type=int, default=255)
ap.add_argument("--cut5", type=float, default=2.5)
ap.add_argument("--sound", type=float, nargs="*", default=[]); ap.add_argument("--level", type=float, default=1.0)
ap.add_argument("--swing", type=float, default=25); ap.add_argument("--colour", action="store_true")
a = ap.parse_args()
FS = 40e6
us = FS * 1e-6
L = 64.0 * us                        # PAL line, samples (2560)
N = int(a.secs * FS)
rng = np.random.default_rng(a.seed)

# ---- the picture: 576 lines of 52 us, values 0 (black) .. 1 (white)
W = int(52 * us)
pic = np.zeros((625, W))
x = np.linspace(0, 1, W)
for y in range(625):
    if y % 312 < 104: pic[y] = x                                        # ramp
    elif y % 312 < 208: pic[y] = 1 - np.floor(x * 8) / 7                 # bars white .. black
    else:
        row = np.full(W, 0.15)                                           # dark, with OSD-like white text
        if (y // 6) % 3 != 2:
            for c0 in range(200, W - 400, 160):
                for k in range(0, 120, 30):
                    row[c0 + k:c0 + k + 12] = 1.0                         # 12 samples = 0.3 us strokes
        pic[y] = row
# ---- its colour: U and V, 0.7 of the full colours; the ramp blue to yellow, then white, yellow, cyan .. black
uv = np.zeros((2, 625, W))
if a.colour:
    k8 = np.minimum((x * 8).astype(int), 7)
    r, g, b = [0.15 + 0.7 * np.isin(k8, on) for on in ((0, 1, 4, 5), (0, 1, 2, 3), (0, 2, 4, 6))]
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    for y in range(625):
        if y % 312 < 104: uv[:, y] = 0.2 * (1 - 2 * x), 0.1 * (2 * x - 1)
        elif y % 312 < 208: pic[y] = lum; uv[:, y] = 0.492 * (b - lum), 0.877 * (r - lum)
# ---- composite in units of the sync depth: tip -1, blank 0, white 7/3
v = np.zeros(N + int(L))
half = L / 2
nh = int(N / half) + 2
for g in range(nh):
    t = int(round(g * half))
    hl = g % 625                    # half line in the field
    line = (g // 2) % 625
    vert = hl < 15
    if vert:
        if 5 <= hl < 10: v[t:t + int(half - 4.7 * us)] = -1             # broad
        else: v[t:t + int(2.35 * us)] = -1                                # equalising
    elif g % 2 == 0:
        v[t:t + int(4.7 * us)] = -1
        p0 = t + int(10.5 * us)
        if line % 312 > 22:
            seg = pic[line][: max(0, min(W, len(v) - p0))]
            v[p0:p0 + len(seg)] = seg * 7 / 3
        if a.colour:                                                      # V and the burst switch every second line
            sw = 1 if (g // 2) % 2 else -1
            wt = 2 * np.pi * (4433618.75 / FS * np.arange(t, t + int(L)) % 1)
            s, c = np.sin(wt), sw * np.cos(wt)
            b0, b1 = int(5.6 * us), int(7.85 * us)
            n = min(b1, len(v) - t) - b0
            if n > 0: v[t + b0:t + b0 + n] += 0.5 * np.sqrt(0.5) * (c - s)[b0:b0 + n]
            if line % 312 > 22:
                o = p0 - t
                v[p0:p0 + len(seg)] += (uv[0, line] * s[o:o + W] + uv[1, line] * c[o:o + W])[:len(seg)] * 7 / 3
v = v[:N]
v += rng.standard_normal(N) * 0.01
# video bandwidth 5 MHz (the camera / VTX), optional peaking (pre-emphasis-like, +peak dB at high frequencies)
h = signal.firwin(81, 5e6, fs=FS)
v = signal.lfilter(h, 1, v)
if a.peak:
    g = 10 ** (a.peak / 20) - 1
    hp = v - signal.lfilter(signal.firwin(81, 1e6, fs=FS), 1, v)
    v = v + g * hp
fdev = v * a.depth * 1e6
fdev -= fdev.mean()                 # the carrier sits at the mean (AC coupled)
print("swing: tip %.2f MHz, white %.2f MHz around the carrier" % ((-a.depth - (v * a.depth).mean()), (7 / 3 * a.depth - (v * a.depth).mean())))
t = np.arange(N) / FS
for mhz, tone in zip(a.sound, (1000, 1600)):   # the sound's own FM: its phase is the tone's integral
    fdev += a.level * 1e6 * np.cos(2 * np.pi * mhz * 1e6 * t - a.swing * 1e3 / tone * np.cos(2 * np.pi * tone * t))
f = fdev + a.off * 1e6              # the carrier off the chip's centre
ph = 2 * np.pi * np.cumsum(f) / FS
z = np.exp(1j * ph).astype(np.complex64)
del ph, f, fdev, v, t
n0 = 1.0 / (10 ** (a.cnr / 10) * 18e6)          # noise power per Hz (signal power 1)
z += ((rng.standard_normal(N) + 1j * rng.standard_normal(N)) * np.sqrt(n0 * FS / 2)).astype(np.complex64)

def leaky(cut, floor_db=-18, taps=255):
    hh = signal.firwin(taps, cut, fs=FS, window=("kaiser", 8))
    k = 10 ** (floor_db / 20)
    d = np.zeros(taps); d[taps // 2] = 1
    return (1 - k) * hh + k * d                  # flat to cut, floor_db outside (17-20 dB measured)

bw20 = signal.firwin(63, 9.2e6, fs=FS, window="blackman")
models = {"r20": (bw20, 2), "n10": (leaky(4.6e6), 4), "n5": (leaky(a.cut5 * 1e6, a.floor, a.taps), 8), "w5": (bw20, 8), "raw40": (np.array([1.0]), 1), "box5": (np.ones(8) / 8, 8)}
os.makedirs(a.out, exist_ok=True)
for name, (hh, dec) in [(k, models[k]) for k in a.models.split(",")]:
    y = signal.lfilter(hh, 1, z)[::dec]
    y *= 1500 / np.sqrt(np.mean(np.abs(y) ** 2))
    iq = np.empty(2 * len(y), np.int16)
    iq[0::2] = np.clip(np.round(y.real * 16), -32767, 32767)
    iq[1::2] = np.clip(np.round(y.imag * 16), -32767, 32767)
    iq.tofile(os.path.join(a.out, name + ".cs16"))
    json.dump({"sample_rate": FS / dec, "centre_hz": 5865e6}, open(os.path.join(a.out, name + ".json"), "w"))
print("written", a.out)
