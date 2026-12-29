"""Point queries around an airport (or a fixed point) for the informational map overlay.

Several free networks are asked in parallel (config.ini [adsb] sources: adsb.fi, airplanes.live,
adsb.lol; each has its own volunteer receivers, so together they see more aircraft),
each on its own thread with its own rate limit and back-off. Their raw reports are merged by
aircraft address, keeping the newest position, before the filters run: an aircraft seen by both
networks is drawn and counted once.

Speed: each network is asked every live_refresh_ms counted from the START of each
request (not from each answer, so a 0.6 s answer does not make it slower), one request at a time.
1300 by default: the networks allow one a second, and requests sent exactly a second apart reach
them now and then a little closer together than that: a 429 every few seconds (adsb.fi, Dec 2026).
After a 429 a network is asked a little less often (SLOWER_S), which also makes room for a second
computer behind the same address, and as often as before again after a while. The connection is kept
open between requests (saves the TCP and TLS set-up, about three round trips to Europe), answers come
gzipped, and the second networks start a share of the interval apart (three: every third), so the
merged picture changes several times a second.

Late 2026: airplanes.live answers only IPs that feed it (403 otherwise; asked again every 30 min,
"refused" in the status box), and adsb.lol allows 500 requests a day per IP without a key, so it is
paced to its allowance (budget(): its x-ratelimit headers, or DAILY) instead of every second."""
import json
import math
import re
import threading
import time
import zlib
from email.utils import parsedate_to_datetime
from http.client import BadStatusLine, HTTPConnection, HTTPException, HTTPSConnection
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, getproxies, proxy_bypass, urlopen

import adsb_feed
from adsb_diagnostics import config_number, diagnostics

API = "https://opendata.adsb.fi/api/v3"
# point query URL per network (same readsb JSON: "now" + "ac" rows); radius in nautical miles
PROVIDERS = {
    "adsb.fi": API + "/lat/{lat:.6f}/lon/{lon:.6f}/dist/{nm}",
    "airplanes.live": "https://api.airplanes.live/v2/point/{lat:.6f}/{lon:.6f}/{nm}",
    "adsb.lol": "https://api.adsb.lol/v2/lat/{lat:.6f}/lon/{lon:.6f}/dist/{nm}",   # ODbL; key optional
    # OpenSky Network, no account: its own receivers, a box instead of a circle, its own answer
    # format (from_opensky()), 400 credits a day per IP (1 a request for a box up to 25 sq deg),
    # positions every 10 s. Non-commercial use.
    "opensky": ("https://opensky-network.org/api/states/all?lamin={lamin:.4f}&lomin={lomin:.4f}"
                "&lamax={lamax:.4f}&lomax={lomax:.4f}&extended=1"),
}
# Networks with a daily allowance per IP: requests a day (no key, with a key) until their own
# x-ratelimit headers say otherwise. adsb.lol (late 2026): 500 a day per IP without a key; a free
# key from https://www.adsb.lol/mmb gives 1,000 (ad hoc) or 7,200 (feeders). Asked every second,
# 500 last 8 minutes, then every answer is a 429 until the reset (00:00 UTC).
# OpenSky (no account): 400 credits a day; X-Rate-Limit-Remaining in each answer, refilled daily.
DAILY = {"adsb.lol": (500, 7200), "opensky": (400, 400)}
MIN_INTERVAL = {"opensky": 10}   # s: anonymous OpenSky positions change only every 10 s
KEYS = {"adsb.lol": "adsblol_api_key"}   # config.ini [adsb] setting -> sent as x-api-key
USE = 0.9          # spend at most this share of a daily allowance
REFUSED_S = 1800   # after a 403 (airplanes.live: feeders only since Aug 2026) ask again after 30 min
MAX_BACKOFF_S = 600
# A 429 from a network without a daily allowance (one request a second per IP): each one adds SLOWER_S
# to the time between its requests, up to SLOWEST_S; every FASTER_AFTER_S without one takes a step back.
SLOWER_S = 0.25
SLOWEST_S = 2.0
FASTER_AFTER_S = 300
MAX_BYTES = 2 * 1024 * 1024


def sources(settings):
    """The networks to ask, in config.ini order; unknown names are skipped, none = adsb.fi."""
    names = [n.strip().lower() for n in str(settings.get("sources", "adsb.fi")).split(",")]
    picked = [n for n in dict.fromkeys(names) if n in PROVIDERS]
    return picked or ["adsb.fi"]


def payload_time(payload):
    """The answer's "now" in seconds (readsb gives milliseconds), or None."""
    if not isinstance(payload, dict):
        return None
    t = numeric(payload.get("now"))
    if t is None or t <= 0:
        return None
    return t / 1000 if t >= 100_000_000_000 else t


CLOCK_KEEP_S = 300   # how long an answer is used to learn how wrong this computer's clock is


def clock_bounds(headers, sent, received):
    """(least, most) seconds this computer's clock can be ahead of the network's (negative: behind), from
    one answer: the network wrote its Date (whole seconds, so up to a second later) between sent and
    received. None without a Date."""
    try:
        cached = first_int(headers.get("Age"))
        date = parsedate_to_datetime(headers["Date"]).timestamp() + (cached or 0)
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError, OSError):
        return None
    least, most = sent - date - (1 if cached is None else 2), received - date
    return (least, most) if least <= most else None   # the clock was set between the two


def common(bounds):
    """What all these (least, most) allow, or None."""
    least, most = max(b[0] for b in bounds), min(b[1] for b in bounds)
    return (least, most) if least <= most else None


class Clock:
    """How far ahead of the networks' clocks this computer's is. An answer says how old its positions are
    by the network's clock ("now"); adsb.fi has new ones every 2 s, so they are 0 to 2 s old when they come.
    With this clock 2 s behind they all seemed to be brand new, and every aircraft jumped at each update,
    65 m on average (0.606 to 0.610; at one request a second the error was always the same: no jumps).
    One answer tells it to about a second; many, each at another part of the second, to about their
    travel time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.seen = {}   # network -> [(when, (least, most)), ...], oldest first

    def ahead(self, provider, headers, sent, received):
        """The smallest correction (seconds) that fits all answers of the last minutes; 0 for a clock that
        may be right."""
        now = time.monotonic()
        with self.lock:
            own = self.seen.setdefault(provider, [])
            bounds = clock_bounds(headers, sent, received)
            if bounds:
                own.append((now, bounds))
            for name, kept in self.seen.items():
                kept[:] = [k for k in kept if now - k[0] < CLOCK_KEEP_S]
            while own and not common([b for _, b in own]):
                own.pop(0)   # the clock was set since: only the answers after it count
            if not own:
                return 0
            fits = common([b for _, b in own])
            for name, kept in self.seen.items():   # the other networks', if they agree
                other = common([b for _, b in kept]) if kept and name != provider else None
                fits = other and common([fits, other]) or fits
        return min(max(0, fits[0]), fits[1])


_clock = Clock()


def merge(answers, now):
    """One readsb payload from several answers [(payload, received wall time)], at wall time now.
    Each row's seen_pos is made relative to now (its answer's own age added); for an aircraft in
    more than one answer the row with the newest position wins."""
    best = {}
    for payload, received in answers:
        stamp = payload_time(payload)
        if stamp is None or not isinstance(payload.get("ac"), list):
            continue
        shift = max(0, received - stamp) + max(0, now - received)
        for row in payload["ac"]:
            report = position_report(row)
            if report is None:
                continue
            key, seen = report[:2]
            age = seen + shift
            if key not in best or age < best[key]["seen_pos"]:
                best[key] = dict(row, seen_pos=age)
    return {"now": now, "ac": list(best.values())}


# OpenSky aircraft category (extended=1) -> ADS-B emitter category, as readsb reports it
OPENSKY_CATEGORY = {2: "A1", 3: "A2", 4: "A3", 5: "A4", 6: "A5", 7: "A6", 8: "A7", 9: "B1", 10: "B2",
                    11: "B3", 12: "B4", 14: "B6", 15: "B7", 16: "C1", 17: "C2", 18: "C3", 19: "C4", 20: "C5"}


def from_opensky(payload):
    """OpenSky /states/all (one array per aircraft; metres, m/s, Unix seconds) -> readsb rows
    (feet, knots, seen_pos), so it merges with the other networks' answers."""
    if not isinstance(payload, dict) or numeric(payload.get("time")) is None:
        raise ValueError("not an OpenSky answer")
    now = payload["time"]
    rows = []
    for s in payload.get("states") or []:
        if not isinstance(s, list) or len(s) < 17 or not isinstance(s[0], str):
            continue
        seen, lon, lat = numeric(s[3]), numeric(s[5]), numeric(s[6])
        if seen is None or lat is None or lon is None:
            continue
        row = {"hex": s[0].strip(), "lat": lat, "lon": lon, "seen_pos": max(0, now - seen)}
        if isinstance(s[1], str) and s[1].strip():
            row["flight"] = s[1]
        baro, geom, speed, track, rate = (numeric(s[i]) for i in (7, 13, 9, 10, 11))
        if s[8] is True:
            row["alt_baro"] = "ground"
        else:
            if baro is not None:
                row["alt_baro"] = baro / 0.3048
            if geom is not None:
                row["alt_geom"] = geom / 0.3048
        if speed is not None:
            row["gs"] = speed / 0.514444
        if track is not None:
            row["track"] = track
        if rate is not None:
            row["baro_rate"] = rate * 196.850
        if isinstance(s[14], str):
            row["squawk"] = s[14]
        if len(s) > 17 and s[17] in OPENSKY_CATEGORY:
            row["category"] = OPENSKY_CATEGORY[s[17]]
        if s[16] == 2:
            row["type"] = "mlat"
        rows.append(row)
    return {"now": now, "ac": rows}


CONVERT = {"opensky": from_opensky}


def box(center, radius_km):
    """(lamin, lomin, lamax, lomax) around center, at most 25 square degrees (1 OpenSky credit)."""
    lat, lon = center
    dlat = radius_km / 111.32
    dlon = radius_km / (111.32 * max(0.01, math.cos(math.radians(lat))))
    shrink = min(1.0, math.sqrt(25 / (4 * dlat * dlon)))
    dlat, dlon = dlat * shrink, dlon * shrink
    return max(-90, lat - dlat), max(-180, lon - dlon), min(90, lat + dlat), min(180, lon + dlon)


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
    interval = config_number(settings["live_refresh_ms"], 1300, 1000)
    stale = max(stale, interval + 3000)
    return stale, max(expire, stale)


def position_report(row):
    """Read fields needed to show a position before choosing between providers."""
    if not isinstance(row, dict):
        return None
    ident = row.get("hex")
    lat, lon, age = (numeric(row.get(key)) for key in ("lat", "lon", "seen_pos"))
    if (not isinstance(ident, str) or not re.fullmatch(r"[0-9a-fA-F]{6}", ident)
            or None in (lat, lon, age) or not -90 <= lat <= 90
            or not -180 <= lon <= 180 or age < 0):
        return None
    on_ground = row.get("alt_baro") == "ground"
    baro, geom = numeric(row.get("alt_baro")), numeric(row.get("alt_geom"))
    if not on_ground and baro is None and geom is None:
        return None
    return ident.lower(), age, lat, lon, on_ground, baro, geom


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
    expire = thresholds(settings)[1]
    reports = {}
    for row in payload["ac"]:
        report = position_report(row)
        if report is None:
            continue
        ident, age, lat, lon, on_ground, baro, geom = report
        if ident in reports and reports[ident][0] <= age:
            continue
        reports[ident] = (age, lat, lon, on_ground, baro, geom, row)

    # Heights in metres above sea level, like the rest of the map.
    # alt_geom is GNSS height above the WGS84 ellipsoid: minus the geoid height = ASL.
    # alt_baro is pressure altitude (standard 1013.25 hPa): off by the day's pressure,
    # tens of metres (and below zero near the runway on a high-pressure day). Aircraft that
    # send only alt_baro get the offset seen on the aircraft that send both.
    geoid = adsb_feed.geoid_near(round(center[0], 2), round(center[1], 2))
    offsets = sorted(g * 0.3048 - geoid - b * 0.3048 for age, _, _, ground, b, g, _ in reports.values()
                     if not ground and b is not None and g is not None and (response_age + age) * 1000 < expire)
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
                  else "old" if position_age >= expire else None)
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


HEADERS = {"Accept": "application/json", "Accept-Encoding": "gzip", "User-Agent": "UAVMap/ADS-B"}


def unpack(body, encoding):
    """The answer's bytes, unzipped if the network sent them gzipped (at most MAX_BYTES)."""
    if len(body) > MAX_BYTES:
        raise ValueError("ADS-B response too large")
    if (encoding or "").strip().lower() == "gzip":
        z = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            body = z.decompress(body, MAX_BYTES + 1)
        except zlib.error as error:
            raise ValueError(f"bad gzip answer: {error}") from None
        if len(body) > MAX_BYTES or z.unconsumed_tail:
            raise ValueError("ADS-B response too large")
    return body


class Link:
    """One connection to one network, kept open between requests (HTTP keep-alive). Through a
    proxy (HTTPS_PROXY and the like) each request goes through urlopen, as before."""

    def __init__(self):
        self.lock = threading.Lock()
        self.conn = None
        self.key = None
        self.headers = None   # the last answer's headers (rate limit), errors included

    def close(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except OSError:
                pass
        self.conn = self.key = None

    def get(self, url, timeout, extra=None):
        """(body bytes, unzipped). Raises HTTPError for 4xx/5xx, OSError/HTTPException on failures.
        extra: more request headers (an API key)."""
        parts = urlsplit(url)
        headers = dict(HEADERS, **(extra or {}))
        if parts.scheme not in ("http", "https") or (getproxies().get(parts.scheme)
                                                    and not proxy_bypass(parts.hostname or "")):
            try:
                with urlopen(Request(url, headers=headers), timeout=timeout) as response:
                    self.headers = response.headers
                    return unpack(response.read(MAX_BYTES + 1), response.headers.get("Content-Encoding"))
            except HTTPError as error:
                self.headers = error.headers
                raise
        path = parts.path + ("?" + parts.query if parts.query else "")
        key = (parts.scheme, parts.netloc)
        with self.lock:
            for attempt in (0, 1):
                reused = self.conn is not None and self.key == key
                if not reused:
                    self.close()
                    self.conn = (HTTPSConnection if parts.scheme == "https" else HTTPConnection)(
                        parts.netloc, timeout=timeout)
                    self.key = key
                elif self.conn.sock is not None:
                    self.conn.sock.settimeout(timeout)
                try:
                    self.conn.request("GET", path, headers=headers)
                    response = self.conn.getresponse()
                    body = response.read(MAX_BYTES + 1)
                except (ConnectionError, HTTPException, OSError) as error:
                    self.close()
                    if reused and attempt == 0 and isinstance(error, (ConnectionError, BadStatusLine)):
                        continue   # the network closed the idle connection: once more on a new one
                    raise
                if len(body) > MAX_BYTES or response.will_close:
                    self.close()
                self.headers = response.headers
                if response.status >= 400:
                    raise HTTPError(url, response.status, response.reason, response.headers, None)
                return unpack(body, response.headers.get("Content-Encoding"))


_links = {name: Link() for name in PROVIDERS}


def fetch_raw(center, settings, provider="adsb.fi"):
    """One network's answer: (payload, wall time received). Raises on errors."""
    lat, lon = center
    # never ask for less than is drawn: a display radius raised alone used to show only the fetch radius
    radius_km = max(config_number(settings["fetch_radius_km"], 10, 0.1),
                    config_number(settings["display_radius_km"], 10, 0.1))
    radius_nm = min(250, math.ceil(radius_km / 1.852))
    timeout = min(10, config_number(settings["timeout_ms"], 3000, 500) / 1000)
    key = api_key(settings, provider)
    lamin, lomin, lamax, lomax = box(center, radius_km)
    url = PROVIDERS[provider].format(lat=lat, lon=lon, nm=radius_nm,
                                     lamin=lamin, lomin=lomin, lamax=lamax, lomax=lomax)
    sent = time.time()
    body = _links[provider].get(url, timeout, {"x-api-key": key} if key else None)
    received = time.time()   # before the answer is read: that takes a moment
    payload = json.loads(body)
    if provider in CONVERT:
        payload = CONVERT[provider](payload)
    if payload_time(payload) is None or not isinstance(payload.get("ac"), list):
        raise ValueError("not an aircraft answer")
    ahead = _clock.ahead(provider, _links[provider].headers, sent, received)
    if ahead:   # the answer's time, by this computer's clock
        payload = dict(payload, now=payload_time(payload) + ahead)
    return payload, received


def fetch(center, settings, hidden=None, provider="adsb.fi"):
    payload, received_wall = fetch_raw(center, settings, provider)
    received = time.monotonic()
    return normalize(payload, center, settings, received_wall, hidden), received


def api_key(settings, provider):
    return str(settings.get(KEYS.get(provider, ""), "") or "").strip()


def first_int(value):
    """The leading whole number of a header ("500, 500;w=86400" -> 500), or None."""
    found = re.match(r"\s*(\d+)", str(value or ""))
    return int(found.group(1)) if found else None


def quota(headers):
    """(limit, remaining, seconds to reset) from x-ratelimit-* headers (adsb.lol) or OpenSky's
    X-Rate-Limit-Remaining / X-Rate-Limit-Retry-After-Seconds; None where missing."""
    if headers is None:
        return None, None, None
    get = lambda *names: next((v for v in (first_int(headers.get(n)) for n in names) if v is not None), None)
    limit = get("x-ratelimit-limit")
    remaining = get("x-ratelimit-remaining", "x-rate-limit-remaining")
    reset = get("x-ratelimit-reset", "x-rate-limit-retry-after-seconds")
    if reset is not None and reset > 1_000_000_000:   # a time stamp, not seconds
        reset = max(0, reset - time.time())
    return limit, remaining, reset


def budget(provider, settings, headers=None):
    """(seconds between requests so the daily allowance lasts, allowance a day); (0, None) for
    networks without one. With the network's remaining count and reset time, what is left is
    spread over the time to the reset; otherwise the day's allowance over 24 hours."""
    if provider not in DAILY:
        return 0, None
    limit, remaining, reset = quota(headers)
    limit = limit or DAILY[provider][1 if api_key(settings, provider) else 0]
    if remaining is not None and not reset:
        reset = to_utc_midnight()   # OpenSky says what is left, not when it refills (daily)
    if remaining is not None and reset:
        return max(MIN_INTERVAL.get(provider, 0), reset / max(1, remaining * USE)), limit
    return max(MIN_INTERVAL.get(provider, 0), 86400 / (limit * USE)), limit


def to_utc_midnight(now=None):
    """Seconds to the next 00:00 UTC (at least 60)."""
    now = time.time() if now is None else now
    return max(60.0, 86400 - now % 86400)


def wait_text(seconds):
    return f"{seconds:.0f} s" if seconds < 90 else f"{seconds / 60:.0f} min"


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
        self.answers = {}    # network -> (payload, wall time received, center)
        self.statuses = {}   # network -> connected / waiting / rate_limited / unavailable
        self.answer_ms = {}  # network -> how long its last answer took, ms (status box)
        self.counts = {}     # network -> aircraft it sends that are shown, and how many only it sends
        self.notes = {}      # network -> short text for the status box (pacing, why it refuses)
        self.failures = {}   # network -> errors in a row (the wait after an error grows with them)
        self.slower = {}     # network -> (seconds added between its requests after 429s, since when)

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
        """One polling thread per network (each keeps its own rate limit and back-off). Each
        starts a share of the interval after the one before: with two, the merged picture gets
        a new answer every half interval instead of two at about the same time."""
        names = list(PROVIDERS)
        threads = [threading.Thread(target=self.poll, args=(name, stop, i / len(names)), daemon=True)
                   for i, name in enumerate(names)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    def extra(self, provider, refused=False):
        """Seconds to add between this network's requests: one step more after each 429 (refused), one
        less for every FASTER_AFTER_S without."""
        added, since = self.slower.get(provider, (0.0, 0.0))
        now = time.monotonic()
        if refused:
            added, since = min(SLOWEST_S, added + SLOWER_S), now
        elif added and now - since >= FASTER_AFTER_S:
            added, since = max(0.0, added - SLOWER_S), now
        self.slower[provider] = added, since
        return added

    def poll(self, provider, stop, phase=0.0):
        """Ask one network over and over. phase: fraction of an interval to wait first."""
        if phase:
            interval = config_number(adsb_feed.config()["live_refresh_ms"], 1300, 1000) / 1000
            stop.wait(min(interval, 3600) * phase)
        while not stop.is_set():
            settings = adsb_feed.config()
            if not adsb_feed.enabled(settings) or provider not in sources(settings):
                with self.lock:
                    self.answers.pop(provider, None)
                    self.statuses.pop(provider, None)
                    if not adsb_feed.enabled(settings):
                        self.aircraft, self.received, self.status = [], None, "waiting"
                if provider == "adsb.fi" and not adsb_feed.enabled(settings):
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
            # Each network allows one request per second. Poll independently of browser tabs.
            # The interval counts from the start of each request (one at a time); after an error
            # the back-off counts from the answer.
            interval = min(3600, config_number(settings["live_refresh_ms"], 1300, 1000) / 1000)
            retry = min(3600, config_number(settings["retry_delay_ms"], 5000, 0) / 1000)
            link = _links.get(provider)
            pace, allowance = budget(provider, settings, getattr(link, "headers", None))
            slower = self.extra(provider)
            interval = max(interval + slower, pace)
            note = f"asked every {interval:.1f} s for now: it refused more" if slower and not allowance else None
            started = time.monotonic()
            backoff = 0
            try:
                payload, received = fetch_raw(center, settings, provider)
            except HTTPError as error:
                error.close()
                headers = error.headers or getattr(link, "headers", None)
                if error.code == 403:
                    # airplanes.live answers only IPs that feed it (since Aug 2026); adsb.lol a bad key
                    status, backoff = "refused", REFUSED_S
                    note = ("only answers feeders' IPs, see airplanes.live/get-started"
                            if provider == "airplanes.live" else
                            "check [adsb] adsblol_api_key" if api_key(settings, provider) else None)
                else:
                    status = "rate_limited" if error.code == 429 else "unavailable"
                    _, remaining, reset = quota(headers)
                    wait = retry_after(headers.get("Retry-After")) if headers else 0
                    if error.code == 429 and reset and not remaining:
                        wait = max(wait, reset)   # the day's allowance is spent: wait for the reset
                    if error.code == 429 and not allowance:
                        # too fast for its one a second: a few seconds' pause ([adsb] retry_delay_ms),
                        # longer while it goes on refusing, then a little slower than before
                        interval += self.extra(provider, refused=True) - slower
                        n = self.failures.get(provider, 0)
                        backoff = max(interval, wait, min(MAX_BACKOFF_S, max(1, retry) * 2 ** min(n, 6)))
                        note = f"asked too often, next try in {wait_text(backoff)}, then every {interval:.1f} s"
                    else:
                        backoff = max(interval, 30 if error.code in (400, 401, 404, 429) else 0, wait, retry)
                    if error.code == 429 and allowance:
                        note = (f"{allowance} requests a day used up, next try in {wait_text(backoff)}"
                                + ("" if provider not in KEYS or api_key(settings, provider)
                                   else "; a free key raises it"))
            except (OSError, ValueError, HTTPException):
                status = "unavailable"
                backoff = max(interval, retry)
            else:
                status = "connected"
                with self.lock:
                    self.answers[provider] = (payload, received, center)
                if allowance:
                    pace, _ = budget(provider, settings, getattr(link, "headers", None))
                    interval = max(interval, pace)
                    _, remaining, _ = quota(getattr(link, "headers", None))
                    if pace > 1.5:
                        note = (f"every {wait_text(pace)}, {allowance} requests a day"
                                + (f", {remaining} left" if remaining is not None else ""))
            if status == "connected":
                self.failures[provider] = 0
            else:
                # repeated errors: wait longer each time (up to 10 min), as config.ini promises
                n = self.failures[provider] = self.failures.get(provider, 0) + 1
                if status == "unavailable":
                    backoff = max(backoff, min(MAX_BACKOFF_S, backoff * 2 ** min(n - 1, 6)))
            took = time.monotonic() - started
            with self.lock:
                self.statuses[provider] = status
                self.notes[provider] = note
                self.answer_ms[provider] = round(took * 1000) if status == "connected" else None
                self.combine(settings, center)
            diagnostics.record(settings, "provider_poll", source=provider,
                               duration_ms=took * 1000, status=status)
            delay = backoff if backoff else max(0.0, started + interval - time.monotonic())
            stop.wait(min(delay, threading.TIMEOUT_MAX / 2))

    def combine(self, settings, center):
        """Merge the latest answers of the networks in use (call with the lock held)."""
        names = sources(settings)
        states = [self.statuses.get(n, "waiting") for n in names]
        self.status = ("connected" if "connected" in states else "rate_limited" if "rate_limited" in states
                       else "unavailable" if "unavailable" in states or "refused" in states else "waiting")
        # an answer older than expire_after_ms (adsb.lol, asked every few minutes) adds only old
        # positions: leave it out instead of counting its aircraft as "hidden: old"
        expire = thresholds(settings)[1] / 1000
        recent = {n: v for n, v in self.answers.items()
                  if n in names and v[2] == center and time.time() - v[1] < expire}
        answers = [(p, t) for p, t, c in recent.values()]
        if not answers:
            if self.fetched_center != center:   # the airport changed: old positions are elsewhere
                self.aircraft, self.received = [], None
            return
        now = time.time()
        hidden = {}
        try:
            aircraft = normalize(merge(answers, now), center, settings, now, hidden)
        except ValueError:
            return
        self.aircraft, self.received = aircraft, time.monotonic()
        self.fetched_center, self.hidden = center, hidden
        # what each network adds: aircraft it sends that are shown, and how many only it sends
        shown = {a["id"] for a in aircraft}
        ids = {n: {str(r.get("hex", "")).lower() for r in p.get("ac", []) if isinstance(r, dict)} & shown
               for n, (p, t, c) in recent.items()}
        self.counts = {n: {"shown": len(s), "only": len(s - set().union(*(o for m, o in ids.items() if m != n)))}
                       for n, s in ids.items()}

    def snapshot(self):
        settings = adsb_feed.config()
        active = adsb_feed.enabled(settings)
        names = sources(settings)
        state = adsb_feed.overlay_state(settings, " + ".join(names), active=active)
        state["live"] = True
        if active:
            with self.lock:
                state["sources"] = {n: self.statuses.get(n, "waiting") for n in names}
                state["answer_ms"] = {n: self.answer_ms.get(n) for n in names}
                state["source_counts"] = {n: self.counts.get(n) for n in names}
                state["source_notes"] = {n: self.notes.get(n) for n in names if self.notes.get(n)}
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
