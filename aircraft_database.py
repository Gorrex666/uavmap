import json

from paths import APP

DATABASE_PATH = APP / "icao_aircraft.json"

try:
    AIRCRAFT = json.loads(
        DATABASE_PATH.read_text(encoding="utf-8")
    )
except (OSError, ValueError):
    AIRCRAFT = {}
    print("ICAO database unavailable")


def lookup_aircraft(type_code):
    code = str(type_code or "").strip().upper()
    return AIRCRAFT.get(code)


# Like FlightRadar24, aircraft are grouped by size, one icon per group: the ICAO type class
# ("L2J" = landplane, 2 engines, jet) and wake category decide; without a known type, the
# ADS-B emitter category (A1 light ... A5 heavy, B1 glider, B2 balloon, B6 drone, C1/C2
# ground vehicles) picks the size. Never a diamond: the last fallback is a generic plane.
CATEGORY_ICONS = {
    "A1": "light", "A2": "small_jet", "A3": "airliner", "A4": "airliner", "A5": "heavy",
    "A6": "small_jet", "A7": "helicopter", "B1": "glider", "B2": "balloon", "B4": "light",
    "B6": "drone", "C1": "ground_vehicle", "C2": "ground_vehicle",
}
SPECIAL = ("glider", "balloon", "drone", "ground_vehicle")


def classify_icao(type_code, category=None):
    category = str(category or "").strip().upper()
    by_category = CATEGORY_ICONS.get(category)
    if by_category in SPECIAL:   # a vehicle, balloon, drone or glider says so itself
        return by_category
    aircraft = lookup_aircraft(type_code)
    description = (aircraft or {}).get("class") or ""
    wake = ((aircraft or {}).get("wake") or "")[:1]
    if len(description) == 3:
        kind, engines, propulsion = description
        n = int(engines) if engines.isdigit() else 2   # "C" = coupled engines
        if kind in ("H", "G"):        # helicopter, gyrocopter
            return "helicopter"
        if kind == "T":               # tiltrotor
            return "twin_prop"
        if propulsion in ("P", "T", "E"):
            return "light" if n <= 1 else "twin_prop" if n == 2 else "four_prop"
        if propulsion == "J":
            if n >= 4 or (n == 3 and wake in ("H", "J")):
                return "quad_jet"
            if wake in ("H", "J"):
                return "heavy"
            return "small_jet"        # business, regional and military jets (airliners are listed by name)
    return by_category or "unknown"
