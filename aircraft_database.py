import json
from pathlib import Path

DATABASE_PATH = Path(__file__).with_name("icao_aircraft.json")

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


def classify_icao(type_code, category=None):
    category = str(category or "").strip().upper()
    aircraft = lookup_aircraft(type_code)

    if aircraft:
        description = aircraft.get("class") or ""
        wake = aircraft.get("wake") or ""

        if len(description) == 3:
            kind, engines, propulsion = description

            if kind == "H":
                return "helicopter"

            if kind in ("L", "A", "S"):
                if propulsion in ("P", "T"):
                    if engines == "1":
                        return "light"
                    if engines == "2":
                        return "twin_prop"

                if propulsion == "J":
                    if wake in ("H", "J"):
                        return "heavy"
                    if engines == "1" or wake == "L":
                        return "small_jet"

    if category == "A7":
        return "helicopter"

    return "unknown"
