"""Patch analysis (in memory only) to the planned 0.5 presets: fixed bins, 5 m rays and
samples, caps from the full-detail length. Then run the same pipeline timing."""
import sys as _sys, pathlib as _pl
HERE = _pl.Path(__file__).resolve().parent
ROOT = HERE.parents[2]   # the uavmap folder
_sys.path[:0] = [str(ROOT), str(HERE)]
import inspect, sys
import analysis, math
import numpy as np

FULL = {"LOW": 5, "MID": 10, "HIGH": 15, "EXTREME": 25}
for name, km in FULL.items():
    analysis.PRESETS[name] = dict(step_m=5, max_pts=km * 200, scale=2, los_step_m=5, los_max_rays=km * 200,
                                  los_half_w=15, los_scale=2, los_bin_grow=1.025, bin_m=5)


def bin_of(d, total):
    return math.floor(max(d, 0) / analysis.P["bin_m"])


def bins_of(ds, total):
    d = np.asarray(ds, dtype=float)
    return np.floor(np.maximum(d, 0) / analysis.P["bin_m"]).astype(int).tolist() if len(d) else []


def bin_ends(b, total):
    m = analysis.P["bin_m"]
    return b * m, min((b + 1) * m, total)


analysis.bin_of, analysis.bins_of, analysis.bin_ends = bin_of, bins_of, bin_ends
src = inspect.getsource(analysis.build_profiles)
old = src[src.index("    gr = P[\"los_bin_grow\"]"):src.index("    # city data coverage")]
new = ("    lo = bins * P['bin_m'] * 1.0\n"
       "    hi = np.minimum(lo + P['bin_m'], total)\n")
assert old in src
exec(src.replace(old, new), analysis.__dict__)
