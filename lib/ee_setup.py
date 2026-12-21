#!/usr/bin/env python3
"""Earth Engine: which Google Cloud project to use, and a check that it works.

Every user needs a Cloud project of their own, registered for Earth Engine
(see manuals/EARTH_ENGINE.md). The project ID goes in config.ini:

  [earthengine]
  project = my-project-123456

Save the file: the running app uses the new ID for the next new mission (no restart).
Only for special cases, these win over config.ini: --project (app.py), then the
UAVMAP_PROJECT environment variable. Older installs kept it in project_id.txt: it is
moved to config.ini by itself.

  python3 ee_setup.py                  show the project and check every dataset the app uses
  python3 ee_setup.py --at LAT LON     ...and test the data at your flying area
  python3 ee_setup.py --set ID         save the project ID in config.ini
  python3 ee_setup.py --ask            ask for the project ID if none is set, then save it

Exit codes (used by packaging/linux/1install.sh): 0 OK, 2 no project ID, 3 not signed in,
4 project not usable (permission, registration, API), 5 some dataset failed,
6 no internet.
"""
import argparse
import os
import re
import socket
import sys
import threading

import config_file
from paths import DATA

CONFIG_FILE = DATA / "config.ini"
OLD_FILE = DATA / "project_id.txt"

# config.ini section (also part of radio_feed.CONFIG_TEXT, the file made at the first start)
SECTION_TEXT = """# ===================================================================== EARTH ENGINE
[earthengine]
# Your Google Cloud project ID, registered for Earth Engine. Needed to analyze NEW
# missions (building and ground heights); saved missions work without it.
# Use the project ID (like ee-yourname or my-project-123456), not its display name.
# How to get one: manuals/EARTH_ENGINE.md. Each user needs their own.
# Save the file: the next new mission uses it, no restart needed.
project = {project}
"""

# example values from docs and tutorials: never a real project
PLACEHOLDERS = {"your-cloud-project-id", "your_cloud_project", "your-cloud-project",
                "your-project-id", "your-project-id-here", "your-project", "my-project-123",
                "my-project-id", "project-id", "ee-yourname"}
# Cloud project IDs: 6-30 characters, lowercase letters, digits and hyphens, starting with
# a letter. Very old projects can have a domain prefix (example.com:my-project).
ID_RE = re.compile(r"^(?:[a-z][a-z0-9.-]*[a-z0-9]:)?[a-z][a-z0-9-]{4,28}[a-z0-9]$")

# Every Earth Engine dataset the app reads (analysis.layers, outlines.py; "table" = shapes, not pictures)
DATASETS = [
    ("Open Buildings 2.5D (building heights)", "GOOGLE/Research/open-buildings-temporal/v1", "always"),
    ("Copernicus DEM GLO-30 (roofs, ground)", "COPERNICUS/DEM/GLO30_2024_1", "always"),
    ("FABDEM (bare ground, default)", "projects/sat-io/open-datasets/FABDEM", "--ground fabdem"),
    ("Open Buildings v3 (outlines, map only)", "GOOGLE/Research/open-buildings/v3/polygons", "table"),
]
TEST_POINT = (-34.6037, -58.3816)   # Buenos Aires, Obelisco


def section(p=""):
    """The config.ini [earthengine] section with project p."""
    return SECTION_TEXT.format(project=p).replace("project = \n", "project =\n")


class Problem(Exception):
    """Earth Engine can't be used; the message says what to do. code = exit code."""
    def __init__(self, msg, code=4):
        super().__init__(msg)
        self.code = code


def is_placeholder(p):
    p = (p or "").strip().lower()
    return p in PLACEHOLDERS or p.startswith(("your-", "your_", "<"))


def check_id(p):
    """Raise Problem if p can't be a Cloud project ID."""
    if is_placeholder(p):
        raise Problem(f"The project ID is still the example value '{p}'. Put your own project ID "
                      "in config.ini, [earthengine] project (manuals/EARTH_ENGINE.md).", 2)
    if not ID_RE.match(p):
        hint = (" It has capital letters or spaces: that looks like the project NAME. Use the "
                "project ID (Cloud console, project picker, ID column).") if re.search(r"[A-Z ]", p) else ""
        raise Problem(f"'{p}' is not a valid Cloud project ID.{hint}", 2)


def _clean(v):
    v = (v or "").strip()
    v = re.split(r"\s[#;]", v, maxsplit=1)[0].strip()   # allow "project = abc  # mine"
    return v.strip("\"'")


def from_config():
    """[earthengine] project in config.ini, or '' if not there."""
    import configparser
    try:
        cp = configparser.ConfigParser(interpolation=None)
        cp.read_string(CONFIG_FILE.read_text(encoding="utf-8", errors="surrogateescape"))
        return _clean(cp.get("earthengine", "project", fallback=""))
    except (OSError, configparser.Error):
        return ""


def from_old_file():
    try:
        return _clean((OLD_FILE.read_text().splitlines() or [""])[0])
    except OSError:
        return ""


def project(cli=None):
    """(project ID or None, where it came from)."""
    for value, where in ((cli, "--project"), (os.environ.get("UAVMAP_PROJECT"), "UAVMAP_PROJECT"),
                         (from_config(), "config.ini"), (from_old_file(), "project_id.txt")):
        if _clean(value):
            return _clean(value), where
    return None, None


@config_file.synchronized
def save(p):
    """Write the project ID into config.ini ([earthengine] project), keeping the rest of the file."""
    p = _clean(p)
    if p:
        check_id(p)
    if not CONFIG_FILE.exists():
        import radio_feed   # the full default file, with this section in it
        CONFIG_FILE.write_text(radio_feed.CONFIG_TEXT, encoding="utf-8", errors="surrogateescape")
    text = CONFIG_FILE.read_text(encoding="utf-8", errors="surrogateescape")
    lines = text.splitlines(keepends=True)
    start = next((i for i, l in enumerate(lines) if l.strip().lower() == "[earthengine]"), None)
    if start is None:   # older config.ini: add the section at the end
        text = text.rstrip("\n") + "\n\n\n" + section(p)
    else:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
        at = next((i for i in range(start + 1, end) if re.match(r"\s*project\s*[=:]", lines[i])), None)
        if at is None:
            lines.insert(start + 1, f"project = {p}".rstrip() + "\n")
        else:
            lines[at] = f"project = {p}".rstrip() + "\n"
        text = "".join(lines)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8", errors="surrogateescape")
    tmp.replace(CONFIG_FILE)
    return CONFIG_FILE


def explain(e, p=None):
    """A plain message for an Earth Engine error."""
    if isinstance(e, Problem):
        return str(e)
    m = str(e)
    low = m.lower()
    proj = f"project {p}" if p else "the project"
    if any(k in low for k in ("please authorize access", "authenticate", "no credentials",
                              "default credentials", "credentials were not found", "refresh token",
                              "invalid_grant", "reauth")):
        return ("Not signed in to Earth Engine (or the sign-in expired). Run: "
                ".venv/bin/earthengine authenticate   (Windows: Start menu, 'uavmap - Earth Engine sign-in').")
    if ("serviceusage" in low or "required permission to use project" in low
            or "user_project_denied" in low):
        return (f"Your Google account can't use {proj}. Check the project ID in config.ini "
                "(the ID, not the name). Sign in with the account that owns the project "
                "(.venv/bin/earthengine authenticate --force), or ask the owner to give your "
                "account the 'Service Usage Consumer' role (IAM & Admin > IAM).")
    if ("not registered" in low or "not signed up" in low or "register" in low
            and "earth engine" in low):
        return (f"{proj.capitalize()} is not registered for Earth Engine. Register it at "
                "https://code.earthengine.google.com/register")
    if ("has not been used in project" in low or "service_disabled" in low
            or ("api" in low and "disabled" in low)):
        return (f"The Earth Engine API is off in {proj}. Turn it on: Cloud console > APIs & Services "
                "> Library > 'Google Earth Engine API' > Enable (wait a minute, then try again).")
    if "daily_eecu" in low or ("quota" in low and ("per day" in low or "daily" in low)):
        return (f"{proj.capitalize()} has used up its daily Earth Engine limit. It resets tomorrow, or raise "
                "it: Cloud console > Quotas & System Limits > 'Earth Engine compute time (EECU-time) per day'. "
                "Downloaded areas and saved missions still work.")
    if "computation timed out" in low or "too many concurrent" in low or "quota" in low:
        return (f"Earth Engine was too busy or the request too big ({m[:120]}). Try again, "
                "or choose a lower precision.")
    if any(k in low for k in ("unable to find the server", "name or service not known",
                              "temporary failure in name resolution", "connection", "timed out",
                              "network is unreachable", "max retries")):
        return "No internet connection to Earth Engine. Saved missions still work."
    if "permission" in low or "403" in low:
        return (f"Earth Engine refused access ({m[:160]}). Check the project ID in config.ini and that "
                "your account can use that project.")
    return f"Earth Engine error: {m[:300]}"


def code_of(e):
    if isinstance(e, Problem):
        return e.code
    msg = explain(e)
    if msg.startswith("Not signed in"):
        return 3
    if msg.startswith("No internet"):
        return 6
    return 4


def prefer_ipv4():
    """Addresses: IPv4 first, then IPv6, in this program only (like 'precedence ::ffff:0:0/96 100'
    in /etc/gai.conf). Google's libraries try the first address and wait, with no time limit: with a
    broken IPv6 route Earth Engine never answered and uavmap hung at start (Dec 2026). A name with
    IPv6 only still works. Called more than once: patches once."""
    if getattr(socket.getaddrinfo, "ipv4_first", False):
        return
    plain = socket.getaddrinfo

    def getaddrinfo(*a, **k):
        found = plain(*a, **k)
        return sorted(found, key=lambda r: r[0] == socket.AF_INET6)   # stable: keeps the order inside each

    getaddrinfo.ipv4_first = True
    socket.getaddrinfo = getaddrinfo


INIT_TIMEOUT_S = 20   # longer than a normal start of Earth Engine (1-5 s), short enough to wait for
NO_ANSWER = ("Earth Engine did not answer in {s} s (no internet, or a network problem). "
             "uavmap starts anyway: saved missions and downloaded areas work. "
             "The next new check tries again.")
_waiting = None   # an Initialize that did not answer in time and may still be running


def init(p, test=True, timeout=INIT_TIMEOUT_S):
    """Start Earth Engine with project p (None: let Earth Engine pick its default).
    test: also make one small request (Initialize alone may not reach the server).
    Gives up after timeout seconds: Google's libraries can wait forever for a network that does not
    answer. Raises Problem with a plain message."""
    global _waiting
    if p:
        check_id(p)
    prefer_ipv4()
    if _waiting is not None:   # the last one still hangs: wait for it, never start a second
        _waiting.join(timeout)
        if _waiting.is_alive():
            raise Problem(NO_ANSWER.format(s=timeout), 6)
        _waiting = None
    out = {}

    def run():
        try:
            import ee
            ee.Initialize(project=p)
            if test:
                ee.Number(1).getInfo()
        except Exception as e:
            out["error"] = e

    t = threading.Thread(target=run, name="Earth Engine start", daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        _waiting = t
        raise Problem(NO_ANSWER.format(s=timeout), 6)
    if "error" in out:
        e = out["error"]
        raise Problem(explain(e, p), code_of(e)) from e


def check(p, at=TEST_POINT, out=print):
    """Initialize, then read every dataset the app uses. Returns an exit code."""
    out(f"Project: {p}" if p else "Project: none set (Earth Engine's own default)")
    try:
        init(p)
    except Problem as e:
        out("FAILED: " + str(e))
        return e.code
    out("Sign-in and project: OK")
    import ee
    failed = 0
    for name, asset, when in DATASETS:
        try:
            kind = ee.FeatureCollection if when == "table" else ee.ImageCollection
            n = kind(asset).limit(1).size().getInfo()
            out(f"  OK      {name}" + ("" if n else " (empty?)"))
        except Exception as e:
            failed += 1
            out(f"  FAILED  {name} [{asset}]: {explain(e, p)}")
    lat, lon = at
    try:
        import analysis
        roof, obstacle, ground = analysis.layers()
        pt = ee.Geometry.Point([lon, lat]).buffer(300)
        v = (obstacle.addBands(ground).addBands(roof)
             .reduceRegion(ee.Reducer.max(), pt, 30).getInfo())
        if v.get("ground") is None:
            out(f"  NOTE    no ground data at {lat}, {lon}")
        else:
            roofs = ("no Open Buildings here (outside its coverage, or open land)"
                     if v.get("roof") is None else f"tallest roof {v['roof']:.0f} m ASL")
            out(f"  OK      the app's query at {lat}, {lon}: ground {v['ground']:.0f} m, {roofs}")
    except Exception as e:
        failed += 1
        out(f"  FAILED  the app's query at {lat}, {lon}: {explain(e, p)}")
    if failed:
        out(f"{failed} check(s) failed: new missions may not be analyzed.")
        return 5
    out("Earth Engine is ready.")
    return 0


def has_section():
    try:
        return any(l.strip().lower() == "[earthengine]" for l in CONFIG_FILE.read_text(encoding="utf-8", errors="surrogateescape").splitlines())
    except OSError:
        return False


def move_old_file():
    """Older installs kept the ID in project_id.txt: put it in config.ini, the one place now.
    The old file is renamed to project_id.txt.bak, so changing config.ini is all it takes."""
    p = from_old_file()
    if not p or from_config():
        return
    try:
        save(p)
        OLD_FILE.replace(OLD_FILE.with_name("project_id.txt.bak"))
        print(f"Project ID {p} moved from project_id.txt to config.ini.")
    except (Problem, OSError) as e:
        print(e)


def ask(first_time_only=False):
    """Ask for the project ID on the terminal (if none is set) and save it. Returns it or None.
    first_time_only: don't ask again once config.ini has an [earthengine] section
    (the user may have skipped on purpose)."""
    move_old_file()
    p, where = project()
    if p and not is_placeholder(p):
        return p
    if first_time_only and has_section() and not p:
        return None
    if p:
        print(f"The project ID '{p}' (from {where}) is only an example value.")
    if not (sys.stdin and sys.stdin.isatty()):
        return None
    print("Earth Engine Cloud project ID, used to analyze new missions (buildings and ground).")
    print("How to get one: manuals/EARTH_ENGINE.md. Enter = skip (saved missions still work).")
    while True:
        p = _clean(input("Project ID: "))
        if not p:
            save("")   # empty line in config.ini: set it there later
            print(f"Skipped. Later: put it in {CONFIG_FILE}, [earthengine] project = YOUR-ID")
            return None
        try:
            f = save(p)
            print(f"Saved in {f}")
            return p
        except Problem as e:
            print(e)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", metavar="ID", help="save this project ID in config.ini")
    ap.add_argument("--ask", action="store_true", help="ask for the project ID if none is set")
    ap.add_argument("--at", nargs=2, type=float, metavar=("LAT", "LON"), default=TEST_POINT,
                    help="where to test the data (default: Buenos Aires)")
    ap.add_argument("--no-check", action="store_true", help="only save / ask, don't connect")
    a = ap.parse_args()
    if a.set is not None:
        try:
            print("Saved in", save(a.set))
        except Problem as e:
            print(e)
            return e.code
    elif a.ask:
        ask()
    if a.no_check:
        return 0
    move_old_file()
    p, where = project()
    if p and where:
        print(f"(project ID from {where})")
    if not p:
        print("No project ID set: put yours in config.ini, [earthengine] project "
              "(or run: .venv/bin/python lib/ee_setup.py --set YOUR-PROJECT-ID).")
        return 2
    return check(p, tuple(a.at))


if __name__ == "__main__":
    sys.exit(main())
