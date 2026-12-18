"""Line-of-sight settings from config.ini, read again whenever the file changes:
[earthengine] inside_city, [performance] and [custom_preset]; also [video] (video_feed.py).

A wrong value never stops a check: numbers outside their range are brought into it and text
that is not a number uses the default, each with a warning (shown in the terminal and the page).
The defaults and notes are in config_layout.py.
"""
import configparser
import threading

import config_layout
import config_file
from paths import DATA

CONFIG_FILE = DATA / "config.ini"
_lock = threading.Lock()
_cache = {"mtime": None, "values": None, "warnings": []}

# key: (kind, low, high); kinds: num, yesno, choice:<a|b|...>, text
RANGES = {
    ("earthengine", "inside_city"): ("choice:local|earthengine", None, None),
    ("performance", "line_of_sight"): ("yesno", None, None),
    ("performance", "ray_device"): ("choice:auto|gpu|cpu|shapely", None, None),
    ("performance", "gpu_name"): ("text", None, None),
    ("performance", "gpu_precision"): ("choice:double|single", None, None),
    ("performance", "threads"): ("num", 0, 32),
    ("performance", "ee_parallel"): ("num", 1, 10),
    ("performance", "adaptive_rays"): ("yesno", None, None),
    ("performance", "adaptive_vertical_m"): ("num", 0.5, 5),
    ("performance", "adaptive_max_gap_m"): ("num", 10, 500),
    ("performance", "adaptive_alt_margin_m"): ("num", 0, 200),
    ("custom_preset", "full_km"): ("num", 1, 100),
    ("custom_preset", "ray_step_m"): ("num", 1, 100),
    ("custom_preset", "bin_m"): ("num", 1, 100),
    ("custom_preset", "route_step_m"): ("num", 1, 100),
    ("custom_preset", "half_width_m"): ("num", 1, 50),
    ("custom_preset", "ee_pixel_m"): ("num", 1, 30),
    ("custom_preset", "adaptive_rays"): ("yesno", None, None),
    ("custom_preset", "adaptive_vertical_m"): ("num", 0.5, 5),
    ("custom_preset", "adaptive_max_gap_m"): ("num", 10, 500),
    ("custom_preset", "adaptive_alt_margin_m"): ("num", 0, 200),
    # FPV video in the telemetry panel (video_feed.py)
    ("video", "enabled"): ("choice:auto|yes|no", None, None),
    ("video", "kepyur_folder"): ("text", None, None),
    ("video", "program"): ("text", None, None),
    ("video", "channel_mhz"): ("num", 4900, 6100),
    ("video", "kind"): ("text", None, None),
    ("video", "picture_size"): ("text", None, None),
    ("video", "quality"): ("choice:max|full|low|lowest", None, None),
    ("video", "colour"): ("yesno", None, None),
    ("video", "comb_filter"): ("yesno", None, None),
    ("video", "light_decoder"): ("yesno", None, None),
    ("video", "dc_repair"): ("yesno", None, None),
    ("video", "antennas"): ("num", 1, 2),
    ("video", "picture_every"): ("num", 1, 10),
    ("video", "max_fps"): ("num", 1, 60),
    ("video", "page_size"): ("choice:half|full", None, None),
    ("video", "extra_options"): ("text", None, None),
    ("video", "switch_usb3"): ("yesno", None, None),
    ("video", "raw_io"): ("yesno", None, None),
}
YES = {"yes": True, "on": True, "true": True, "1": True, "no": False, "off": False, "false": False, "0": False}


def parse(text):
    """{(section, key): value} and a list of warnings, from config.ini text."""
    defaults = config_layout.defaults()
    cp = configparser.ConfigParser(interpolation=None)
    warnings = []
    try:
        cp.read_string(text or "")
    except configparser.Error as e:
        warnings.append(f"config.ini could not be read ({str(e).splitlines()[0][:120]}): defaults used")
        cp = configparser.ConfigParser(interpolation=None)
    out = {}
    for (sec, key), (kind, lo, hi) in RANGES.items():
        default = defaults[sec][key]
        raw = cp.get(sec, key, fallback=default).split("#")[0].strip()
        if kind == "text":
            out[sec, key] = raw
        elif kind == "yesno":
            v = YES.get(raw.lower())
            if v is None:
                warnings.append(f"[{sec}] {key} = {raw}: use yes or no; using {default}")
                v = YES[default]
            out[sec, key] = v
        elif kind.startswith("choice:"):
            options = kind[7:].split("|")
            v = raw.lower()
            if v not in options:
                warnings.append(f"[{sec}] {key} = {raw}: use {' or '.join(options)}; using {default}")
                v = default
            out[sec, key] = v
        else:
            try:
                v = float(raw)
                if v != v:
                    raise ValueError
            except ValueError:
                warnings.append(f"[{sec}] {key} = {raw}: not a number; using {default}")
                v = float(default)
            if v < lo or v > hi:
                c = min(max(v, lo), hi)
                warnings.append(f"[{sec}] {key} = {v:g} is outside {lo:g}-{hi:g}; using {c:g}")
                v = c
            out[sec, key] = v
    return out, warnings


def get():
    """(values, warnings), from config.ini as it is now (defaults if it does not exist)."""
    with _lock:
        try:
            mtime = config_file.cache_stamp(CONFIG_FILE)
        except OSError:
            mtime = -1
        if mtime != _cache["mtime"]:
            text = ""
            if mtime != -1:
                try:
                    text = CONFIG_FILE.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass
            values, warnings = parse(text)
            for w in warnings:
                if w not in _cache["warnings"]:
                    print("config.ini:", w)
            _cache.update(mtime=mtime, values=values, warnings=warnings)
        return dict(_cache["values"]), list(_cache["warnings"])


def value(section, key):
    return get()[0][section, key]


@config_file.synchronized
def set_option(section, key, val):
    """Write one setting into config.ini, in its section (other lines stay as they are)."""
    import re
    with _lock:
        text = CONFIG_FILE.read_text(encoding="utf-8", errors="surrogateescape") if CONFIG_FILE.exists() \
            else config_layout.render()
        lines = text.splitlines()
        sec, start, end = None, None, len(lines)
        for i, line in enumerate(lines):
            m = re.match(r"\s*\[([^\]]+)\]\s*$", line)
            if m:
                if sec == section:
                    end = i
                    break
                sec = m.group(1).strip().lower()
                if sec == section:
                    start = i
        new = f"{key} = {val}"
        if start is None:
            lines += ["", f"[{section}]", new]
        else:
            for i in range(start + 1, end):
                if re.match(rf"\s*{re.escape(key)}\s*=", lines[i]):
                    lines[i] = new
                    break
            else:
                lines.insert(start + 1, new)
        tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8", errors="surrogateescape")
        tmp.replace(CONFIG_FILE)
        _cache["mtime"] = None
