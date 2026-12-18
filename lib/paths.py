"""Where uavmap keeps its files.

APP  the program: app.py, static/ (the page), native/, demo/.
LIB  lib/: the Python files (except app.py) and their data (airports.csv, icao_aircraft.json).
DATA what it writes: config.ini, city data, map tiles, missions, recordings, logs.

Run from source (Linux, or Windows with Python), both are this folder, as always.
The Windows installer puts the program in Program Files, which cannot be written to,
so there DATA is %LOCALAPPDATA%\\uavmap. The UAVMAP_DATA environment variable overrides it.
"""
import os
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)          # running from the installed .exe
WINDOWS = os.name == "nt"
APP = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
LIB = APP / "lib"


def _data():
    env = os.environ.get("UAVMAP_DATA")
    if env:
        return Path(env).expanduser()
    if FROZEN:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
        return Path(base) / "uavmap"
    return APP


DATA = _data()
DATA.mkdir(parents=True, exist_ok=True)
