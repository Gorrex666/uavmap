"""config.ini layout: every setting the app uses, in order, with its default and its note.

The file the app writes has all settings first (no comments between them), then a README at the
end: a map of the file and a note on every setting. render() writes it; migrate() turns an older
config.ini into this layout once, keeping every value the user set and every line this version
does not know (kept at the end of its section, with its value as it was).
"""
import configparser
import textwrap

import adsb_feed

MARK = "# uavmap settings (layout 20)."

# (section, one-line summary for the map of the file, [group of (key, default, note), ...])
# A blank line separates the groups of a section.
SECTIONS = [
    ("earthengine", "Google Earth Engine project, needed to check new missions", [[
        ("project", "", "Your Google Cloud project ID, registered for Earth Engine. Needed to check NEW "
         "missions (building and ground heights); saved missions work without it. Use the project ID "
         "(like ee-yourname or my-project-123456), not its display name. How to get one: "
         "manuals/EARTH_ENGINE.md. Each user needs their own. The next new mission uses it, no restart."),
        ("inside_city", "local", "Where the route and the line of sight are inside the city building data: "
         "local = ground heights from the city ground file on this computer, no Earth Engine (fast, works "
         "offline; Open Buildings is not checked there). earthengine = ask Earth Engine everywhere "
         "(slower; Open Buildings as a backup). Outside the city data Earth Engine is always "
         "used. The next check uses it, no restart."),
    ]]),
    ("performance", "line of sight: on or off, where it is worked out, adaptive rays", [[
        ("line_of_sight", "yes", "yes = work out the line of sight from home along the route with every "
         "check (rays). no = route check only (buildings and ground along the route): faster; the page "
         "shows 'Line of sight: off' with a Calculate now button. The Line of sight box in the page's "
         "Route check section changes this. The next check uses it, no restart."),
        ("ray_device", "auto", "Where the rays are worked out. auto = the processor with the fast library (every "
         "installer has it; without it plain processor maths, numpy). cpu = numpy only. shapely = another "
         "method (slow; for comparison)."),
        ("threads", "0", "Processor threads for the line of sight (finding the buildings along the rays and "
         "the height profiles). 0 = one per processor core, up to 8. 1 = one at a time. 0-32."),
        ("ee_parallel", "4", "Earth Engine requests sent at the same time (line of sight outside the city "
         "data, and the route check, counted together). 1 = one at a time. When Earth Engine "
         "answers \"too many concurrent aggregations\" or \"too many requests\", the app halves this for a "
         "while and tries the request again (waits of 2 s up to 1 min), then splits big requests; it "
         "only fails if Earth Engine stays busy for about 2 minutes. 1-10."),
    ], [
        ("adaptive_rays", "yes", "yes = more rays where the view from home changes fast and buildings can "
         "reach the line (low, close, sideways flight), fewer where they cannot (high, far, straight away): "
         "the same precision with fewer rays. no = a ray every step along the whole route. "
         "manuals/ADAPTIVE_RAYS.md."),
        ("adaptive_vertical_m", "1", "Largest change of the line's height between two rays, where "
         "buildings can reach it, in metres. 0.5-5."),
        ("adaptive_max_gap_m", "100", "Never more than this many metres of route between two rays. 10-500."),
        ("adaptive_alt_margin_m", "50", "Rays are chosen for this many metres below the planned altitude, "
         "so the 'lost below' and 'weak below' lines stay right down to there (below it they are "
         "approximate). 0-200."),
    ]]),
    ("custom_preset", "the Custom calculation precision (last in the page's list)", [[
        ("full_km", "10", "Route length kept at full detail, in km. Longer routes get rays and samples "
         "further apart (the page says so). 1-100."),
        ("ray_step_m", "5", "One line-of-sight ray every this many metres along the route (plus one at every "
         "waypoint); with adaptive_rays, the largest sideways move of the line where buildings can reach "
         "it. Smaller = finer and slower. Above 5 the page marks the result 'below 5 m'. 1-100."),
        ("bin_m", "5", "Step along every ray, in metres: how precisely an obstacle is placed between home "
         "and the aircraft. 1-100."),
        ("route_step_m", "5", "Route check: one sample every this many metres (alerts and the graph). 1-100."),
        ("half_width_m", "15", "Half width of the strip checked around each ray, in metres. A safety width, "
         "not a precision setting: smaller can miss buildings beside the line. 1-50."),
        ("ee_pixel_m", "2", "Earth Engine pixel size in metres (outside the city data, or everywhere with "
         "inside_city = earthengine). Open Buildings has 4 m real detail. 1-30."),
    ], [
        ("adaptive_rays", "yes", "As in [performance], for Custom only."),
        ("adaptive_vertical_m", "1", "As in [performance], for Custom only. 0.5-5."),
        ("adaptive_max_gap_m", "100", "As in [performance], for Custom only. 10-500."),
        ("adaptive_alt_margin_m", "50", "As in [performance], for Custom only. 0-200."),
    ]]),
    ("map", "what the map draws", [[
        ("building_layers", "city, openbuildings", "Building data drawn on the map, in order of priority; "
         "where two have buildings in the same place, only the first is drawn there. city = local data "
         "(Buenos Aires Tejido Urbano or what you imported); openbuildings = Google Open Buildings 2.5D "
         "(everywhere). Examples: 'city, openbuildings' (default), 'openbuildings', 'city', 'all' (both, "
         "city on top). Only changes what the map draws: the route check uses 'Buildings' in the page (Route check)."),
        ("show_areas", "no", "yes = the map shows the downloaded areas (Building data section: Open Buildings and "
         "ground heights kept on this computer, so checks there need no Earth Engine) as dashed boxes with their "
         "names. Also the switch 'Downloaded areas on the map' in the page (Map and graph). While a new box is being chosen "
         "they are shown either way."),
    ], [
        ("aircraft_icon_rate", "0", "How many times a second the aircraft icons (ADS-B) are moved on the map while "
         "they glide between reports. 0 = every screen refresh (smoothest, 60 on most screens); a number caps it, "
         "for slow computers (30 = every second frame on a 60 Hz screen). 0-240."),
        ("uav_icon_rate", "30", "Upper limit, times a second, for moving your drone's icon on the map. It moves on "
         "each new GPS position, so this only matters if the GPS sends more than this. The clearance box and the "
         "graph have their own limit: [telemetry] map_max_rate. 1-60."),
    ]]),
    ("waypoints", "waypoint editor and the .mission files it saves", [[
        ("altitude_mode", "asl", "Altitude mode written to the .mission files the editor saves "
         "(parameter3 of each waypoint): asl = metres above sea level (needs INAV 3.0 or newer); "
         "relative = metres above home, converted with the ground height at home; keep = the mode each "
         "waypoint already has (new ones: asl). The map always shows metres above sea level."),
        ("recheck_delay_s", "3", "Seconds after the last waypoint edit before the route and the line of "
         "sight are checked again; quick edits are checked once. 0 = right away. 0-600. "
         "Also set with Re-check in the page (Route check)."),
    ]]),
    ("telemetry", "radio connection and how fast the page follows the UAV", [[
        ("udp_port", "14550", "UDP port for the radio over WiFi (ELRS backpack). The TX12 backpack "
         "broadcasts on 14550. Used at start and whenever this file is saved with a new value."),
    ], [
        ("hud_max_rate", "30", "Upper limit, times a second, for the telemetry panel (horizon, heading, "
         "speed, altitude, position). The page updates as soon as data arrives; lower these only if a "
         "slow computer struggles. 1-60."),
        ("waypoint_max_rate", "30", "Upper limit for the distance to the next waypoint and the approach "
         "scope, times a second. 1-60."),
        ("map_max_rate", "10", "Upper limit for the clearance box and the graph (the heaviest part: lower = "
         "less work), times a second. The drone icon on the map: [map] uav_icon_rate. 1-60."),
    ]]),
    ("horizon", "telemetry panel", [[
        ("invert_pitch", "yes", "yes = flip pitch. INAV sends pitch with the opposite sign (checked on the "
         "real UAV), so yes is right for INAV."),
        ("invert_roll", "no", "yes = flip roll."),
        ("panel_style", "pfd", "pfd = flight display: horizon with speed and altitude tapes and a vertical "
         "speed bar, radio signal (dBm) big in the link box. classic = round horizon with speed, altitude "
         "and vertical speed as numbers."),
    ], [
        ("altitude_marker", "yes", "pfd style: a magenta marker on the altitude tape at the altitude of "
         "one waypoint of the loaded mission."),
        ("marker_mode", "normal", "normal = the altitude of the next waypoint (the one in the next "
         "waypoint card), shown only while the flight mode is WP (waypoint mission). strg = the "
         "waypoint closest to the UAV, then the next one as it passes it (the marker_switch settings "
         "below), shown all the time, in any flight mode."),
        ("marker_switch_after_m", "150", "strg: the marker moves to the next waypoint once the UAV is this many "
         "metres further away than the closest it got. 10-5000."),
        ("marker_switch_early", "yes", "strg: yes = also move it as soon as the UAV moves away and the next "
         "waypoint is closer (needed when waypoints are closer together than marker_switch_after_m)."),
        ("marker_gps_jitter_m", "5", "strg: moving away by less than this many metres does not count "
         "(GPS noise)."),
    ]]),
    ("battery", "the battery pack (colour of the battery box)", [[
        ("cells_series", "6", "Cells in series (6 for 6S). 0 = guess from the highest voltage seen. The "
         "box is green above 66 % charge, orange 33-66 %, red below 33 %, worked out for Molicel P42A "
         "cells with the voltage lost under load added back."),
        ("cells_parallel", "2", "Cells in parallel (2 for 6S2P): the current is shared between them. 1-20."),
        ("cell_mohm", "16", "Resistance of one cell in milliohm (P42A datasheet: 16). 0 = no correction "
         "for the load. 0-500."),
    ]]),
    ("recording", "flight recordings", [[
        ("record_flights", "yes", "Save every flight (30 s before arming to 10 s after disarming) in the "
         "recordings folder, to replay it later (Telemetry > From = Replay a recording)."),
    ]]),
    ("adsb", "aircraft from adsb.fi, adsb.lol and OpenSky on the map (information only, not for avoiding traffic)", [[
        ("enabled", "yes", "Show real aircraft from free ADS-B networks (personal, non-commercial use). The "
         "aircraft button on the map changes this. no = nothing is asked from them. Information only: "
         "many aircraft and drones send no ADS-B."),
        ("sources", "adsb.fi, adsb.lol, opensky", "Networks to ask, in parallel, comma separated: "
         "adsb.fi, adsb.lol, opensky, airplanes.live. adsb.fi: free, no account, every 1.3 s. adsb.lol: "
         "500 requests a day per IP without a key, so it is asked only as often as that lasts until its "
         "daily reset (about every 3 min; a key, below, lets it ask more often). opensky: OpenSky Network, "
         "no account, its own receivers: 400 requests a day per IP, spread the same way (about every "
         "1-4 min), positions every 10 s; non-commercial use. "
         "airplanes.live: it answers only IPs that feed it data; add it only if you "
         "run a receiver that feeds it. Each has its own volunteer receivers, so "
         "together they see more aircraft; an aircraft seen by several is shown once (the newest position "
         "wins). Hover the status box on the map: how many aircraft each one sends, and how many only it "
         "does. FlightRadar24 sees more: its own receivers, and estimated positions."),
        ("adsblol_api_key", "", "Free adsb.lol API key (https://www.adsb.lol/mmb), sent only to adsb.lol: "
         "1,000 requests a day (ad hoc key) or 7,200 (feeders, about one every 12 s) instead of 500. Empty "
         "= no key. adsb.lol is always paced to what its answers say is left for the day."),
        ("airport", "SABE", "Where to look: ICAO (4 letters, SABE = Aeroparque, SAEZ = Ezeiza) or IATA "
         "(3 letters, AEP, EZE) code, from airports.csv. app.py --adsb-live LAT LON uses a fixed point "
         "instead."),
        ("fetch_radius_km", "10", "How far around the airport each network is asked, in km (sent rounded up to "
         "whole nautical miles; never less than display_radius_km). Up to 460."),
        ("display_radius_km", "10", "How far around the airport aircraft are drawn, in km."),
        ("max_altitude_m", "3000", "Aircraft higher than this, in metres above sea level, are hidden."),
        ("hide_ground_aircraft", "yes", "yes = hide aircraft on the ground (taxiing or parked)."),
    ], [
        ("live_refresh_ms", "1300", "Time between requests to each network, in ms, counted from the start of "
         "each request (one at a time, so a slow answer never means two at once). Their rules allow 1 "
         "request a second per internet connection, counted when it arrives: at 1000 some arrive too close "
         "together and are refused. A network that refuses (adsb.fi) is asked a little less often for a while, "
         "also when two computers share the connection. adsb.lol and opensky are asked less often, so their daily limit lasts "
         "(see sources). The networks start a share of this time apart, so their answers do not all come at "
         "once. 1000 or more. One request for all open tabs."),
        ("refresh_ms", "250", "How often the page asks the app for aircraft, in ms (local, cheap). 250 or "
         "more."),
        ("timeout_ms", "3000", "How long to wait for an answer from a network, in ms."),
        ("retry_delay_ms", "5000", "Wait after an error from a network before asking it again, in ms (it "
         "grows after repeated errors; a 'retry after' from the network is followed)."),
        ("stale_after_ms", "5000", "Position age at which an aircraft is drawn dimmed, in ms. Live mode "
         "dims no earlier than live_refresh_ms + 3000, so markers do not blink between answers."),
        ("expire_after_ms", "15000", "Position age at which an aircraft is removed, in ms."),
    ], [
        ("animate_aircraft", "yes", "Live mode: between answers, glide each aircraft along its track at its "
         "reported ground speed. no = it jumps at each answer. The A button changes this."),
        ("smoothing_ms", "1000", "When a new report puts a gliding aircraft somewhere else than the glide had it "
         "(a turn, a speed change, the two networks' timing), the difference is blended out over this many ms "
         "instead of the icon jumping there. 0 = jump at once. A difference over 1 km always "
         "jumps. 0-5000."),
        ("aircraft_position_lead_ms", "330", "At map zoom 17 and above, draw a small cyan diamond this many ms "
         "ahead of the displayed aircraft, along its reported ground track. 0 hides the diamond. The default comes "
         "from a display latency test with animation on. Only fresh airborne positions with speed and track get a diamond."),
    ], [
        ("icon_style", "auto", "auto = an icon by aircraft size, like FlightRadar24 (helicopter, light, "
         "twin_prop, four_prop, small_jet, airliner, heavy, quad_jet, glider, balloon, drone, "
         "ground_vehicle; unknown = an X), from the ICAO aircraft database, or the ADS-B "
         "size category when the type is not known; or one icon for all: one of those names, or plane, "
         "diamond, triangle, radar, target."),
        ("icon_scale", "1.0", "Multiplies every icon size below (icons are kept within 8-128 px)."),
        ("icon_size_px", "24", "Icon size in px for an icon whose own size is not set below."),
        ("helicopter_size_px", "30", "Icon size in px: helicopters."),
        ("light_size_px", "28", "Icon size in px: light single-engine aircraft."),
        ("twin_prop_size_px", "30", "Icon size in px: twin-engine propeller aircraft."),
        ("small_jet_size_px", "32", "Icon size in px: business and regional jets."),
        ("airliner_size_px", "36", "Icon size in px: narrow-body airliners."),
        ("heavy_size_px", "40", "Icon size in px: wide-body airliners."),
        ("unknown_size_px", "28", "Icon size in px: type and size not known."),
        ("four_prop_size_px", "36", "Icon size in px: four-engine propeller aircraft (C-130, A400M)."),
        ("quad_jet_size_px", "44", "Icon size in px: four-engine jets (747, A340, A380)."),
        ("glider_size_px", "30", "Icon size in px: gliders."),
        ("balloon_size_px", "24", "Icon size in px: balloons."),
        ("drone_size_px", "22", "Icon size in px: drones (that send ADS-B)."),
        ("ground_vehicle_size_px", "18", "Icon size in px: airport ground vehicles."),
        ("icon_color", "#ffcf00", "Icon colour (#rrggbb)."),
        ("icon_opacity", "1.0", "Icon opacity, 0-1."),
        ("stale_icon_opacity", "0.35", "Opacity of a dimmed (old) position, 0-1."),
        ("rotate_icons", "yes", "yes = turn each icon to the aircraft's track (direction of travel)."),
        ("icon_outline", "yes", "yes = draw a thin outline around each icon."),
        ("icon_outline_color", "#665414", "Icon outline colour (#rrggbb)."),
        ("icon_outline_width", "1.3", "Icon outline width, 0-4."),
    ], [
        ("show_bearing", "yes", "Label: bearing from your drone to the aircraft (none while there is no "
         "drone position)."),
        ("show_altitude", "yes", "Label: height in metres above sea level (GNSS altitude minus the geoid "
         "height; aircraft that send only pressure altitude are corrected by the difference seen on the "
         "others, ~ = could not be corrected; GND = on the ground)."),
        ("label_style", "plain", "plain, boxed, atc or glass."),
        ("label_font_size_px", "16", "Label text size in px, 8-24."),
        ("label_color", "#ffcf00", "Label text colour (#rrggbb)."),
        ("label_bold", "yes", "yes = bold label text."),
        ("label_outline", "yes", "yes = dark outline around the label text (easier to read on the map)."),
        ("label_outline_color", "#000000", "Label outline colour (#rrggbb)."),
    ], [
        ("show_connection_status", "yes", "Demo mode: show the small status box (live mode always "
         "shows it)."),
    ], [
        ("diagnostic_logging", "off", "on = write CSV files with adsb.fi request timing and status, and "
         "snapshot timing, for finding problems."),
        ("diagnostic_directory", "logs/adsb", "Folder for those CSV files, inside the app's data folder."),
        ("diagnostic_flush_ms", "1000", "How often the CSV file is written to disk, in ms."),
        ("diagnostic_max_size_mb", "20", "Start a new CSV file at this size, in MB."),
        ("diagnostic_keep_files", "10", "Keep this many CSV files; older ones are deleted."),
    ]]),
    ("video", "FPV video in the telemetry panel, from a Wi-Fi card used as a receiver (Kepyur kp_live)", [[
        ("enabled", "auto", "auto = the telemetry panel gets a video button when kp_live is found (kepyur_folder "
         "and program below). yes = always (a message says what is wrong). no = no button. The button starts "
         "kp_live, and the video shows in every telemetry panel; the button again stops it (so does closing "
         "the app). A change here shows or hides the button within a few seconds, no restart."),
        ("kepyur_folder", "~/kepyur", "The Kepyur folder (kp_live runs there). Linux: "
         "sh packaging/linux/2video_setup.sh builds kp_live there and sets up the card."),
        ("program", "build/desktop/kp_live", "kp_live, inside kepyur_folder (or a full path). Its messages go to "
         "logs/kp_live.log in the app's data folder (why it stopped: logs/uavmap.log). Windows: when it is not there, kp_live-avx2.exe (faster) "
         "or kp_live.exe is looked for next to it, in kepyur_folder, then the ones the installer brings "
         "(the kepyur folder in uavmap's program folder); "
         "without AVX2 in the processor it changes to kp_live.exe by itself."),
        ("channel_mhz", "5865", "Channel of the video transmitter in MHz (5865 = band A channel 1)."),
        ("kind", "analog", "Video system, as kp_live --kind takes it (analog)."),
        ("picture_size", "720x576", "Size of the pictures, width x height: 720x576 for PAL, 720x484 for NTSC (look "
         "at the 'pictures' lines kp_live writes in logs/kp_live.log when it stops: every size it got). "
         "Pictures of another size are left out."),
    ], [
        ("quality", "low", "max = 40 million samples a second (MS/s; the sharpest, only on USB 3; kp_live goes back to 20 "
         "if it cannot keep up). full = 20 (sharp, much work for the processor). "
         "low = 10 (about half the work; a softer picture, colour may show stripes: comb_filter). "
         "lowest = 5 (black and white only, the softest picture, only a little less work than 10). "
         "sound = only the sound of the video transmitter, no picture: 20 MS/s, but no picture is worked "
         "out, so about a third of the work of picture and sound (as much as 10), and the sound comes as soon as this "
         "computer can; the settings of the picture and "
         "sound below do not count then. "
         "Needs the KP_RATE change in kp_live."),
        ("colour", "no", "no = black and white: about half the work for kp_live, and a quarter of the data to the page."),
        ("comb_filter", "no", "yes = kp_live's comb filter: removes colour stripes (useful with quality = low), "
         "costs some processor time."),
        ("light_decoder", "no", "yes = kp_live without the tracking that holds the picture through weak signal "
         "(less work, but the picture breaks up sooner far away)."),
        ("dc_repair", "yes", "no = kp_live --no-undc: a good deal less work, most of all in black and white; a slightly worse picture."),
        ("antennas", "1", "2 = both antennas of the card combined (more processor time). 1-2."),
        ("sound", "no", "yes = play the sound of the video transmitter (one with a microphone) on this computer's "
         "speakers while the receiver runs. Only with quality = full or max: 10 and 5 MS/s do not reach the sound, "
         "which is 5.5, 6.0 or 6.5 MHz beside the picture (found by itself). A little more processor time."),
        ("picture_every", "2", "kp_live sends only every Nth picture (2 = 25 a second for PAL). 1-10."),
        ("max_fps", "25", "Most pictures a second sent to the page (newer ones replace older ones; lower = less "
         "work for the browser). 1-60."),
        ("page_size", "half", "half = the page gets every other pixel of every other line: a quarter of the data "
         "and of the browser's work, enough for the panel (about 300 px wide). full = sharper in a large panel."),
        ("extra_options", "", "More kp_live options, as typed in a terminal (like --gain 15)."),
        ("stats", "no", "yes = the video window shows kp_live's FPS, LAT (delay in the receiver), CPU and DROP "
         "(data thrown away: USB / decoder) at its top left."),
    ], [
        ("switch_usb3", "yes", "yes = before starting kp_live, switch the card to USB 3 if it came up as USB 2 "
         "(with wsdr_usbmode from kepyur_folder; Linux. On Windows kp_live.exe does it itself)."),
        ("raw_io", "no", "Windows: yes = kp_live.exe reads the card with WinUSB RAW_IO (KP_RAW_IO; may take "
         "less processor time, not yet tried with the card)."),
    ]]),
    ("debug", "tracing problems", [[
        ("trace", "no", "yes = record what the page and the app do (edits, route checks, slow steps, errors) "
         "in logs/trace_<date>.jsonl; if the page freezes, also what it was doing. Turn on to track down "
         "a problem. no = off (default). logs/uavmap.log, the log of the session, is always written."),
    ]]),
]

KNOWN = {name: [key for group in groups for key, _, _ in group] for name, _, groups in SECTIONS}
# settings that moved or got a new name: (old section, old key) -> (section, key); the value is kept
RENAMED = {("adsb", "animation_fps"): ("map", "aircraft_icon_rate")}
# old defaults that changed: a file still holding the old default gets the new one when converted
# (a value the user chose stays)
# (old may be a tuple of old defaults)
UPGRADED = {("adsb", "sources"): (("adsb.fi, airplanes.live", "adsb.fi, airplanes.live, adsb.lol",
                                   "adsb.fi, adsb.lol"),
                                  "adsb.fi, adsb.lol, opensky"),
            ("adsb", "live_refresh_ms"): ("1000", "1300"),   # exactly one a second was refused by adsb.fi
            ("debug", "trace"): ("yes", "no"),
            ("performance", "ray_device"): ("gpu", "auto")}   # the graphics card option went in 0.599
REMOVED = {("performance", "gpu_name"), ("performance", "gpu_precision")}   # 0.599: no graphics card


def defaults():
    return {name: {key: value for group in groups for key, value, _ in group} for name, _, groups in SECTIONS}


def _note(prefix, text, width=92):
    lines = textwrap.wrap(text, width - len(prefix) - 2)
    return [f"# {prefix}{lines[0]}"] + [f"# {' ' * len(prefix)}{line}" for line in lines[1:]]


def render(values=None, extras=None, extra_sections=None):
    """The whole config.ini. values: {section: {key: value}} (defaults where missing).
    extras: {section: [(key, value), ...]} lines this version does not use, kept after the known ones.
    extra_sections: [(section, [(key, value), ...]), ...] sections this version does not know."""
    values = values or {}
    extras = extras or {}
    extra_sections = extra_sections or []
    out = [MARK + " Notes on every setting: README at the end of this file.",
           "# Edit a value and save (here, or in 'All settings (config.ini)' at the bottom of the page's",
           "# left panel): the app uses most settings at once, no restart. Updates never replace this file.",
           ""]
    for name, _, groups in SECTIONS:
        out.append(f"[{name}]")
        for i, group in enumerate(groups):
            if i:
                out.append("")
            for key, default, _ in group:
                value = values.get(name, {}).get(key, default)
                out.append(f"{key} = {value}".rstrip())
        if extras.get(name):
            out.append("")
            out += [f"{key} = {value}".rstrip() for key, value in extras[name]]
        out.append("")
    for name, items in extra_sections:
        out.append(f"[{name}]")
        out += [f"{key} = {value}".rstrip() for key, value in items]
        out.append("")
    bar = "# " + "=" * 90
    out += [bar, "# README", bar, "#",
            "# Map of this file: settings first, notes after (this part). Sections, in order:"]
    for name, summary, _ in SECTIONS:
        out.append(f"#   [{name}]".ljust(18) + summary)
    if extra_sections:
        out.append("#   other sections: kept from your file; this version does not use them")
    out += ["#",
            "# Values: yes/no (also on/off, true/false); numbers without units (the unit is in the note);",
            "# colours as #rrggbb. A line that is missing uses the default shown in its note.",
            "# A wrong value is not used: the app keeps the last good settings.",
            "# Lines this version does not use are kept at the end of their section.",
            "# Planning aid only, not collision avoidance."]
    for name, summary, groups in SECTIONS:
        out += ["#", "# " + f"---- [{name}] ".ljust(90, "-"), f"# {summary[0].upper()}{summary[1:]}."]
        for group in groups:
            for key, default, note in group:
                out += [f"# {key} = {default}".rstrip()] + _note("    ", note)
    return "\n".join(out) + "\n"


def is_current(text):
    return text.lstrip().startswith(MARK)


def migrate(text):
    """An older config.ini in this layout, or None if it is already in it or does not parse.
    Keeps every value set, and lines this version does not use (with their values as they were)."""
    if is_current(text):
        return None
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str   # keep the user's spelling of unknown keys
    try:
        cp.read_string(text)
    except configparser.Error:
        return None
    values, extras, extra_sections = {}, {}, []
    for name in cp.sections():
        items = list(cp[name].items())
        if name.lower() in KNOWN:
            known = KNOWN[name.lower()]
            values.setdefault(name.lower(), {}).update((k.lower(), v) for k, v in items if k.lower() in known)
            extras.setdefault(name.lower(), []).extend(
                (k, v) for k, v in items if k.lower() not in known and (name.lower(), k.lower()) not in RENAMED
                and (name.lower(), k.lower()) not in REMOVED)
        else:
            extra_sections.append((name, items))
    for (sec, key), (old, new) in UPGRADED.items():
        v = values.get(sec, {}).get(key)
        olds = old if isinstance(old, tuple) else (old,)
        if v is not None and any([x.strip().lower() for x in v.split(",")] == [x.strip() for x in o.split(",")]
                                 for o in olds):
            values[sec][key] = new
    for (old_sec, old_key), (sec, key) in RENAMED.items():
        if cp.has_section(old_sec):
            old = next((v for k, v in cp[old_sec].items() if k.lower() == old_key), None)
            if old is not None and key not in values.get(sec, {}):
                values.setdefault(sec, {})[key] = old
    return render(values, extras, extra_sections)


assert defaults()["adsb"] == {k: v for k, v in adsb_feed.DEFAULTS.items() if k in KNOWN["adsb"]}, \
    "config_layout [adsb] defaults differ from adsb_feed.DEFAULTS"
assert defaults()["map"]["aircraft_icon_rate"] == adsb_feed.DEFAULTS["aircraft_icon_rate"]
