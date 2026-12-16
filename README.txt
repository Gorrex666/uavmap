uavmap v33

Mission check and map for INAV missions, plus live telemetry straight from the
radio over USB or WiFi: mwp is not needed. Runs on http://127.0.0.1:8766.

FIELD NOTEBOOK: see FIELD_INSTALL.txt

INSTALL (once, with internet, on the PC that analyzes missions)
  wget -qO- https://raw.githubusercontent.com/Gorrex666/uavmap/main/1install.sh | sh
  (puts the app in ~/uavmap; the same line again updates it. Inside an app folder: sh 1install.sh)
  It installs the system packages (asks for your password), the Python libraries
  in .venv and the "uavmap" desktop and menu icon. Last it asks for your Earth
  Engine Cloud project ID (saved in config.ini, [earthengine] project), signs you
  in and checks every Earth Engine dataset the app uses.

EARTH ENGINE (needed only to analyze NEW missions)
  Each user needs their own Google Cloud project registered for Earth Engine:
  https://code.earthengine.google.com/register  (non-commercial use is free).
  Use the project ID (Cloud console, project picker, ID column), not the name.
  Set or change it:  .venv/bin/python ee_setup.py --set my-project-123456
                     (or edit config.ini [earthengine] project and save: no restart)
  Sign in (once):    .venv/bin/earthengine authenticate
  Check:             .venv/bin/python ee_setup.py   (add --at LAT LON for your area)
  The check prints OK / FAILED for each dataset and says what to do when
  something fails. Full explanation: docs/EARTH_ENGINE.md.
  UAVMAP_PROJECT or app.py --project override config.ini; an old project_id.txt
  is still read if config.ini has no project.
  Only the icons again: sh install_launcher.sh

COMPUTER
  Linux (64-bit) or Windows 10/11, a processor from about 2006 on (SSE3: Intel
  Core 2, AMD Athlon 64 X2 or newer), 2 GB of memory (4 GB for long line of sight
  checks). No graphics card needed (docs/GRAPHICS_CARD.md).

BUILDING DATA (optional but much better inside a city)
  In the page, Building data box:
    Import file...          any other city: .zip (shapefile or GeoJSON) or .geojson,
                            GPS coordinates; shows the height / floors fields it
                            found, already chosen; Import to use it. "Use": instead
                            of the data you have, or added below it
    Several datasets        listed in the box, highest first: where two cover the
                            same place the higher one is used; at the edge of its
                            data the lower one fills gaps. Arrows change the order,
                            x removes one (the rest are merged again, a few seconds
                            to minutes). Command line: build_city.py FILE --add,
                            build_city.py --list
    Remove                  back to Open Buildings everywhere
    Downloaded areas        Open Buildings heights and ground heights for a box,
                            downloaded once from Earth Engine and kept on this
                            computer (data folder, areas/): route checks and line
                            of sight inside it need no Earth Engine (long flights:
                            seconds instead of minutes; also offline). "This
                            mission's area" = home and route + 500 m; "Draw a box"
                            = drag on the map (Esc cancels). Size, MB and name are
                            shown first; Download confirms. Up to 1,000 km² each;
                            x removes one. Kept until removed (Windows: also gone
                            when uavmap is uninstalled). Check one against Earth
                            Engine: python3 areas.py compare MISSION_FILE
    Map shows               what the map draws where both have buildings
    Downloaded areas on the map   switch: draws them as dashed boxes with their
                            names (hover a name: details; click: zoom to it).
                            config.ini [map] show_areas
  Heights above 3,276 m are kept in full. Download an older area again if the app
  reports clipped heights. Recheck older saved missions before using them.
  A date-line crossing needs separate checks on each side of the boundary.
  Map tiles, ground heights and missions update by themselves, no restart.
  Buenos Aires: the installer offers it; later download tejido.zip and Import file.
  Where to get data: docs/BUILDING_DATA.md

RUN (all use http://127.0.0.1:8766, one at a time)
  ./run_auto.sh   (run_mid.sh still works: the same)
  Choose "Calculation precision" at the top of the panel. Changing it re-analyzes
  the current mission. run_custom.sh opens with Custom selected.
    Automatic (default): route samples every 2 m, a ray every 2 m (fewer where
             nothing can get in the way: adaptive rays, below) and 5 m steps
             along each ray, on the whole route whatever its length (up to
             100 km): the number of rays follows the route length. Only a check
             too big for memory (over 50 million steps along the rays) gets
             rays further apart, just enough to fit; the line under the menu
             and the result say so. Long routes take longer: see the time
             estimate.
    Custom:  your own numbers, config.ini [custom_preset] (steps from 1 m; the
             menu shows them). A check too big for memory is refused with a
             message. A route longer than its full_km: rays and samples get
             further apart (smoothly); the line under the menu says so in
             orange, and the result says "below 5 m".
  Low, Mid, High and Extreme (the same 2 m, up to 5/10/15/25 km)
  are gone: Automatic does what each did, on any length. --preset LOW (and the
  others) still work and open Automatic.
  The line under the menu: route length, how many rays, and the time it should
  take on this computer (learned from your last checks, timing.json).
  While it runs: what it is doing and about how long is left.
  "Line of sight" box next to the menu: off = route check only (faster);
  "Calculate now" then works it out for the loaded mission. Saved in config.ini
  [performance] line_of_sight; --no-los turns it off for one run.
  Your Cloud project ID goes in config.ini, [earthengine] project (see EARTH ENGINE).
  Try without accounts: .venv/bin/python app.py --fake-obstacles --demo

SPEED
  City map tiles are drawn in separate processes and saved in city_tiles/,
  so each is drawn once and then loads instantly, also after a restart.
  After the ground heights exist, the tiles for zoom 13-16 are drawn once in
  the background (a few minutes, low priority); closer zooms are drawn when
  you first look at them. Buildings keep their real outlines at every zoom.
  The browser keeps the tiles too, so going back to a place does not ask
  again. Open Buildings is not downloaded where the city data covers it.
  After an update that changes the drawing, the old tiles are not used:
  you can delete the old folders in city_tiles/ (for example fabdem-v1).
  The route check and line of sight run at the same time. A mission already
  analyzed with the same home and precision opens instantly from missions/
  (same data, so the same result). Delete missions/ to force a fresh run.
  Re-checks while you edit waypoints are drafts (missions/drafts/, marked
  "(edited)" in the list): only the newest 20 are kept. Opening one keeps it.
  "Re-check N s after a waypoint edit" (under Calculation precision) sets how long
  the app waits after your last change before it checks again (config.ini
  [waypoints] recheck_delay_s; 0 = at once).
  Re-checks reuse what has not changed (since 0.571): the route samples and
  line-of-sight rays away from the edited waypoints give the same answers as the
  check before, so only the legs next to the edit are worked out again (kept in
  memory while the app runs; a new home, other settings or other data start
  afresh). The terminal shows "Route check times" and "Line of sight times" with
  what was reused, worked out locally or asked from Earth Engine.
  A file with several missions (INAV: each ends with flag 165): a menu under
  the file chooser picks which one is checked and edited (Mission 1 of 2...).
  Save still writes the whole file.
  Inside the city data no Earth Engine is needed (since 0.5): ground heights
  come from the city ground file on this computer (config.ini [earthengine]
  inside_city = local). Earth Engine is only asked for the parts outside it.
  Line of sight: all rays at once, on the processor with the app's own fast
  library (since 0.580; a 16 km route in about a second, inside the city data
  or a downloaded area). It uses every core (config.ini [performance] threads,
  0 = one per core up to 8). The terminal says what is used at start ("Rays:
  ..."). A graphics card is not needed; docs/GRAPHICS_CARD.md. Earth Engine
  requests go 4 at a time (ee_parallel).
  Adaptive rays: seen from home, a high or far aircraft hardly moves, and
  buildings can only reach the first part of the line; a low or close one sweeps
  across the city. Rays are placed where the line moves more than 5 m sideways
  or 1 m up/down where buildings can reach it (2-4x fewer rays on high flights,
  every 2 m on low ones; it needs the city data and its ground file, elsewhere
  there is a ray every 2 m). The radio lines ("lost below", "full signal from") are
  exact down to 50 m below the planned altitude (config.ini [performance]
  adaptive_alt_margin_m). docs/v0.5/ADAPTIVE_RAYS.md.

FIELD PC
  Analyze missions before you go, then copy the missions/ folder to the
  field PC's uavmap folder. Saved missions open without internet or city
  data (the background map still needs a connection).
  With the city data and its ground file (city_ground_fabdem.npz) on the field
  PC, new missions inside the city are checked without internet too.

BUILDING SOURCES (selector in the page)
  City data: inside the City of Buenos Aires. Near its border, and wherever
    the two differ, the highest of city data and Open Buildings is used.
  Open Buildings only: Google's estimate, heights capped at 100 m.
  Highest of both: most cautious.
  "Show Open Buildings on graph" (off by default) adds it as a grey dashed
  line, for comparison only.

LIVE TELEMETRY (panel "Telemetry from the radio", remembered between starts)
  Radio over USB:        radio plugged in, USB mode "Serial (VCP)", and in EdgeTX
                         System > Hardware > USB-VCP = Telemetry Mirror. Device
                         usually /dev/ttyACM0. Needs the dialout group once:
                           sudo usermod -aG dialout $USER   (log out and in)
  Radio over WiFi (UDP): ELRS backpack telemetry; port 14550. If mwp is also
                         open, it must not listen on 14550: start it on 3000
                         and tick "Also send to mwp".
  The app only listens: it never sends anything to the radio or the aircraft.
  "Also send to mwp" (optional): every valid frame is copied to mwp, if you
  want mwp open too (replaces crsf_bridge.py). Start mwp with:
      mwp -d udp://:3000 -a --no-poll      (choose CRSF in mwp)
  TELEMETRY PANEL floats on the map (it cannot be hidden by clicking the map).
  Drag it by its top strip (flight mode / ARMED); "–" folds it to that strip,
  "+" opens it again. Resize it with the handle in its bottom-right corner (the
  whole panel scales). Position, size and folding are remembered. The separate
  window (↗) fits the panel to the window: resize the window to resize it. "↗" (or "Telemetry
  in its own window" in the left panel) opens it as a separate window, e.g. for
  a second screen; to keep that window above others: Alt+Space > Always on top.
  Shows: uplink and downlink (LQ, RSSI, SNR, TX power), heading, bearing and
  range from home (hover for the home position), GPS position, satellites,
  horizon with vertical speed bar (14 px, green up, red down, full at 10 m/s:
  TP_VS_FULL in static/panel.js; marks at 0, half (5) and full (10 m/s) each way; without a vario
  frame from the FC it is worked out from GPS height, so it lags 1-2 s), GPS speed in km/h, altitude m ASL, vertical
  speed, battery (big = volts per cell, the cell count guessed from the highest
  voltage seen, or config.ini [battery]; then amps and mAh). Colour by charge
  left: green above 66 %, orange 33-66 %, red below 33 %. The charge is worked
  out for Molicel P42A cells (datasheet resting curve): the voltage lost under
  load (amps per cell x 16 mOhm) is added back, so the colour stays right at any
  throttle (within about 4 % up to 20 A per cell). At rest: 66 % = 3.85 V,
  50 % = 3.71 V, 33 % = 3.57 V per cell. Hover the box to see the estimate.
  Set the pack in config.ini [battery] (default 6S2P). No airspeed: there is no sensor.
  Waypoint altitude marker (flight display style, mission loaded): a magenta copy of
  the altitude box on the altitude tape, at the altitude of one waypoint. On that
  altitude it sits behind the altitude box; more than ~86 m above or below, it stops
  at the top or bottom of the tape. Two behaviours, config.ini [horizon] marker_mode:
    normal (default): the altitude of the next waypoint (the one in the next
      waypoint card), only while the flight mode is WP. Off in other modes and
      on the way home.
    strg: always shown, in any flight mode. It starts on the closest waypoint (WP1
      if the mission ends at home and the UAV is still there), stays while you get
      closer, then moves to the next one in order: 150 m after the closest point,
      or as soon as you move away and the next waypoint is closer. After the last
      waypoint it goes away. Settings: marker_switch_after_m (150),
      marker_switch_early (yes), marker_gps_jitter_m (5).
  altitude_marker = no turns the marker off.
  Everything follows the link by itself: the panel updates the moment GPS or
  attitude arrives (GPS every 100 ms with attitude in between = every 50 ms),
  the distance to the next waypoint, the approach scope and the map on each new
  GPS position. Faster telemetry (ELRS packet rate, telemetry ratio) = faster
  updates, nothing to set. Upper limits (times a second), config.ini
  [telemetry]: hud_max_rate 30, waypoint_max_rate 30 (distance and scope),
  map_max_rate 10 (clearance, graph: the heaviest part); [map] uav_icon_rate 30
  (your drone's icon on the map).
  Battery, link and vario go with the next update. Hover the horizon to see
  the current rate.
  Horizon direction: config.ini in this folder (created at the first start), section
  [horizon]: invert_pitch = yes / no, invert_roll = yes / no. Pitch is inverted by
  default because INAV sends it with the opposite sign (checked on the real UAV).
  Edit and save: the app uses the change within a few seconds, no restart.
  Updates never replace config.ini (it is not in the zip). It lists every
  setting first, then a README at the end with a map of the file and a note on
  each setting. A config.ini from an older version is put in this order once
  (every value kept; the old file is saved as config.ini.bak).
  Edit it in the page: the config.ini box at the bottom of the left panel.
  Save writes it (refused if the text has a mistake, or if the file changed
  meanwhile: press Reload, then edit again); most settings are used at once.
  Map buildings: config.ini [map] building_layers = city, openbuildings (default).
  Where both have buildings only the first one is drawn: city data inside the city,
  Open Buildings outside. "openbuildings" or "city" alone = only that one,
  "all" = both on top of each other. Only the map: the route check uses "Buildings:".
  Home from the radio: INAV does not send its home over CRSF, so the app takes the
  GPS position when the flight mode changes from disarmed (WAIT / OK / !ERR) to an
  armed mode, like INAV. "first arm after power-on" matches INAV's default
  (inav_reset_home = FIRST_ARM); "every arm" matches EACH_ARM. A battery change
  (seen as WAIT after power-on, or 30 s without any telemetry) makes the next arm
  set a new home; at WAIT the previous flight's home is forgotten, as in INAV.
  The panel explains INAV's disarmed texts: WAIT = waiting for GPS (fix and home),
  !ERR = INAV refuses to arm (arm switch on at power-up, throttle not low, not
  level, calibrating, a navigation mode on or first waypoint too far, no RX...;
  CRSF does not say which: see the OSD or the INAV CLI command "status"),
  OK = ready to arm. Heading is INAV's heading (compass), not the GPS course.
  A home set with "Set home on map" is forgotten when the page is reloaded or the
  app restarts. If the app
  starts listening while already armed, home stays unknown: set it on the map.
  Start with a given source: ./run_auto.sh --source usb   (or udp)

TRY IT AT THE DESK (no radio, no UAV): test/fake_flight.py pretends to be the radio
  1. Start the app. Telemetry from the radio = Radio over WiFi (UDP), port 14550
     (close mwp first: it would hold that port).
  2. Choose File > test/dummy_mission.mission (it is analyzed by itself).
     Keep "Follow UAV home" ticked.
  3. In a terminal, from this folder:   python3 test/fake_flight.py
  It waits for GPS, arms 40 m from the planned home (the app moves home there and
  re-analyzes: needs internet, as any new analysis), climbs, flies the 4 waypoints
  at 60 km/h, returns, lands and disarms (about 4 minutes).
  Longer test over the south of the city (Parque Indoamericano, Villa Lugano,
  Parque de la Ciudad, Villa Soldati, Nueva Pompeya, Flores sur, Parque
  Avellaneda; 14 km, about 13 minutes): load test/dummy_mission_south.mission and run
     python3 test/fake_flight_south.py
  (Use the fake flight that matches the mission loaded in the app: the aircraft
  shows on the graph only within 30 m of the loaded route.)
  Close waypoints (approach scope and distance at every waypoint): load
  test/close_waypoints.mission (20 waypoints 100 m apart, a turn at each, a 2 km
  loop back to home) and run
     python3 test/fake_flight.py --mission test/close_waypoints.mission --cruise 30 --turn-speed 10 --slow-dist 20 --arm-away 0 --port 14550
  = 30 km/h, down to 10 km/h from 20 m before each waypoint, about 7.5 minutes.
  Speed: cruise 60 km/h; legs of 2 km or more are flown at up to 120 km/h, slowing
  before each waypoint.
  Options: --fast 4 (4 times quicker), --cruise 60 / --max 120 (km/h), --sprint-leg
  2000 (m), --turn-speed 36 (km/h at the waypoints) / --slow-dist 5 (m before each
  waypoint it is already at that speed), --arm-away 0 (arm at the planned home),
  --port (the app's WiFi port), --vario (also send vario frames). Sends only to this PC.

GPS UPDATE RATE TEST (telemetry ratio): test/gps_rate_test.py, listen-only, offline
  Measures how often GPS positions arrive, in milliseconds (average, median, fastest,
  slowest, 95 %), and how often the coordinates really change. Close the app and mwp.
    python3 test/gps_rate_test.py --label 1:16                     (WiFi, UDP 14550)
    python3 test/gps_rate_test.py --usb /dev/ttyACM0 --label 1:16  (USB)
  Change the ELRS telemetry ratio, run again with a new label: each run is added to
  test/gps_rate_results.csv to compare. Move the UAV to measure "new coords".

FLIGHT RECORDINGS AND REPLAY
  Every flight is recorded by itself, from 30 s before arming to 10 s after
  disarming, in the recordings folder (one file per flight, about 4 MB per 15 min).
  It keeps the radio messages and the selected mission number at arming.
  Earlier recordings without a segment number open mission 1 by default.
  If the computer's clock is corrected in flight, recording and replay go on
  without a jump.
  Turn it off in config.ini: [recording] record_flights = no.
  The left panel shows "recording this flight" while it records.
  Replay: Telemetry from the radio > Replay a recording, pick the flight (date and
  length). Its mission loads by itself. The bar at the bottom of the map: play /
  pause, speed (1, 2, 4, 8, 16x), drag the timeline (red mark = arm, green =
  disarm). Everything works as in flight (panel, home at arming, next waypoint,
  clearance). "REPLAY - not live" shows on the map and the panel. Replays are not
  recorded again; nothing is ever sent to the radio or the UAV.
  To delete a recording: delete its file in the recordings folder.
  Demo flight: the "Load demo flight" button at the bottom of the left panel
  replays a recorded 5-minute flight over Palermo with its mission (shown as
  "Demo flight" in the list). Good to try the panel without a radio. Choose your
  radio again in the Telemetry box when done; the demo is not saved, so the next
  start comes back to your radio anyway. Its mission (demo/demo_flight.mission)
  is inside Aeroparque controlled airspace: demo only, do not fly it.

NEW MISSION ON THE MAP
  With nothing open, double-click the map: waypoint 1 goes there, 100 m above the
  ground, and its box opens so you can change the altitude. Each double click adds
  the next waypoint. With two waypoints the route is checked, as any mission you
  open. Save mission (bottom of the panel) writes the .mission file.
  Middle mouse button on the map: a small menu at that point, also with a mission
  open: Add waypoint N here (New mission here when nothing is open), Home here,
  Target here, New mission here. It asks first when the open mission has changes
  that are not saved. Esc or a click elsewhere closes it. Dragging with the middle
  button still moves the map.
  Home is waypoint 1 until you set one or the UAV arms. Altitudes are kept relative
  to home (above sea level when the menu in the panel says ASL). If the ground
  height at home is not known yet (no internet, no data there), the box says
  "m above home" instead of "m ASL". A new mission is only in the page until you
  save it.

HOME POSITION (used for line of sight, radio link and "relative to home" altitudes)
  First available of:
    1. UAV arm point: taken from the radio telemetry when the UAV arms
       ("Follow UAV home" ticked).
       The mission (and line of sight) is re-analyzed automatically only
       when a NEW home arrives that is
       more than 15 m from the current one. This needs
       internet; offline the old results stay and the page says so.
       When it arms, a dashed cyan circle shows the new home at once and the
       panel says "updating the analysis"; the H marker moves there when the
       analysis is in (online it can take a while; the terminal logs it).
    2. "Set home on map", then click the take-off spot (or middle mouse button on
       the map > Home here). It wins over the arm
       point (the panel says so when the UAV arms elsewhere); Reset clears it.
       It stays for the next mission files you open, until Reset or a reload.
    3. The planned home mwp saves in the mission file.
    4. WP1.
  A saved mission opens with the home it was checked from (not the one set on the
  map). If the UAV armed more than 15 m from it, it is analyzed again from there.
  Home m ASL empty = the ground at home. It is emptied when home moves with WP1 or to
  the arm point.
  Tip: set the real take-off spot before the field, so saved results match.

MAP AND GRAPH
  The map starts at the Obelisco, zoom 13 (static/app.js, the line with setView).
  Map route: thin white line with a dark edge, orange / red where the clearance is
  short (ROUTE_W, ROUTE_COL in static/app.js). Home: helipad icon (dark disc, white
  ring, H); a dashed white ring marks a new arm point while it is re-analyzed.
  Graph: the plan is a thin white line (dark in the light theme) with grey ticks at
  the waypoints.
  Themes: dark (default) or light, switched with the round button at the bottom
  right of the window (☀ / ☾); remembered, and the instrument window follows it.
  The map background is chosen separately (layers button: black or streets).
  Aircraft (ADS-B): the round aircraft button above the theme button shows or
  hides real aircraft around an airport, from adsb.fi, adsb.lol and the
  OpenSky Network (on by default; saved in config.ini [adsb] enabled; while off
  nothing is asked from them). The networks are asked in parallel: adsb.fi once
  a second; adsb.lol and OpenSky as often as their allowance lasts until it
  refills (adsb.lol: 500 requests a day without a key, about every 3 min; a free
  key from https://www.adsb.lol/mmb in [adsb] adsblol_api_key raises it.
  OpenSky, no account: 400 a day, about every 1-4 min, positions every 10 s). Each has its own volunteer receivers, so together
  they see more aircraft; an aircraft seen by several is shown once, with the
  newest position. Hover the status box: how many aircraft each network sends,
  how many only it does, and why one refuses or is paced. config.ini [adsb]
  sources picks them (default "adsb.fi, adsb.lol, opensky"; airplanes.live answers only
  computers that feed it data since August 2026: add it only if yours does).
  FlightRadar24 shows more: its own receivers, and estimated
  positions; also check max_altitude_m (3000: higher jets are hidden). Airport:
  config.ini [adsb] airport, an ICAO or IATA code (default SABE, Aeroparque;
  SAEZ or EZE for Ezeiza; list in airports.csv), picked up without restart. Shown: within
  10 km, below 3000 m, not on the ground; old positions dim, then disappear.
  Labels: bearing from your drone to the aircraft (none while there is no
  drone position) and height in m ASL, like the rest of the
  map (GNSS altitude minus the EGM96 geoid height, stored per airport in
  airports.csv). Barometric altitude alone is pressure altitude, tens of
  metres off on most days and below zero near the runway when the pressure is
  high, so it is corrected by the difference seen on aircraft that send both.
  ~ before the number: could not be corrected. GND: on the ground.
  Icons (config.ini [adsb] icon_style = auto): by size, like FlightRadar24:
  helicopter, light, twin_prop, four_prop, small_jet, airliner, heavy,
  quad_jet, from the aircraft type (ICAO aircraft database); glider, balloon,
  drone and ground_vehicle from the ADS-B category. Type not known: the ADS-B
  size category picks the icon; neither known: an X.
  Status box, top left: a dot (green: at least one network connected, yellow
  waiting, red no data or a wrong airport code; hover for each network), the airport (click: fit the area on the map) and the
  radius in km ("SABE · 10 k"). Hover it for the details, including how many
  aircraft were hidden and why. A: aircraft glide between updates (yellow) or
  jump (grey); saved in config.ini [adsb] animate_aircraft.
  For more: config.ini [adsb] fetch_radius_km and display_radius_km (keep them
  equal), max_altitude_m, hide_ground_aircraft = no.
  Between updates (every second) each aircraft moves along its track at its
  reported ground speed, redrawn on every screen refresh. That is a
  prediction: a turning aircraft is put right at the next update, blended in
  over a second ([adsb] smoothing_ms) so the icon does not jump. config.ini
  [adsb] animate_aircraft = no shows only reported positions;
  [map] aircraft_icon_rate = 30 (for example) caps the redraws for a slow
  computer (0 = every screen refresh).
  From zoom 17 a small cyan diamond ahead of a moving aircraft shows where it
  probably is now: [adsb] aircraft_position_lead_ms ahead (330; 0 hides it).
  [adsb] diagnostic_logging = on writes the timing of the data to CSV files in
  logs/adsb.
  Information only, not for avoiding traffic: many aircraft and drones send no
  ADS-B. adsb.fi, airplanes.live and OpenSky data are for personal,
  non-commercial use. FlightRadar24 shows
  more: it has its own receivers and adds estimated positions. Every setting is in config.ini [adsb], with a
  note on each in the README at the end of the file.
  app.py --adsb-live LAT LON: a fixed point instead of the airport. --demo shows
  no aircraft; --demo --adsb-demo shows three fictional ones.
  All building and UAV heights are metres above sea level (ASL).
  City buildings are drawn on the map from the local file (zoom in to see
  them), coloured by roof height ASL. Hover or click a building for its roof height.
  The first start with internet downloads the city's ground heights once
  (city_ground_fabdem.npz, a few MB); after that this works offline.
  Background: black by default; switch to streets in the layers menu.
  Zoom: up to 22 (MAP_MAX_ZOOM in static/app.js). City buildings stay sharp;
  the street map is enlarged (blurry) past zoom 19.
  Hover over a building on the map (zoom 15 or closer) to see its height.
  Where the map shows Open Buildings, the tip shows its roof height too. Inside a
  downloaded area it is read from this computer (no internet, at once): "top" is
  the highest point of each 4 m square, the roof where there is a building, else
  the surface. Elsewhere it is asked from Earth Engine once the pointer stops
  (internet needed; with no answer it says so and waits 30 s before asking again).
  "Show GPS coordinates on the map" adds the pointer's position in the INAV
  mission planner format (decimal degrees, 7 decimals); clicking copies it.
  Radio altitude lines on the graph (grey): below the dotted line the radio link
  would be lost, above the dashed line it has full signal (lowest altitudes for
  each ray, same calculation as the dots; drawn as a smooth, safe upper edge).
  The hover tip gives the value: "Radio 80% · ok ≥ X m" (lowest altitude with link).
  The radio lines do not change the graph's height scale (only the plan, buildings
  + margin and the UAV do). Where a line is above the top it is cut, and a bar at
  the top edge marks the stretch (thick = lost, thin = full signal). Labels give the
  highest value: "lost ↑320 m" (">1000 m" = no link at any altitude), "full ↑… m"
  where there is no "lost" label. At most one label per 250 px: a long stretch gets
  one label per part, each with that part's highest value.
  Settings near the top of static/app.js: FLOOR_STEP_PX, FLOOR_SMOOTH,
  TOP_LABEL_PX (label spacing), TOP_GAP_PX.
  Map zoom: half levels (16, 16.5, 17 …) with the mouse wheel, + / − and the zoom
  bar at the bottom left of the map (drag the circle; the number is the level).
  Settings near the top of static/app.js: ZOOM_STEP, ZOOM_BAR_MIN.
  Roof / coordinate popups (click the map): dark like the app, and they stay open,
  several at once, also while you move or edit waypoints, until you close them
  with their ✕. A double click (adds a waypoint, or starts a mission) makes none.
  Waypoint popup: the number after "m ASL" is the building clearance at that
  waypoint (lowest within ±25 m along the route), coloured like the graph (green
  clear, amber below the margin, red below the roof). It updates as you type or
  step the altitude, before the edit is sent. "…" = the moved route is still being
  checked, "?" = no building / ground data there. Setting: WP_CLR_WINDOW_M in
  static/app.js.
  ‹ and › in the popup open the waypoint before / after: the popup stays where it
  is and the map slides, so you can press again; what you typed is kept.
  Graph legend: the column on the left of the graph (plan, building, alert level,
  100% link, 0% link, peak, UAV); its width follows the longest label.
  Graph: red = buildings within 1 m each side of the route line. City
  buildings are cut exactly against that 2 m strip (real width and position);
  Open Buildings uses the same strip per sample. Orange = alert level: the tallest obstacle within
  20 m of the route + margin, which is what UNSAFE / CAUTION use.
  Changing Home m ASL, Margin or the altitude mode updates everything at once.
  Save applies the selected altitude interpretation to the displayed mission,
  then converts to the output format from config.ini. Auto uses the file flags.
  JUMP paths show repeated visits. Editing a waypoint updates every visit to it.
  Infinite repeats are shown through one repeated cycle. Checks stop with a warning
  if the sequence is too long or has an unsupported target.
  Fly-by-home waypoints (flag 72, or position 0, 0) are checked at home: INAV flies
  them there and ignores the position in the file. Dragging one gives it a place of
  its own.
  RTH: the flight home is NOT checked. INAV flies it at its own RTH altitude, which
  is not in the mission file. Check that altitude yourself.
  If a typed value is refused (e.g. an altitude out of range), Save stops once and
  says why. Correct it, or press Save again to save without that change.
  Home m ASL = height of the ground station (line of sight and radio only).
  Relative waypoint altitudes are always measured from the ground at home.
  "Set home on map" fills Home m ASL with the roof height ASL of the city
  building you click (or the ground height in the street).
  Move the pointer over the graph for a compact tip: distance and leg, Flight,
  Building (roof height of the city database), Clearance, Radio, Home distance.
  All altitudes are m ASL. Peak / UAV now / Check rows appear only when relevant.
  The peak list ("Worst for radio") starts open: – minimizes it, + opens it again.
  Waypoint numbers sit above the flight line on the graph.
  The UAV icon is also drawn on the graph when it is within 30 m of the route
  (faded beyond 20 m, where there is no obstacle data). Its speed line points
  right when flying the route forward, left when flying it backwards.
  Next waypoint: the card under the peak list shows the next waypoint and the
  distance to it, along the route (or straight, marked "direct", when off the route,
  e.g. from home to WP1). After the last waypoint it shows Home. "–" folds it.
  Approach scope (tick box "Approach scope near waypoints", on by default): within
  50 m of the waypoint the UAV is heading for, the card widens and shows a top-down view
  (372 px across) centred on that waypoint (north up; the distance stays where it was) to aim the UAV over it:
  green ring = 10 m, dashed ring = 20 m (labelled), fixed scale with the edge 50 m from the
  waypoint. It hides 25 m
  after the waypoint (or back past 50 m if you turn away before reaching it).
  Realistic precision: about 2-3 m with open sky and low speed; worse between
  buildings and at speed (the position is a few tenths of a second old).
  INAV does not send which waypoint it flies to, so the app works it out from
  where the UAV is on the route. A on the card switches between two ways:
  - A orange = automatic (as it starts): the card and the scope go on to the next
    waypoint once the UAV has reached the one shown.
  - A in the normal colour = manual: they stay on the waypoint you chose, whatever
    the UAV does, until you press A. ◀ ▶ choose the waypoint before / after and
    switch to manual. Pressing A while it is orange keeps the one shown.
  When you press A again with a waypoint still ahead of the UAV, the card stays on it
  until it is reached (within 15 m, and 25 m away again), then goes on.
  Moving a waypoint in flight (automatic): when you drag the waypoint the card shows,
  or one within 100 m of the UAV, the card stays on it until it is reached, so a
  waypoint dropped next to the UAV is not taken as passed. The map shows the new position at once; the
  check of the new route follows. Editing waypoints here does not change the
  mission on the flight controller: the UAV keeps flying what INAV has.
  Target (e.g. a drop zone): right-click the map (or middle mouse button > Target
  here) to place an orange target there
  (right-click again elsewhere to move it, drag it, right-click it to remove it),
  or ⌖ on the card to place it where the UAV is now. While a target exists the card
  shows the distance and direction to it, and within 50 m the approach scope is
  centred on it (also with the scope tick box off). ✕ on the card removes it and
  the waypoints come back. A target is not part of the mission: nothing is
  checked again and Save does not write it. It is kept by the browser.
  Settings near the top of static/app.js: SCOPE_ON_M, SCOPE_OFF_M, SCOPE_PASS_M,
  SCOPE_R_PX (size), SCOPE_EDGE_M (scale).
  The live UAV is a white ring with a small red dot (UAV_DOT_R): the dot is the exact GPS position.
  A line starts on the ring and points along the GPS course; its length shows the
  ground speed (6 px stub when stopped, +1.5 px per m/s, longest 80 px at about
  50 m/s). Faded grey when the data is stale. Settings: UAV_RING_R, UAV_LINE_MIN,
  UAV_LINE_PER_MS and UAV_LINE_MAX near the top of static/app.js.
  The ◀ button hides the left panel (☰ on the map brings it back).

GROUND HEIGHT
  Default: FABDEM (Copernicus with buildings and trees removed), licence
  CC BY-NC-SA 4.0, NON-COMMERCIAL use only. For commercial work start with
  --ground copernicus (includes some roof height, so ground reads high).

LIMITS
  - Planning aid only. Not collision avoidance.
  - City data dates from 2021: newer buildings are missing.
  - City data has a few impossible heights (e.g. 830 m). They are kept,
    and the report warns if one is near your route.
  - No dataset reliably includes wires, masts, antennas, cranes or trees.
  - The live UAV height is the GPS altitude above sea level, used as is.
    It drifted about 15 m in a real log: keep "UAV GPS altitude error" set.
  - "Home m ASL" defaults to ground height at the home position. Check it.
  - The legs home -> WP1 and last WP -> home are not checked.
  - Data turns STALE only after 10 s without a change.
  - Live clearance exists only within 20 m of the planned route.
  - Radio link is a rough estimate, not a guarantee. It is shown as the
    estimated % of packets received (from the dB margin, Rayleigh fading,
    cautious): 99 % = 20 dB, 90 % = 10 dB (OK/weak), 37 % = 0 dB (weak/lost).
    This is not the radio's own LQ reading (that one is shown in the live
    box and the telemetry panel when the source is the radio).
  - Line of sight: 5 m (see RUN). Ground between buildings comes from 30 m
    data: buildings are placed to 5 m, the ground under them is not that fine.
    Inside the city, Open Buildings is not checked (config.ini [earthengine]
    inside_city = earthengine checks it too, slower, with internet).
    The terminal prints how long each part took ("Line of sight times: ...").

Credits: Tejido Urbano (c) Gobierno de la Ciudad de Buenos Aires, CC-BY-2.5-AR.
Google Open Buildings 2.5D, CC-BY 4.0. FABDEM, CC BY-NC-SA 4.0.
Map (c) OpenStreetMap contributors.
Aircraft: adsb.fi (https://github.com/adsbfi/opendata#terms), airplanes.live
(https://airplanes.live/api-guide), The OpenSky Network
(https://opensky-network.org/about/terms-of-use), adsb.lol (ODbL,
https://opendatacommons.org/licenses/odbl/).
airports.csv: OurAirports (https://ourairports.com/data/) and EGM96 geoid heights
(NGA), both public domain.
Leaflet is bundled under static/ (see static/LEAFLET_LICENSE).
