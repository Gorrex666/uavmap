"""Waypoint editing for the map page (/api/mission_edit) and Save (/api/mission_export).

The page shows the waypoints the route check uses (analysis.parse_mission: WAYPOINT,
POSHOLD_TIME and LAND with a position) and sends edits by their number in that list.
Every edit is applied to the WHOLE mission with mission_io, so everything else in the
file (RTH, JUMP, parameters, flags, home, comments) stays as it was.
"""
import math
import re

import analysis
import mission_io as mio

# types the popup offers (current INAV has no POSHOLD_UNLIM in missions)
SETTABLE = ("WAYPOINT", "POSHOLD_TIME", "LAND")


def _geo(text, m, mission=1):
    """The mission_io items the route check shows, in the same order as analysis.parse_mission
    (of one mission of the file: mission 1 is the first)."""
    tags = analysis.mission_items(text)
    its = mio.items(m)
    if len(tags) != len(its):
        raise mio.MissionError("could not match the waypoints of this file")
    out = []
    for (n, tag), it in zip(tags, its):
        if n != mission:
            continue
        a = analysis.attr_text(tag, "action")
        if a is not None and not re.fullmatch("WAYPOINT|POSHOLD_TIME|LAND|[138]", a.strip(), re.I):
            continue
        lat, lon, alt = (analysis.attr(tag, n) for n in ("lat", "lon", "alt"))
        if (all(map(math.isfinite, (lat, lon, alt))) and abs(lat) <= 90
                and abs(lon) <= 180 and (lat or lon)):
            out.append(it)
    return out


def _pos(m, item):
    return next(k for k, x in enumerate(mio.items(m)) if x is item)


def _number(v, name, lo, hi):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise mio.MissionError(f"{name} is not a number")
    if not (math.isfinite(f) and lo <= f <= hi):
        raise mio.MissionError(f"{name} out of range")
    return f


def edit(body):
    """{mission, op: move|alt|set|delete|insert|add, index, where, lat, lon, alt,
    type, speed (m/s, empty = default), hold (s)} -> {mission, wps}"""
    text = body["mission"]
    mission = body.get("mission_no") or 1
    if isinstance(mission, bool) or not isinstance(mission, int) or mission < 1:
        raise mio.MissionError("mission_no must be 1 or more")
    m = mio.parse(text)
    geo = _geo(text, m, mission)
    if not geo:
        raise mio.MissionError(f"this file has no mission {mission}")
    op = body.get("op")

    def target():
        i = body.get("index")
        if not isinstance(i, int) or not 0 <= i < len(geo):
            raise mio.MissionError("no such waypoint")
        return geo[i]

    if op == "move":
        t = target()
        t["lat"] = _number(body.get("lat"), "latitude", -90, 90)
        t["lon"] = _number(body.get("lon"), "longitude", -180, 180)
    elif op == "alt":
        target()["alt"] = int(round(_number(body.get("alt"), "altitude", -1000, 20000)))
    elif op == "delete":
        if len(geo) <= 2:
            raise mio.MissionError("a mission needs at least 2 waypoints")
        t = target()
        k = next(k for k, n in enumerate(m["nodes"]) if n is t)
        above = []                            # comments right above it were about it ("<!-- WP2: ... -->")
        while k - len(above) > 0 and m["nodes"][k - len(above) - 1]["kind"] == "comment":
            above.append(m["nodes"][k - len(above) - 1])
        mio.delete_item(m, _pos(m, t))
        m["nodes"] = [n for n in m["nodes"] if not any(n is c for c in above)]
    elif op == "set":                       # type, speed and loiter time of one waypoint
        t = target()
        typ = body.get("type") or t["action"]
        if typ not in SETTABLE:
            raise mio.MissionError("type must be " + ", ".join(SETTABLE))
        sp = body.get("speed")
        speed = 0 if sp in (None, "") else int(round(_number(sp, "speed", 0, 300) * 100))   # cm/s
        if 0 < speed < 50:
            raise mio.MissionError("INAV ignores speeds under 0.5 m/s: leave it empty for the default speed")
        old_type = t["action"]
        if typ == "POSHOLD_TIME":            # P1 = loiter time (s), P2 = speed
            hold = body.get("hold")
            secs = t["p1"] if old_type == "POSHOLD_TIME" else 30
            if hold not in (None, ""):
                secs = int(round(_number(hold, "loiter time", 1, 32767)))
            t["p1"], t["p2"] = secs, speed
        elif typ == "LAND":                  # P1 = speed, P2 = landing ground height (kept)
            t["p1"], t["p2"] = speed, t["p2"] if old_type == "LAND" else 0
        else:                                # WAYPOINT: P1 = speed
            t["p1"], t["p2"] = speed, 0
        t["action"] = typ                    # P3 (altitude mode, user bits) unchanged
    elif op == "insert":                    # a new waypoint just before or after one
        t = target()
        where = body.get("where")
        if where not in ("before", "after"):
            raise mio.MissionError("insert where: before or after")
        new = mio.new_item("WAYPOINT", _number(body.get("lat"), "latitude", -90, 90),
                           _number(body.get("lon"), "longitude", -180, 180), t["alt"])
        new["p3"] = t["p3"] & 1              # same altitude and altitude mode as the selected one
        if where == "before":
            mio.insert_item(m, _pos(m, t), new)
        elif t["flag"] == mio.FLAG_LAST:     # after the end of its mission: the new one ends it
            t["flag"], new["flag"] = 0, mio.FLAG_LAST
            m["nodes"].insert(next(k for k, n in enumerate(m["nodes"]) if n is t) + 1, new)
        else:
            mio.insert_item(m, _pos(m, t) + 1, new)
    elif op == "add":                       # a new waypoint after the last one
        last = geo[-1]
        new = mio.new_item("WAYPOINT", _number(body.get("lat"), "latitude", -90, 90),
                           _number(body.get("lon"), "longitude", -180, 180), last["alt"])
        new["p3"] = last["p3"] & 1           # same altitude mode as the waypoint before it
        if last["flag"] == mio.FLAG_LAST:    # it was the end of its mission: the new one is now
            last["flag"], new["flag"] = 0, mio.FLAG_LAST
            m["nodes"].insert(next(k for k, n in enumerate(m["nodes"]) if n is last) + 1, new)
        else:
            mio.insert_item(m, _pos(m, last) + 1, new)
    else:
        raise mio.MissionError(f"unknown edit {op!r}")
    out = mio.to_xml(m, "keep", stamp=False)
    return {"mission": out, "wps": analysis.parse_mission(out, mission)}


def export(body, mode):
    """{mission, home_ground, home:{lat,lon,src}} -> {mission, mode, problems}"""
    m = mio.parse(body["mission"])
    h = body.get("home")
    if isinstance(h, dict) and h.get("src") != "WP1":
        mio.set_home(m, _number(h.get("lat"), "home latitude", -90, 90),
                     _number(h.get("lon"), "home longitude", -180, 180))
    hg = body.get("home_ground")
    hg = None if hg is None else _number(hg, "home ground height", -1000, 10000)
    return {"mission": mio.to_xml(m, mode, hg), "mode": mode, "problems": mio.check(m)}
