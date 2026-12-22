"""INAV / mwp mission files (.mission, "MW-XML"): read, edit helpers, write.

Same format as INAV Configurator and mwp. Unlike analysis.parse_mission (which keeps
only what the route check needs), this keeps EVERYTHING in the file, so loading a
mission and saving it again gives the same mission: every waypoint type
(RTH, JUMP, SET_POI ...), parameters 1-3, flags (165 = last WP, 72 = fly-by home),
multi-mission segments, <mwp>/<meta> map data, <fwapproach> and comments.

Format notes (INAV docs, MSP Navigation Messages + wp_mission_schema):
- lat/lon decimal degrees (INAV stores them as int * 1e7, so 7 decimals are exact)
- alt whole metres; parameter3 bit 0 = altitude mode: 0 relative to home, 1 AMSL (INAV 3.0+).
  Bit 0 is only used by WAYPOINT, POSHOLD_TIME and LAND; bits 1-4 are user actions (kept).
- LAND parameter2 = ground elevation (m): AMSL in absolute mode, relative to home otherwise.
- flag 165 ends a mission (and each segment of a multi-mission file).
- JUMP parameter1 = target WP number (in a multi-mission file: within its segment).

Command line (writes a new file, never changes the input):
  python3 mission_io.py IN.mission [-o OUT.mission] [--mode asl|relative|keep] [--home-ground M]
Default mode: config.ini [waypoints] altitude_mode (asl if not set).
"""
import copy
import datetime
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import quoteattr

import config_file
from paths import DATA

ACTIONS = {"UNASSIGNED": 0, "WAYPOINT": 1, "POSHOLD_UNLIM": 2, "POSHOLD_TIME": 3, "RTH": 4,
           "SET_POI": 5, "JUMP": 6, "SET_HEAD": 7, "LAND": 8}
ACTION_NAMES = {v: k for k, v in ACTIONS.items()}
ALT_MODE_ACTIONS = {"WAYPOINT", "POSHOLD_TIME", "LAND"}        # parameter3 bit 0 applies
POSITION_ACTIONS = ALT_MODE_ACTIONS | {"POSHOLD_UNLIM", "SET_POI"}
FLAG_LAST = 165
FLAG_FLYBY_HOME = 72
MODES = ("asl", "relative", "keep")
DEFAULT_VERSION = "2.3-pre8"     # what INAV Configurator writes; old ez-gui needs exactly this


class MissionError(ValueError):
    pass


# ---------------------------------------------------------------- reading
def _num(v, name, integer=False):
    try:
        f = float(str(v).strip())
    except (TypeError, ValueError):
        raise MissionError(f"{name} is not a number: {v!r}")
    if not math.isfinite(f):
        raise MissionError(f"{name} is not a number: {v!r}")
    if integer:
        return int(round(f))
    return f


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def parse(text):
    """Mission file text -> mission dict:
    {"version": str|None, "nodes": [node, ...]} where a node is
      {"kind": "item", "action", "lat", "lon", "alt", "p1", "p2", "p3", "flag"}
      {"kind": "meta", "tag": "mwp"|"meta", "attrs": {...}, "inner": "<details>...</details>"}
      {"kind": "comment", "text": ...}
      {"kind": "raw", "xml": ...}           (e.g. <fwapproach>, kept as written)
    """
    if isinstance(text, str):
        text = text.lstrip("\ufeff \t\r\n")   # XML allows nothing before <?xml ...?>: a blank line is harmless
    raw = text if isinstance(text, bytes) else text.encode("utf-8")
    if re.search(rb"<!(DOCTYPE|ENTITY)", raw, re.I):
        raise MissionError("mission files must not contain DOCTYPE/ENTITY declarations")
    if not isinstance(text, bytes) and re.match(r"\s*<\?xml[^>]*encoding", text):
        raw = re.sub(rb'encoding\s*=\s*["\'][^"\']*["\']', b'encoding="utf-8"', raw, count=1)
    try:
        parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
        root = ET.fromstring(raw, parser=parser)
    except ET.ParseError as e:
        raise MissionError(f"not a valid mission file (XML error: {e})")
    if _local(root.tag) != "mission":
        raise MissionError("not a mission file (no <mission> element)")
    m = {"version": None, "nodes": [], "attrs": dict(root.attrib)}
    for el in root:
        if el.tag is ET.Comment:
            m["nodes"].append({"kind": "comment", "text": el.text or ""})
            continue
        tag = _local(el.tag)
        a = {k.lower(): v for k, v in el.attrib.items()}
        if tag == "version":
            m["version"] = a.get("value", "")
        elif tag == "missionitem":
            act = str(a.get("action", "")).strip().upper()
            if act.isdigit():
                act = ACTION_NAMES.get(int(act), act)
            if act not in ACTIONS:
                raise MissionError(f"waypoint {a.get('no', '?')}: unknown action {a.get('action')!r}")
            no = a.get("no", "?")
            known = {"no", "action", "lat", "lon", "alt", "parameter1", "parameter2", "parameter3", "flag"}
            m["nodes"].append({
                "extra": {k: v for k, v in el.attrib.items() if k.lower() not in known},
                "inner": "".join(ET.tostring(c, encoding="unicode") for c in el),
                "kind": "item", "action": act,
                "lat": _num(a.get("lat", 0), f"WP {no} lat"),
                "lon": _num(a.get("lon", 0), f"WP {no} lon"),
                "alt": _num(a.get("alt", 0), f"WP {no} alt", integer=True),
                "p1": _num(a.get("parameter1", 0), f"WP {no} parameter1", integer=True),
                "p2": _num(a.get("parameter2", 0), f"WP {no} parameter2", integer=True),
                "p3": _num(a.get("parameter3", 0), f"WP {no} parameter3", integer=True),
                "flag": _num(a.get("flag", 0), f"WP {no} flag", integer=True),
                "no": _num(no, f"WP {no} number", integer=True) if no != "?" else None})
        elif tag in ("mwp", "meta"):
            inner = "".join(ET.tostring(c, encoding="unicode") for c in el)
            m["nodes"].append({"kind": "meta", "tag": tag, "attrs": dict(el.attrib), "inner": inner})
        else:
            m["nodes"].append({"kind": "raw", "xml": ET.tostring(el, encoding="unicode").strip()})
    if not items(m):
        raise MissionError("the file has no waypoints")
    m["numbering"] = _numbering_style(m)
    for n in m["nodes"]:
        n.pop("no", None)
    return m


def load(path):
    return parse(Path(path).read_bytes())


def _numbering_style(m):
    """'reset' if every segment of a multi-mission file starts again at 1, else 'sequential'."""
    segs = segments(m)
    if len(segs) > 1 and all(seg and seg[0].get("no") == 1 for seg in segs):
        return "reset"
    return "sequential"


# ---------------------------------------------------------------- looking at a mission
def items(m):
    return [n for n in m["nodes"] if n["kind"] == "item"]


def segments(m):
    """Waypoints split into missions at flag 165 (one list for a normal file)."""
    segs, cur = [], []
    for it in items(m):
        cur.append(it)
        if it["flag"] == FLAG_LAST:
            segs.append(cur)
            cur = []
    if cur:
        segs.append(cur)
    return segs


def selected(m, mission=1):
    segs = segments(m)
    if type(mission) is not int or not 1 <= mission <= len(segs):
        count = len(segs)
        raise MissionError(f"This file holds {count} mission{'s' if count > 1 else ''}: there is no mission {mission}")
    return segs[mission - 1]


def flies_home(it):
    """INAV flies this waypoint to home, whatever position the file holds for it: the fly-by-home
    flag (72), or no position (0, 0). INAV navigation.c, mapWaypointToLocalPosition()."""
    return it["action"] in ALT_MODE_ACTIONS and (
        it["flag"] == FLAG_FLYBY_HOME or (round(it["lat"], 7) == 0 and round(it["lon"], 7) == 0))


def geographic(seg):
    """Editable waypoints in file order, shared by analysis and the editor."""
    geo = []
    for i, it in enumerate(seg, 1):
        if it["action"] not in ALT_MODE_ACTIONS:
            continue
        if not flies_home(it) and not (abs(it["lat"]) <= 90 and abs(it["lon"]) <= 180):
            raise MissionError(f"WP {i}: position out of range. Route not checked.")
        geo.append(it)
    return geo


def make_last(it):
    """This waypoint ends its mission (flag 165). A waypoint has one flag: a fly-by-home one (72)
    keeps its meaning with the position 0, 0, which INAV also flies to home."""
    if it["flag"] == FLAG_FLYBY_HOME and it["action"] in ALT_MODE_ACTIONS:
        it["lat"] = it["lon"] = 0.0
    it["flag"] = FLAG_LAST


def _segment_of(m, index):
    """(segment list, position 1-based inside it) of items(m)[index]."""
    target = items(m)[index]
    for seg in segments(m):
        for pos, it in enumerate(seg, 1):
            if it is target:
                return seg, pos
    raise IndexError(index)


def home(m):
    """Planned home (lat, lon) from the first <mwp>/<meta> with home-x/home-y, else None."""
    for n in m["nodes"]:
        if n["kind"] == "meta":
            try:
                lat, lon = float(n["attrs"].get("home-y", "")), float(n["attrs"].get("home-x", ""))
            except ValueError:
                continue
            if (lat or lon) and abs(lat) <= 90 and abs(lon) <= 180:
                return lat, lon
    return None


def set_home(m, lat, lon):
    """Store the planned home in the first <mwp>/<meta> (created if missing)."""
    for n in m["nodes"]:
        if n["kind"] == "meta":
            break
    else:
        n = {"kind": "meta", "tag": "mwp", "attrs": {"generator": "uavmap"}, "inner": ""}
        m["nodes"].insert(0, n)
    n["attrs"]["home-y"] = f"{lat:.7f}"
    n["attrs"]["home-x"] = f"{lon:.7f}"
    n["attrs"].setdefault("cy", f"{lat:.7f}")
    n["attrs"].setdefault("cx", f"{lon:.7f}")


def new_item(action, lat=0.0, lon=0.0, alt_asl=0, p1=0, p2=0):
    """A new waypoint, altitude above sea level (parameter3 = 1)."""
    action = action.upper()
    if action not in ACTIONS:
        raise MissionError(f"unknown action {action!r}")
    return {"kind": "item", "action": action, "lat": float(lat), "lon": float(lon),
            "alt": int(round(alt_asl)), "p1": int(p1), "p2": int(p2),
            "p3": 1 if action in ALT_MODE_ACTIONS else 0, "flag": 0}


def alt_asl(item, home_ground):
    """Altitude above sea level of a waypoint (home_ground = ground height at home, m ASL)."""
    if item["action"] not in ALT_MODE_ACTIONS or item["p3"] & 1:
        return item["alt"]
    if home_ground is None:
        raise MissionError("altitude is relative to home: the home ground height is needed")
    return item["alt"] + home_ground


def set_alt_asl(item, asl, home_ground):
    """Change a waypoint's altitude, given in m ASL, keeping its altitude mode."""
    if item["action"] in ALT_MODE_ACTIONS and not item["p3"] & 1:
        if home_ground is None:
            raise MissionError("altitude is relative to home: the home ground height is needed")
        item["alt"] = int(round(asl - home_ground))
    else:
        item["alt"] = int(round(asl))


# ---------------------------------------------------------------- editing helpers
def _node_index(m, node):
    """Position of this very node in m["nodes"]. Not list.index(): that compares contents, and two
    waypoints can be alike (a loop ending where it started): the edit then hit the first one."""
    return next(k for k, n in enumerate(m["nodes"]) if n is node)


def insert_item(m, index, item):
    """Insert before items(m)[index] (index == len(items) appends at the end).
    Keeps JUMP targets and the 165 'last' flag right."""
    its = items(m)
    if not 0 <= index <= len(its):
        raise IndexError(index)
    item = dict(item, kind="item")
    item["flag"] = 0 if item.get("flag") == FLAG_LAST else item.get("flag", 0)
    if not its:
        item["flag"] = FLAG_LAST
        m["nodes"].append(item)
        return item
    if index == len(its):                    # append to the last segment
        seg, pos = _segment_of(m, index - 1)
        pos += 1
        prev = its[index - 1]
        if prev["flag"] == FLAG_LAST:
            prev["flag"], item["flag"] = 0, FLAG_LAST
        node_at = _node_index(m, prev) + 1
    else:
        seg, pos = _segment_of(m, index)
        node_at = _node_index(m, its[index])
    for it in seg:
        if it["action"] == "JUMP" and it["p1"] >= pos:
            it["p1"] += 1
    m["nodes"].insert(node_at, item)
    return item


def delete_item(m, index):
    """Delete items(m)[index]. Refuses if a JUMP targets it. Keeps JUMP targets and flags right."""
    its = items(m)
    seg, pos = _segment_of(m, index)
    for it in seg:
        if it["action"] == "JUMP" and it is not its[index] and it["p1"] == pos:
            raise MissionError(f"a JUMP goes to this waypoint ({pos}): change or delete the JUMP first")
    gone = its[index]
    if gone["flag"] == FLAG_LAST and len(seg) > 1:
        make_last(seg[pos - 2])                   # the one before becomes the last
    for it in seg:
        if it["action"] == "JUMP" and it["p1"] > pos:
            it["p1"] -= 1
    del m["nodes"][_node_index(m, gone)]


def move_item(m, index, lat, lon):
    it = items(m)[index]
    it["lat"], it["lon"] = float(lat), float(lon)


# ---------------------------------------------------------------- checks
def check(m):
    """Problems that INAV or the configurator would reject, as short texts (empty = fine)."""
    out = []
    for s, seg in enumerate(segments(m), 1):
        tag = f"mission {s}, " if len(segments(m)) > 1 else ""
        for pos, it in enumerate(seg, 1):
            w = f"{tag}WP {pos}"
            if it["action"] in POSITION_ACTIONS and it["flag"] != FLAG_FLYBY_HOME:
                if not (abs(it["lat"]) <= 90 and abs(it["lon"]) <= 180):
                    out.append(f"{w}: position out of range")
                elif flies_home(it):
                    out.append(f"{w}: position 0, 0: INAV flies it to home")
                elif it["lat"] == 0 and it["lon"] == 0:
                    out.append(f"{w}: no position (0, 0)")
            if it["action"] == "POSHOLD_UNLIM":
                out.append(f"{w}: POSHOLD_UNLIM is not a mission waypoint in current INAV (use POSHOLD_TIME)")
            if it["action"] == "POSHOLD_TIME" and it["p1"] <= 0:
                out.append(f"{w}: hold time (parameter1) must be more than 0 s")
            if it["action"] == "JUMP":
                if pos == 1:
                    out.append(f"{w}: a mission cannot start with JUMP")
                elif not 1 <= it["p1"] <= len(seg) or it["p1"] == pos:
                    out.append(f"{w}: JUMP target {it['p1']} does not exist")
                elif seg[it["p1"] - 1]["action"] not in POSITION_ACTIONS:
                    out.append(f"{w}: JUMP target {it['p1']} is not a waypoint with a position")
                if it["p2"] < -1:
                    out.append(f"{w}: JUMP repeat count must be -1 (forever) or more")
            if not -2 ** 31 <= it["alt"] * 100 < 2 ** 31:
                out.append(f"{w}: altitude out of range")
    if not items(m):
        out.append("no waypoints")
    return out


# ---------------------------------------------------------------- altitude mode
def convert_altitudes(m, mode, home_ground=None):
    """Copy of the mission with altitudes in the chosen mode:
    'asl' (parameter3 bit 0 = 1), 'relative' (bit 0 = 0) or 'keep' (no change).
    home_ground = ground height at home in m ASL; needed only when a waypoint changes mode."""
    if mode not in MODES:
        raise MissionError(f"altitude mode must be one of {', '.join(MODES)}, not {mode!r}")
    m = copy.deepcopy(m)
    if mode == "keep":
        return m
    want_abs = mode == "asl"
    for it in items(m):
        if it["action"] not in ALT_MODE_ACTIONS or bool(it["p3"] & 1) == want_abs:
            continue
        if home_ground is None:
            raise MissionError("changing the altitude mode needs the ground height at home (m ASL)")
        shift = home_ground if want_abs else -home_ground
        it["alt"] = int(round(it["alt"] + shift))
        if it["action"] == "LAND" and it["p2"] != 0:     # landing ground elevation follows the mode
            it["p2"] = int(round(it["p2"] + shift))
        it["p3"] = (it["p3"] | 1) if want_abs else (it["p3"] & ~1)
    return m


# ---------------------------------------------------------------- writing
def _fmt_deg(v):
    return f"{v:.7f}"


def _attrs(attrs):
    # ElementTree also writes namespace declarations for namespaced extension attributes.
    if not attrs:
        return ""
    return ET.tostring(ET.Element("x", attrs), encoding="unicode")[2:-3]


def to_xml(m, mode="keep", home_ground=None, stamp=True):
    """Mission -> file text that INAV Configurator and mwp open."""
    m = convert_altitudes(m, mode, home_ground)
    its = items(m)
    if not its:
        raise MissionError("no waypoints to save")
    if its[-1]["flag"] != FLAG_LAST:
        make_last(its[-1])
    reset = m.get("numbering") == "reset" and len(segments(m)) > 1
    out = ['<?xml version="1.0" encoding="utf-8"?>', f"<mission{_attrs(m.get('attrs'))}>",
           f"  <version value={quoteattr(m.get('version') or DEFAULT_VERSION)}></version>"]
    no = 0
    stamped = False
    for n in m["nodes"]:
        k = n["kind"]
        if k == "comment":
            out.append(f"  <!--{n['text'].replace('--', '- -')}-->")
        elif k == "raw":
            out.append("  " + n["xml"])
        elif k == "meta":
            attrs = dict(n["attrs"])
            if stamp and not stamped:
                attrs["save-date"] = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")
                stamped = True
            a = _attrs(attrs)
            out.append(f"  <{n['tag']}{a}>{n['inner']}</{n['tag']}>")
        else:
            no += 1
            out.append(
                f'  <missionitem no="{no}" action="{n["action"]}" lat="{_fmt_deg(n["lat"])}"'
                f' lon="{_fmt_deg(n["lon"])}" alt="{int(n["alt"])}" parameter1="{int(n["p1"])}"'
                f' parameter2="{int(n["p2"])}" parameter3="{int(n["p3"])}" flag="{int(n["flag"])}"{_attrs(n.get("extra"))}>'
                f'{n.get("inner", "")}</missionitem>')
            if reset and n["flag"] == FLAG_LAST:
                no = 0
    out.append("</mission>")
    return "\n".join(out) + "\n"


def save(path, m, mode="keep", home_ground=None):
    """Write the file safely (a half-written file never replaces a good one)."""
    text = to_xml(m, mode, home_ground)
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


# ---------------------------------------------------------------- command line
def _config_mode():
    import configparser
    cp = configparser.ConfigParser(interpolation=None)
    try:
        if (DATA / "config.ini").exists():
            cp.read_string(config_file.read_text(DATA / "config.ini", "replace"))
        mode = cp.get("waypoints", "altitude_mode", fallback="asl").strip().lower()
    except (configparser.Error, OSError):
        mode = "asl"
    return mode if mode in MODES else "asl"


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Re-write an INAV mission file (altitude mode, checks).")
    ap.add_argument("mission")
    ap.add_argument("-o", "--out", help="output file (default: <name>_export.mission next to the input)")
    ap.add_argument("--mode", choices=MODES, help="altitude mode (default: config.ini, else asl)")
    ap.add_argument("--home-ground", type=float,
                    help="ground height at home in m ASL (needed when the altitude mode changes)")
    a = ap.parse_args(argv)
    mode = a.mode or _config_mode()
    src = Path(a.mission)
    out = Path(a.out) if a.out else src.with_name(src.stem + "_export.mission")
    if out.resolve() == src.resolve():
        sys.exit("refusing to overwrite the input file; choose another -o name")
    try:
        m = load(src)
        save(out, m, mode, a.home_ground)
    except (OSError, MissionError) as e:
        sys.exit(f"error: {e}")
    its = items(m)
    print(f"{src.name}: {len(its)} waypoints in {len(segments(m))} mission(s), home {home(m) or 'not set'}")
    for p in check(m):
        print("  check:", p)
    print(f"written {out} (altitude mode: {mode})")


if __name__ == "__main__":
    main()
