"""adsb.fi point queries around an airport (or a fixed point) for the informational map overlay."""
import json
import math
import re
import threading
import time
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import adsb_feed
from adsb_diagnostics import config_number, diagnostics

API = "https://opendata.adsb.fi/api/v3"
MAX_BYTES = 2 * 1024 * 1024


def numeric(value):
    if type(value) in (int, float):
        try:
            if math.isfinite(value):
                return value
        except OverflowError:
            pass
    return None


def geometry(center, position):
    """Return surface distance in kilometres and initial bearing in degrees."""
    lat, lon = map(math.radians, center)
    target_lat, target_lon = map(math.radians, position)
    delta_lon = target_lon - lon
    a = (math.sin((target_lat - lat) / 2) ** 2
         + math.cos(lat) * math.cos(target_lat) * math.sin(delta_lon / 2) ** 2)
    y = math.sin(delta_lon) * math.cos(target_lat)
    x = math.cos(lat) * math.sin(target_lat) - math.sin(lat) * math.cos(target_lat) * math.cos(delta_lon)
    return 12742 * math.asin(math.sqrt(min(1, a))), math.degrees(math.atan2(y, x)) % 360


def thresholds(settings):
    """(stale, expire) position ages in ms for live mode. adsb.fi is asked every live_refresh_ms,
    so a position is always up to that old before the next answer: dim only when an answer is
    late (one interval plus 3 s for seen_pos and the network), or every marker blinks."""
    stale, expire = adsb_feed.freshness_thresholds(settings)
    interval = config_number(settings["live_refresh_ms"], 1000, 1000)
    stale = max(stale, interval + 3000)
    return stale, max(expire, stale)


def normalize(payload, center, settings, received_at, hidden=None):
    """Aircraft to show. hidden (a dict), if given, gets how many were left out and why."""
    hidden = {} if hidden is None else hidden
    if not isinstance(payload, dict) or not isinstance(payload.get("ac"), list):
        raise ValueError("missing aircraft array")
    timestamp = numeric(payload.get("now"))
    if timestamp is None or timestamp <= 0:
        raise ValueError("missing response timestamp")
    if timestamp >= 100_000_000_000:
        timestamp /= 1000
    response_age = max(0, received_at - timestamp)
    max_altitude = config_number(settings["max_altitude_m"], 3000, 0)
    radius = config_number(settings["display_radius_km"], 10, 0)
    hide_ground = settings["hide_ground_aircraft"].lower() in ("yes", "true", "on", "1")
    reports = {}
    for row in payload["ac"]:
        if not isinstance(row, dict):
            continue
        ident = row.get("hex")
        lat, lon, age = (numeric(row.get(key)) for key in ("lat", "lon", "seen_pos"))
        if (not isinstance(ident, str) or not re.fullmatch(r"[0-9a-fA-F]{6}", ident)
                or None in (lat, lon, age) or not -90 <= lat <= 90
                or not -180 <= lon <= 180 or age < 0):
            continue
        on_ground = row.get("alt_baro") == "ground"
        baro, geom = numeric(row.get("alt_baro")), numeric(row.get("alt_geom"))
        if not on_ground and baro is None and geom is None:
            continue
        ident = ident.lower()
        if ident in reports and reports[ident][0] <= age:
            continue
        reports[ident] = (age, lat, lon, on_ground, baro, geom, row)

    # Heights in metres above sea level, like the rest of the map.
    # alt_geom is GNSS height above the WGS84 ellipsoid: minus the geoid height = ASL.
    # alt_baro is pressure altitude (standard 1013.25 hPa): off by the day's pressure,
    # tens of metres (and below zero near the runway on a high-pressure day). Aircraft that
    # send only alt_baro get the offset seen on the aircraft that send both.
    geoid = adsb_feed.geoid_near(round(center[0], 2), round(center[1], 2))
    offsets = sorted(g * 0.3048 - geoid - b * 0.3048 for _, _, _, ground, b, g, _ in reports.values()
                     if not ground and b is not None and g is not None)
    offset = offsets[len(offsets) // 2] if offsets else None

    aircraft = []
    for ident, (age, lat, lon, on_ground, baro, geom, row) in reports.items():
        if on_ground:
            altitude_m, source = None, "ground"
        elif geom is not None:
            altitude_m, source = geom * 0.3048 - geoid, "gnss"
        elif offset is not None:
            altitude_m, source = baro * 0.3048 + offset, "baro_corrected"
        else:
            altitude_m, source = baro * 0.3048, "baro"
        distance, bearing = geometry(center, (lat, lon))
        position_age = (response_age + age) * 1000
        reason = ("ground" if on_ground and hide_ground
                  else "altitude" if altitude_m is not None and altitude_m > max_altitude
                  else "distance" if distance > radius
                  else "old" if position_age >= thresholds(settings)[1] else None)
        if reason:
            hidden[reason] = hidden.get(reason, 0) + 1
            continue
        track = numeric(row.get("track"))
        speed = numeric(row.get("gs"))   # ground speed, knots
        aircraft.append({
            "id": ident, "lat": lat, "lon": lon, "altitude_m": altitude_m, "altitude_source": source,
            "on_ground": on_ground,
            "bearing": bearing, "track": track % 360 if track is not None else None,
            "speed_mps": speed * 0.514444 if speed is not None and 0 <= speed < 2000 else None,
            "initial_age_ms": position_age, "icon_type": adsb_feed.classify_aircraft(row.get("t"), row.get("category")),
        })
    return aircraft


def fetch(center, settings, hidden=None):
    lat, lon = center
    radius_km = config_number(settings["fetch_radius_km"], 10, 0.1)
    radius_nm = min(250, math.ceil(radius_km / 1.852))
    timeout = min(10, config_number(settings["timeout_ms"], 3000, 500) / 1000)
    req = Request(
        f"{API}/lat/{lat:.6f}/lon/{lon:.6f}/dist/{radius_nm}",
        headers={"Accept": "application/json", "User-Agent": "UAVMap/ADS-B"},
    )
    with urlopen(req, timeout=timeout) as response:
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("ADS-B response too large")
    received = time.monotonic()
    return normalize(json.loads(body), center, settings, time.time(), hidden), received


def retry_after(value):
    if value:
        try:
            return max(0, int(value))
        except ValueError:
            try:
                return max(0, parsedate_to_datetime(value).timestamp() - time.time())
            except (TypeError, ValueError, OverflowError, OSError):
                pass
    return 0


class LiveFeed:
    """center: a fixed (lat, lon) from --adsb-live, or None to follow config.ini [adsb] airport."""

    def __init__(self, center=None):
        self.fixed = center
        self.lock = threading.Lock()
        self.aircraft = []
        self.received = None
        self.fetched_center = None
        self.hidden = {}
        self.status = "waiting"

    def place(self, settings):
        """(center, airport): where to look. center is None for an unknown airport code."""
        if self.fixed is not None:
            return self.fixed, None
        code = str(settings.get("airport", "")).strip().upper()
        found = adsb_feed.airport(code)
        return (found[:2] if found else None), {"code": code, "name": found[2] if found else None}

    @property
    def center(self):
        return self.place(adsb_feed.config())[0]

    def run(self, stop):
        while not stop.is_set():
            settings = adsb_feed.config()
            if not adsb_feed.enabled(settings):
                with self.lock:
                    self.aircraft, self.received, self.status = [], None, "waiting"
                diagnostics.close()
                stop.wait(1)
                continue
            center, _ = self.place(settings)
            if center is None:
                # unknown airport code: no requests until config.ini names a real one
                with self.lock:
                    self.aircraft, self.received, self.status = [], None, "unknown_airport"
                stop.wait(2)
                continue
            # Provider limit is one request per second. Poll independently of browser tabs.
            delay = min(3600, config_number(settings["live_refresh_ms"], 1000, 1000) / 1000)
            retry = min(3600, config_number(settings["retry_delay_ms"], 5000, 0) / 1000)
            started = time.monotonic()
            try:
                hidden = {}
                aircraft, received = fetch(center, settings, hidden)
            except HTTPError as error:
                error.close()
                status = "rate_limited" if error.code == 429 else "unavailable"
                delay = max(delay, 30 if error.code in (400, 401, 403, 404, 429) else 0,
                            retry_after(error.headers.get("Retry-After")) if error.headers else 0,
                            retry)
            except (OSError, ValueError, HTTPException):
                status = "unavailable"
                delay = max(delay, retry)
            else:
                status = "connected"
                with self.lock:
                    self.aircraft, self.received, self.status = aircraft, received, status
                    self.fetched_center, self.hidden = center, hidden
            if status != "connected":
                with self.lock:
                    self.status = status
                    if self.fetched_center != center:   # the airport changed: old positions are elsewhere
                        self.aircraft, self.received = [], None
            diagnostics.record(settings, "provider_poll", source="adsb.fi",
                               duration_ms=(time.monotonic() - started) * 1000, status=status)
            stop.wait(min(delay, threading.TIMEOUT_MAX / 2))

    def snapshot(self):
        settings = adsb_feed.config()
        active = adsb_feed.enabled(settings)
        state = adsb_feed.overlay_state(settings, "adsb.fi", active=active)
        if active:
            center, state["airport"] = self.place(settings)
            state["center"] = center
            with self.lock:
                aircraft, received, state["status"] = self.aircraft, self.received, self.status
                state["hidden"] = dict(self.hidden)
                if self.fetched_center != center:
                    aircraft, received, state["hidden"] = [], None, {}
            if center is None:
                state["status"] = "unknown_airport"
            elif state["status"] == "unknown_airport":
                state["status"] = "waiting"
            if received is not None:
                elapsed = (time.monotonic() - received) * 1000
                stale, expire = thresholds(settings)
                for item in aircraft:
                    age = item["initial_age_ms"] + elapsed
                    if age < expire:
                        state["aircraft"].append(dict(
                            item, quality="fresh" if age < stale else "stale",
                            stale_in_ms=max(0, stale - age), expire_in_ms=expire - age, age_ms=age,
                        ))
        return state
