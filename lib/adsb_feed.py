from aircraft_database import CATEGORY_ICONS, SPECIAL, classify_icao

import configparser
import csv
import functools
import math
import re
import threading
import time

from adsb_diagnostics import DEFAULTS as DIAGNOSTIC_DEFAULTS, config_number, diagnostics
import config_file
from paths import DATA, LIB

DEFAULTS = {
    "enabled": "yes",
    "airport": "SABE",
    "sources": "adsb.fi, adsb.lol, opensky",
    "adsblol_api_key": "",
    "refresh_ms": "250",
    "live_refresh_ms": "1000",
    "timeout_ms": "3000",
    "retry_delay_ms": "5000",
    "fetch_radius_km": "10",
    "display_radius_km": "10",
    "max_altitude_m": "3000",
    "hide_ground_aircraft": "yes",

    "icon_style": "plane",
    "icon_size_px": "24",
    "icon_color": "#ffcf68",
    "icon_opacity": "1.0",
    "rotate_icons": "yes",

    "show_bearing": "yes",
    "show_altitude": "yes",
    "bearing_decimals": "0",
    "altitude_decimals": "0",
    "label_font_size_px": "12",
    "label_color": "#ffcf68",
    "label_bold": "yes",
    "label_outline": "yes",
    "label_outline_color": "#000000",
    "label_spacing_px": "2",
    "label_style": "plain",

    "show_radius_circle": "off",
    "prediction_enabled": "off",
    "prediction_delay_ms": "1500",
    "animate_aircraft": "yes",
    "aircraft_icon_rate": "0",   # read from [map] (was [adsb] animation_fps)
    "smoothing_ms": "1000",
    "aircraft_position_lead_ms": "330",

    "stale_after_ms": "5000",
    "expire_after_ms": "15000",
    "stale_icon_opacity": "0.35",
    "show_connection_status": "yes",

    "latency_test_mode": "off",
    "log_network_latency": "no",
    "log_position_age": "no",
    "log_api_errors": "yes",
    "debug": "no",
    **DIAGNOSTIC_DEFAULTS,
}


DEFAULTS.update({
    "icon_style": "auto",
    "helicopter_size_px": "30",
    "light_size_px": "28",
    "twin_prop_size_px": "30",
    "small_jet_size_px": "32",
    "airliner_size_px": "36",
    "heavy_size_px": "40",
    "unknown_size_px": "28",
    "four_prop_size_px": "36",
    "quad_jet_size_px": "44",
    "glider_size_px": "30",
    "balloon_size_px": "24",
    "drone_size_px": "22",
    "ground_vehicle_size_px": "18",
    "icon_color": "#ffcf00",
    "label_color": "#ffcf00",
    "label_font_size_px": "16",
    "icon_outline": "yes",
    "icon_outline_color": "#665414",
    "icon_outline_width": "1.3",
})

DEFAULTS["icon_scale"] = "1.0"

CONFIG_FILE = DATA / "config.ini"
AIRPORTS_FILE = LIB / "airports.csv"
_AIRPORTS = {}       # code -> (lat, lon, name, geoid_m)
_AIRPORT_LIST = []   # every row once, for geoid_near()

_LOCK = threading.Lock()

_STATE = {
    "aircraft": [],
    "updated": None,
    "sample_time": None,
}

# Fictional positions spaced so their labels are readable at the initial zoom.
DEMO_AIRCRAFT = (
    dict(id="demo01", type_code="R44", lat=-34.5937, lon=-58.3986,
         altitude_m=1250, demo_bearing=320, track=160),
    dict(id="demo02", type_code="C172", lat=-34.6177, lon=-58.3816,
         altitude_m=840, demo_bearing=130, track=55),
    dict(id="demo03", type_code="B738", lat=-34.5937, lon=-58.3646,
         altitude_m=2350, demo_bearing=55, track=280),
)

# Designators used in the synthetic fixture and offline icon tests.

ICON_TYPES = {}

AIRCRAFT_GROUPS = {
    "helicopter": """
        R22 R44 R66 B06 B407 B412 B429 B505
        EC20 EC30 EC35 EC45 EC55 EC75
        AS32 AS50 AS55 AS65 A109 A119
        A139 A169 A189 S76 S92 H500
        H269 H60 MI8 MI17
    """,
    "light": """
        C150 C152 C170 C172 C175 C177
        C180 C182 C185 C206 C207 C208
        C210 C240 PA18 PA22 PA24 PA28
        P28A P28B P28R P28T PA32 PA38
        PA46 P46T P46P P46A
        BE33 BE35 BE36
        SR20 SR22 S22T DA20 DA40
        PC6 PC12 TBM7 TBM8 TBM9
        RV6 RV7 RV8 RV9 RV10 RV12 RV14
        P92 P200 P208
    """,
    "twin_prop": """
        PA23 PA27 PA30 PA31 PA34 PA44
        BE55 BE58 BE60 BE65 BE80 BE90
        BE99 BE10 BE20 BE30 BE9L
        C310 C320 C340 C402 C404 C414
        C421 C425 C441 DA42 DA62
        DHC6 DH8A DH8B DH8C DH8D
        AT43 AT45 AT46 AT72 AT75 AT76
        SF34 SW3 SW4 JS31 JS32 JS41
        P180
    """,
    "small_jet": """
        C25A C25B C25C C500 C501
        C510 C525 C550 C551 C560
        C56X C650 C680 C68A C700 C750
        LJ24 LJ25 LJ31 LJ35 LJ40 LJ45
        LJ55 LJ60 LJ70 LJ75
        E50P E55P E545 E550
        GLF4 GLF5 GLF6 G280
        FA10 FA20 FA50 F2TH F900 F7X F8X
        CL30 CL35 CL60 GLEX
        GL5T GL7T PC24 HA4T SF50
    """,
    "airliner": """
        A318 A319 A320 A321 A19N A20N A21N
        B731 B732 B733 B734 B735 B736
        B737 B738 B739 B37M B38M B39M B3XM
        B752 B753 B712
        E135 E145 E170 E175 E190 E195
        E290 E295 E75L E75S
        CRJ1 CRJ2 CRJ7 CRJ9 CRJX
        BCS1 BCS3 F70 F100
        MD80 MD81 MD82 MD83 MD87 MD88 MD90
    """,
    "heavy": """
        A306 A30B A310 A332 A333 A338 A339
        A359 A35K
        B762 B763 B764 B772 B773
        B77L B77W B778 B779
        B788 B789 B78X MD11 DC10
    """,
    "four_prop": """
        DHC7 C130 C30J A400 L188 P3
    """,
    "quad_jet": """
        A342 A343 A345 A346 A388
        B741 B742 B743 B744 B748 B74S
    """,
}

for icon_type, codes in AIRCRAFT_GROUPS.items():
    for code in codes.split():
        ICON_TYPES[code] = icon_type


def classify_aircraft(type_code, category=None):
    code = str(type_code or "").strip().upper()
    category = str(category or "").strip().upper()

    # A ground vehicle, balloon, drone or glider says so in its ADS-B category: that wins.
    special = CATEGORY_ICONS.get(category)
    if special in SPECIAL:
        return special

    # Manual aircraft overrides.
    if code in ICON_TYPES:
        return ICON_TYPES[code]

    # ICAO aircraft database.
    return classify_icao(code, category)


_read = {"key": None, "settings": None}   # config() as it was read last


def config():
    """[adsb] as config.ini has it now. Asked about 8 times a second (page and networks): the file is
    only read again when it has changed."""
    try:
        key = (CONFIG_FILE, config_file.cache_stamp(CONFIG_FILE))
    except OSError:
        key = (CONFIG_FILE, None)
    if _read["key"] != key:
        _read.update(settings=_read_config(), key=key)
    return dict(_read["settings"])


def _read_config():
    parser = configparser.ConfigParser(
        interpolation=None
    )

    settings = DEFAULTS.copy()
    try:
        parser.read(CONFIG_FILE, encoding="utf-8")
    except (configparser.Error, UnicodeError):
        settings["enabled"] = "off"
        return settings

    if parser.has_section("adsb"):
        for key in DEFAULTS:
            if parser.has_option("adsb", key):
                settings[key] = parser.get("adsb", key)
    # the aircraft icon rate lives in [map], next to the drone's (an older file: [adsb] animation_fps)
    if parser.has_option("map", "aircraft_icon_rate"):
        settings["aircraft_icon_rate"] = parser.get("map", "aircraft_icon_rate")
    elif parser.has_option("adsb", "animation_fps"):
        settings["aircraft_icon_rate"] = parser.get("adsb", "animation_fps")

    return settings


def enabled(settings=None):
    return (config() if settings is None else settings)["enabled"].lower() in (
        "yes", "true", "on", "1"
    )


def _load_airports():
    with _LOCK:
        if not _AIRPORTS:
            with open(AIRPORTS_FILE, encoding="utf-8", newline="") as f:
                rows = csv.reader(line for line in f if not line.startswith("#"))
                next(rows)
                for iata, icao, lat, lon, geoid, name in rows:
                    entry = (float(lat), float(lon), name, float(geoid))
                    _AIRPORT_LIST.append(entry)
                    for key in (iata, icao):
                        if key:
                            _AIRPORTS[key] = entry


def airport(code):
    """(lat, lon, name, geoid_m) of an airport from airports.csv, or None.
    code: IATA (3 letters, AEP) or ICAO (4 letters or digits, SABE)."""
    code = str(code or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}|[A-Z0-9]{4}", code):
        return None
    _load_airports()
    return _AIRPORTS.get(code)


@functools.lru_cache(maxsize=64)
def geoid_near(lat, lon):
    """EGM96 geoid height (m above the WGS84 ellipsoid) at the nearest listed airport.
    It changes slowly (about a metre per 100 km), so near any airport this is close enough
    to turn GNSS altitudes (ellipsoid) into metres above sea level."""
    _load_airports()
    scale = math.cos(math.radians(lat))
    return min(_AIRPORT_LIST, key=lambda a: (a[0] - lat) ** 2
               + (((a[1] - lon + 180) % 360 - 180) * scale) ** 2)[3]


def set_enabled(on):
    """The map's aircraft button: enabled = yes/no in config.ini [adsb]."""
    set_option("enabled", on)


@config_file.synchronized
def set_option(key, on):
    """Write key = yes/no in config.ini [adsb] only (comments and other settings stay as
    they are). The map's buttons: enabled (aircraft) and animate_aircraft (A)."""
    try:
        text = CONFIG_FILE.read_text(encoding="utf-8") if CONFIG_FILE.exists() else ""
        configparser.ConfigParser(interpolation=None).read_string(text)
    except (configparser.Error, UnicodeError, OSError) as error:
        raise ValueError(f"config.ini has an error, fix it first: {error}") from None
    line = f"{key} = {'yes' if on else 'no'}"
    lines = text.splitlines()
    header = next((i for i, l in enumerate(lines) if l.strip().lower() == "[adsb]"), None)
    if header is None:
        lines += ["", "[adsb]", line]
    else:
        end = next((i for i in range(header + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
        found = next((i for i in range(header + 1, end)
                      if re.match(rf"\s*{re.escape(key)}\s*[=:]", lines[i])), None)
        if found is None:
            lines.insert(header + 1, line)
        else:
            lines[found] = line
    tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
    tmp.write_text("\n".join(lines).lstrip("\n") + "\n", encoding="utf-8")
    tmp.replace(CONFIG_FILE)


def freshness_thresholds(settings):
    stale = config_number(settings.get("stale_after_ms"), DEFAULTS["stale_after_ms"], 0)
    expire = config_number(settings.get("expire_after_ms"), DEFAULTS["expire_after_ms"], stale)
    return stale, expire


def data_quality(age_ms, settings=None):
    stale, expire = freshness_thresholds(config() if settings is None else settings)
    if age_ms >= expire:
        return "expired"
    if age_ms >= stale:
        return "stale"
    return "fresh"


def publish_simulated(aircraft):
    with _LOCK:
        _STATE.update({
            "aircraft": [dict(a) for a in aircraft],
            "updated": time.time(),
            "sample_time": time.monotonic(),
        })


def clear():
    with _LOCK:
        _STATE.update({
            "aircraft": [],
            "updated": None,
            "sample_time": None,
        })


def run_demo(stop):
    while not stop.is_set():
        if enabled():
            publish_demo()
        else:
            clear()
        stop.wait(1)


def publish_demo():
    publish_simulated(
        dict(aircraft, icon_type=classify_aircraft(aircraft["type_code"]))
        for aircraft in DEMO_AIRCRAFT
    )


def overlay_state(settings, source, *, active, demo=False):
    return {
        "source": source,
        "status": "offline",
        "aircraft": [],
        "updated": None,
        "demo": demo,
        "active": active,
        "settings": {key: value for key, value in settings.items()
                     if not key.startswith("diagnostic_") and not key.endswith("_api_key")},
    }


def snapshot(demo=False):
    started = time.monotonic()
    settings = config()
    active = demo and enabled(settings)
    state = overlay_state(settings, "simulation", active=active, demo=demo)
    if demo:
        age_ms = None
        if active:
            with _LOCK:
                if _STATE["sample_time"] is not None:
                    age_ms = (time.monotonic() - _STATE["sample_time"]) * 1000
                    quality = data_quality(age_ms, settings)
                    state["status"] = quality
                    state["updated"] = _STATE["updated"]
                    if quality != "expired":
                        state["aircraft"] = [dict(a) for a in _STATE["aircraft"]]
        diagnostics.record(
            settings, "snapshot", duration_ms=(time.monotonic() - started) * 1000,
            position_age_ms=age_ms, status=state["status"], active=active,
        )
    return state
