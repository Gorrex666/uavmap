
import configparser
import threading
import time

from paths import DATA

DEFAULTS = {
    "enabled": "yes",
    "refresh_ms": "1000",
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

    "stale_after_ms": "5000",
    "expire_after_ms": "15000",
    "stale_icon_opacity": "0.35",
    "show_connection_status": "yes",

    "latency_test_mode": "off",
    "log_network_latency": "no",
    "log_position_age": "no",
    "log_api_errors": "yes",
    "debug": "no",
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
    "icon_color": "#ffcf00",
    "label_color": "#ffcf00",
    "label_font_size_px": "16",
    "icon_outline": "yes",
    "icon_outline_color": "#665414",
    "icon_outline_width": "1.3",
})

DEFAULTS["icon_scale"] = "1.0"

CONFIG_FILE = DATA / "config.ini"

_LOCK = threading.Lock()

_STATE = {
    "source": "simulation",
    "status": "offline",
    "aircraft": [],
    "updated": None,
}


def config():
    parser = configparser.ConfigParser(
        interpolation=None
    )

    parser.read(CONFIG_FILE, encoding="utf-8")

    settings = DEFAULTS.copy()

    if parser.has_section("adsb"):
        for key in DEFAULTS:
            if parser.has_option("adsb", key):
                settings[key] = parser.get("adsb", key)

    return settings


def enabled():
    return config()["enabled"].lower() in (
        "yes", "true", "on", "1"
    )


def publish_simulated(aircraft):
    with _LOCK:
        _STATE.update({
            "source": "simulation",
            "status": "demo",
            "aircraft": list(aircraft),
            "updated": time.time(),
        })


def clear():
    with _LOCK:
        _STATE.update({
            "status": "offline",
            "aircraft": [],
            "updated": None,
        })


def snapshot():
    with _LOCK:
        state = dict(_STATE)
        state["aircraft"] = [
            dict(a) for a in _STATE["aircraft"]
        ]

    state["settings"] = config()

    return state
