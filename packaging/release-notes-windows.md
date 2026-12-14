Mission check and live telemetry map for INAV aircraft, for Windows 10 and 11 (64-bit).

**Planning aid only, not collision avoidance.** Building data is incomplete and misses wires, masts, antennas, cranes and trees.

### New in VERSION

- Line-of-sight checks show where terrain is missing. Older saved checks open with a coverage notice and can be checked again.
- Saved missions keep the original document and selected mission. Rechecking after changing the ground grid or downloaded areas uses the updated data.
- Each browser tab shows progress for its own line-of-sight check. Progress polling stops when the check finishes.
- Telemetry handles delayed GPS fixes across arming and disarming. Replay uses the home rule saved with the recording. An incomplete ADS-B report from a second provider no longer hides a usable position.
- Uninstalling from a custom folder named `uavmap` preserves unrelated files in that folder.

### New in 0.572

- **Roof height under the mouse, offline in downloaded areas.** 0.571 asked Earth Engine first, so in a downloaded area it still went to the internet (and offline it waited for an answer, or showed nothing when the app started without internet). Now a downloaded area is read from this computer first: no internet, at once ("top" = highest point of each 4 m square: the roof, or the surface where there is no building). Outside the areas Earth Engine is asked as before; with no answer the tip says so and the app does not ask again for 30 s.

### New in 0.571

- **Re-checks after a waypoint edit in seconds, not minutes.** The route check read the buildings again for every 2 m of route: on a long route it could take minutes (a field test: 224 s). It now reads them once per 200 m piece and tests all samples at once: the same numbers, about 10x faster (27 km of route: 6.5 s -> 0.6 s). After an edit, the route samples and line-of-sight rays away from the edited waypoints are reused from the check before, so only the legs next to the edit are worked out again (test: line of sight 14 s -> 2 s). The terminal shows what was reused, worked out locally or asked from Earth Engine ("Route check times", "Line of sight times").
- **Re-check delay in the page:** "Re-check N s after a waypoint edit" under Calculation precision (`config.ini [waypoints] recheck_delay_s`).
- **Moving waypoints in flight:** WP1 can be dragged when home is on it (the home icon used to catch the mouse). A waypoint moved near the UAV is no longer taken as passed at once (the card used to jump to the next one): the card holds on it until the UAV has reached it and left it. ◀ ▶ on the next-waypoint card hold it on another waypoint, A goes back to automatic. A check of the same mission after an edit keeps where the UAV is in it.
- **Target (e.g. a drop zone):** right-click the map to place an orange target, or ⌖ on the card to place it where the UAV is now. While it exists the card shows the distance and direction to it, and within 50 m the approach scope is centred on it. Drag it to move it, right-click it or ✕ to remove it. It is not part of the mission (no re-check, not saved in the file).
- **Roof height under the mouse with Open Buildings** (it showed only city data): asked from Earth Engine once the pointer stops.
- The "Worst for radio" list starts open.
- The telemetry panel explains INAV's disarmed texts: `!ERR` = INAV refuses to arm (hover it for the usual reasons; the OSD or the CLI command `status` says which), `WAIT` = waiting for GPS, `OK` = ready to arm.

### New in 0.57

- **Long routes: far less memory, and faster.** The line of sight of a 25 km route used 4.7 GB of memory, and on a 50 km route the app was closed for running out of it. Now 25 km takes about 0.9 GB and 50 km about 1.3 GB. Results are also kept and sent in a smaller form (half the numbers): building the height profiles takes about a quarter of the time (25 km: 21 s -> 5 s) and the page gets half the data or less (25 km, outside the city data: 438 -> 92 MB). Measured with made-up heights. Results are the same as before, and missions saved by older versions still open.
- **Fixed: a saved mission opened without its line of sight** (since 0.5). The line of sight was saved, but the page said "No saved line of sight" and Calculate now had to load it again. Now it opens with the mission.
- **Fixed: telemetry could stop until the app was restarted.** One battery message from the radio that was a byte short stopped the telemetry reader. Short messages are now skipped, and after any error the reader starts again.
- **Earth Engine daily limit:** if your Cloud project has a daily Earth Engine limit (Cloud console, Quotas & System Limits), the app no longer spends about 8 minutes trying again once it is used up: it says so at once. It resets the next day, or raise it there.
- Windows: a check could fail when an old draft was cleaned up while it was being sent to the page.

### New in 0.56

- **Downloaded areas: long flights without the Earth Engine wait.** Building data box, *Downloaded areas*: **This mission's area** (home and route + 500 m) or **Draw a box** (drag on the map) downloads Open Buildings and ground heights for that box once, and keeps them on this computer. Route checks and line of sight inside it are then worked out locally: 2,000 rays of 6 km in about 2 s instead of minutes of Earth Engine, and offline too. Up to 1,000 km² per area; the size and download size show before you confirm; ✕ removes one. Earth Engine reads Open Buildings at 2 m and keeps the highest value of each 4 m pixel, so an area is never lower than Earth Engine. `python3 areas.py compare MISSION_FILE` compares one with Earth Engine.
- **Downloaded areas on the map**: a switch under *Map shows* (`config.ini [map] show_areas`, off by default) draws them as dashed boxes with their names; hover a name for its details, click it to zoom. While choosing a new box they always show.
- **Uninstalling now removes everything** uavmap made: the program, the data folder (`%LOCALAPPDATA%\uavmap`: settings, city data, missions, recordings, downloaded areas), temporary files, and, if you say yes, the Earth Engine sign-in. Back up `%LOCALAPPDATA%\uavmap` first if you want to keep any of it. Updating keeps it all, as before.
- **Fixed: "Too many concurrent aggregations" from Earth Engine stopped long checks.** Each ray outside the city data is one aggregation in Earth Engine, which has a fixed limit on how many run at once. The route check and the line of sight now share one limit (`config.ini [performance] ee_parallel`), and a "too busy" answer is no longer an error: the app sends fewer requests at once, waits (2 s, growing to 1 min) and tries again, and splits a big request in half if needed. The terminal says when this happens.
- **Fixed: aircraft networks showing "no data" and "limiting requests".** Two of the three free networks changed their rules in late 2026:
  - **airplanes.live** now answers only computers that feed it a receiver's data (others get "403 Forbidden"). It is no longer asked by default. If you feed airplanes.live, add it back in `config.ini [adsb] sources`. If it refuses, the status box says "refused (403)" and why, and it is asked again only every 30 minutes.
  - **adsb.lol** now allows 500 requests a day per computer without a key. Asked every second, that ran out in 8 minutes and every answer after that was refused until midnight UTC. It is now asked only as often as its allowance lasts the day (about every 3 minutes; the status box shows the pace and how many are left), and after "used up" it waits for the reset. A free key (https://www.adsb.lol/mmb) in the new `config.ini [adsb] adsblol_api_key` raises it (1,000 a day, or 7,200 for feeders: about every 12 s). The key goes only to adsb.lol and never to the page.
  - adsb.fi is unchanged: asked every second, it gives the live picture.
- **New: a third network, the OpenSky Network** (no account; its own receivers, so it can see aircraft the others miss), asked with adsb.fi and adsb.lol. Without an account it allows 400 requests a day per computer and its positions change every 10 s, so it is asked only as often as what is left lasts until it refills at midnight UTC (about every 1-4 minutes) and fills gaps rather than giving a live picture. A config.ini on an old default `sources` gets `adsb.fi, adsb.lol, opensky` once at the first start (a list you chose stays). OpenSky data is for non-commercial use.
- adsb.lol is paced the same way: what is left of its allowance is spread until its reset, so a short session gets answers more often than one every 3 minutes.
- After repeated errors a network is asked less often (5 s, 10 s, 20 s... up to 10 min) instead of every 5 s.

### New in 0.551

- Quieter start in the terminal: the config.ini values are no longer printed (at start and on every change), and the `open http://127.0.0.1:8766` line comes last, in bold green.
- **Tracing is off by default** (`config.ini [debug] trace = no`): the app no longer writes a log of everything the page does to `logs/`. A config.ini still on the old default (yes) is turned off once at the first start; set it back to yes to track down a problem. Flight recordings stay on.

### New in 0.55

- **A third aircraft network: adsb.lol** (free, no account), asked with adsb.fi and airplanes.live; each has its own volunteer receivers, so together they see more. Hover the status box on the map: how many aircraft each network sends, and how many only it does. A config.ini still on the old default gets it once; a list you chose stays. Each network is now asked for at least the display radius (a display radius raised alone used to show only the fetch radius).
- **Aircraft labels no longer jump against their icon.** The icon glides by fractions of a pixel, but the number was drawn on whole pixels, so it stepped a pixel at a time beside the gliding icon, most visible zoomed out. Icon and label now move as one picture.
- **Files with several missions.** INAV files can hold several missions (each ends with flag 165). The route check used to join them into one route, with a leg from the end of one to the start of the next that is never flown. Now one mission is checked and edited at a time: a menu under the file chooser picks it ("Mission 1 of 2"). Save still writes the whole file.
- **Quick edits no longer pile up line-of-sight calculations.** The page works the line of sight out again after each waypoint edit, and the older calculations ran on to the end, all at the same time, for nothing. Now a newer one from the same page stops the older one within a moment. Three edits 1.5 s apart on a 22 km route: answered in 11 s instead of 18 s.
- **Saved missions no longer pile up while you edit.** Each waypoint edit re-checks the route, and every re-check was saved for good (a 16 km route: about 4 MB each) and listed. Re-checks while editing are now drafts, marked "(edited)" in the list: only the newest 20 are kept (opening one keeps it). Missions you open are kept as before. The list opens faster: it reads a small summary of each, not every saved check.
- **Long routes are much lighter in the page.** The route is drawn as one line per colour stretch (a 22 km route was 22,000 map layers, now about 300), the line of sight is kept as compact numbers (page memory for that route: 656 MB -> 175 MB) and sent half as big, and the radio numbers of each ray are kept between redraws: a redraw went from about 0.8 s to under 0.1 s. Results are the same as before.
- **Fixed: the app stopped answering after a long session with building data.** Every request that read the building data (a roof height when the pointer stops on the map, the Building data box, route checks) left the database file open. After about 1,000 of them the app ran out of files: roof heights stopped and the page could fail to load. Each request now closes its own.
- **Line of sight about twice as fast on a 2-core computer, more with more cores.** The slow parts now run on several processor threads: finding the buildings along the rays and the height profiles (which also work on many rays at once now: about 1.8x faster even on one core). Earth Engine requests (outside the city data, and the route check) go 4 at a time. The results are exactly the same as before (checked ray by ray). New settings in `config.ini [performance]`: `threads` (0 = one per core, up to 8; 1 = as before) and `ee_parallel` (4; 1 = as before). Measured on a made-up city of 40,000 buildings, 16 km route, 2 cores: 8.2 s -> 3.9 s.
- **Automatic precision** replaces Low, Mid, High and Extreme: a ray every 2 m (adaptive) on the whole route, whatever its length (up to 100 km). The number of rays follows the route length, so a 16 km route no longer gets rays further apart on the default level. Only a check too big for memory (over 50 million steps along the rays) gets rays further apart, just enough to fit, and the page says so. Custom stays. Missions and scripts with the old names open Automatic; `run_auto.sh` is the new start script (`run_mid.sh` still works, `run_low.sh`, `run_high.sh` and `run_extreme.sh` are gone). Long routes take longer than they did on Mid: the time estimate under the menu shows it.
- **Icon update rates in `config.ini [map]`**: `aircraft_icon_rate` (times a second the aircraft icons move while gliding; 0 = every screen refresh, as before; it was `[adsb] animation_fps`, your value is carried over) and `uav_icon_rate` (your drone's icon, at most this many times a second, default 30; it moves on each new GPS position). The drone icon no longer waits for the clearance box and graph (`[telemetry] map_max_rate`, 10 a second), so it follows a fast GPS more closely. config.ini gets the new settings listed once at the first start (the old file is saved as config.ini.bak).
- **Aircraft no longer jump while gliding.** A new report usually puts an aircraft a few metres (sometimes tens) from where its glide had it: a turn, a speed change, the two networks' timing. The icon used to jump there, sometimes backwards; now the difference is blended out over one second (`config.ini [adsb] smoothing_ms`, 0 = jump as before; a difference over 1 km still jumps). In a test with a turning aircraft and noisy reports, the biggest move in one screen frame went from 44 m to 2 m, and no frame moves backwards.
- **Aircraft update about every second again**, also with the real networks' answer time: each network is asked every second counted from the start of each request (was: a second after each answer, so a 0.6 s answer made it 1.6 s). The connection to each network stays open between requests (no new encrypted connection each time) and answers come compressed. The networks are asked a third of a second apart, so the map gets a new answer about three times a second. The status box (hover it) shows how long each network takes to answer.
- The ADS-B position estimate diamond appears at map zoom level 17 and above. It still leads the displayed aircraft by 330 ms by default.

### New in 0.51

- **Line of sight: a ray every 2 m** (was 5 m) in every precision level, on 2 m route samples; steps along each ray stay 5 m. About 2.5x more rays, so the ray part of a check takes about 2.5x longer (adaptive rays still drop the ones that cannot matter). Missions checked before are checked again with the new spacing. Custom keeps its own values in `config.ini [custom_preset]`.
- **Aircraft icons grouped by size, like FlightRadar24.** Every type in the ICAO aircraft database gets an icon from its class and wake size: helicopter, light, twin_prop, **four_prop** (C-130, A400M, Dash 7), small_jet, airliner, heavy, **quad_jet** (747, A340, A380). New: **glider**, **balloon**, **drone** and airport **ground_vehicle** icons from the ADS-B category. A type that is not known gets its icon from the ADS-B size category (A1 light ... A5 heavy); with neither, an **X** instead of a diamond. New size settings in `config.ini [adsb]` (`four_prop_size_px`, `quad_jet_size_px`, `glider_size_px`, `balloon_size_px`, `drone_size_px`, `ground_vehicle_size_px`), added once at the first start.
- Fixed: the helicopter rotor and the radar and target icons were painted in the outline colour (dark, almost invisible at map size); they are now drawn in the icon colour.
- Fixed: after **Load demo flight**, the app started on the demo replay every time, because the demo was saved as the telemetry source. The demo is no longer saved: the next start comes back to your radio. If an older version saved the demo, the app starts on the default source (USB) once: choose your radio again in the Telemetry box.

### New in 0.523

- **More aircraft: airplanes.live as a second source.** adsb.fi and airplanes.live are asked in parallel, each once a second with its own limits. Each network has its own receivers, so together they see more aircraft. An aircraft seen by both is drawn and counted once, with the newest position. `config.ini [adsb] sources` (default `adsb.fi, airplanes.live`); the status box shows each network. `config.ini` gets the new line once at the first start (every value kept, old file saved as `config.ini.bak`).
- Fixed: on Windows, closing or reloading the page printed `ConnectionAbortedError` (WinError 10053) tracebacks in the console. These are normal and are now ignored quietly.

### New in 0.522

- **Waypoint altitude marker, two behaviours** (`config.ini [horizon] marker_mode`): **normal** (default) shows the altitude of the next waypoint, the one in the next waypoint card, only while the flight mode is WP. **strg** is the behaviour up to 0.521: always shown in any flight mode, closest waypoint then the next as you pass it. `config.ini` gets the new line once at the first start (every value kept, old file saved as `config.ini.bak`).

### New in 0.521

- The Windows installer includes the ICAO aircraft database. On a fresh install, UAVMap can use it to select ADS-B aircraft icons without a manual file copy.

### New in 0.51

- **Load demo flight** (button at the bottom of the left panel): replays a recorded 5-minute flight over Palermo (Buenos Aires) with its mission, through the same telemetry panel as a real flight. Climbs and steep descents between waypoints show the vertical speed bar and the magenta waypoint altitude marker at work; WP3 needs a faster descent than the aircraft can do, so it arrives high. Telemetry switches to Replay (play / pause, speed, timeline); choose your radio again in the Telemetry box when done. The mission is in `demo/demo_flight.mission`: **demo only, inside Aeroparque controlled airspace, do not fly it.**
- `test/fake_flight.py --ground M`: ground height at the arm point (m above sea level).

### New in 0.5

- **Line of sight at 5 m along the whole route.** Every precision uses 5 m route samples, a ray every 5 m and 5 m steps along each ray (0.45 placed obstacles in the middle of a ray to within 25-150 m). The levels differ by the route length they keep at that detail: **Low 5 km, Mid 10 km, High 15 km, Extreme 25 km**, and **Custom** with your own numbers in `config.ini [custom_preset]`. A longer route gets rays further apart, smoothly, and the page says so.
- **Adaptive rays:** seen from home, a high or far aircraft hardly moves and buildings can only reach the first part of the line; a low or close one sweeps across the city. Rays are placed where the line moves more than 5 m sideways or 1 m up/down where buildings can reach it: 2-4x fewer rays on high flights, every 5 m on low ones. Tested against a ray every 5 m: never more than 0.5 dB more optimistic. `config.ini [performance] adaptive_*`.
- **No Earth Engine inside the city data:** ground heights come from the city ground file on this computer, so city missions are checked faster and also offline (`[earthengine] inside_city = local`; `earthengine` = as before). Open Buildings is then not checked inside the city.
- **Graphics card (optional):** the rays can run on an NVIDIA, AMD or Intel graphics card through OpenCL, or OpenCL on the processor; plain processor maths otherwise. Same results as before. `[performance] ray_device`. See docs/GRAPHICS_CARD.md.
- **Time estimate and countdown:** the line under the precision menu shows the route, the rays and how long the check should take on this computer; while it runs, how long is left.
- **Line of sight on/off:** a box next to the precision menu; off = route check only, **Calculate now** works it out later. `--no-los` for one run.
- **Several building datasets:** import a file *added below* the data you have; where two cover the same place the higher one is used, and at its edge the lower one fills gaps. Arrows change the order. `build_city.py FILE --add`.
- Line-of-sight results are about 10x smaller (compressed, only the runs of equal height).
- Fix: a route just over a precision's length no longer got half the rays.
- `config.ini` gets the new settings once at the first start (old file saved as `config.ini.bak`). Missions checked before 0.5 still open; checking them again gives the 5 m result.

### New in 0.45

- **config.ini lists every setting**, in order, each at its default, with a README at the end: a map of the file and a note on every setting. All ADS-B settings are in it now (fetch and draw distance, altitude limit, ground traffic, timing, icons, labels, logging). A config.ini from an older version is put in this order once at the first start: every value you set is kept, settings this version does not use are kept at the end of their section, and the old file is saved as `config.ini.bak`.
- **Aircraft update every second** (was every 5 s; the most adsb.fi allows) and the page shows each update within 0.25 s: positions on screen are about 1 s old instead of about 3 s. A config.ini from before keeps its old values: set `live_refresh_ms = 1000` and `refresh_ms = 250` in `[adsb]` (config.ini box at the bottom of the panel, then Save).

### New in 0.4

- **Aircraft on the map (ADS-B):** real aircraft around an airport, from adsb.fi. Set the airport in `config.ini`, `[adsb] airport`: ICAO or IATA code (default `SABE`, Aeroparque; `SAEZ` for Ezeiza). The round ✈ button above the theme button turns them on and off (saved in `config.ini`; off = nothing asked from adsb.fi). Default: within 10 km, below 3,000 m, ground traffic hidden. Between updates each aircraft moves along its track at its ground speed, redrawn on every screen refresh; the next report puts it right. Labels: bearing from your drone to the aircraft, and height in metres above sea level (from the aircraft's GNSS altitude; `GND` on the ground). Old positions dim, then disappear. A small box shows the status (coloured dot), the airport (click it to fit the area) and the radius; its **A** button turns the gliding on and off. Information only: many aircraft and drones send no ADS-B. adsb.fi data is for personal, non-commercial use.
- `--demo --adsb-demo` shows three fictional aircraft; `--adsb-live LAT LON` watches a fixed point instead of the airport.
- **Altitude tape:** a magenta marker shows the altitude of the waypoint ahead, also in the pop-out panel.
- **Faster live updates:** the telemetry panel follows the flight data (10-30 a second); distance to the next waypoint and the approach scope up to 30 a second, the map up to 10. Upper limits for slow computers in `config.ini [telemetry]`.
- **Battery colour by charge left**, corrected for the load (Molicel P42A curve). Pack in `config.ini [battery]` (default 6S2P).
- **Options panel:** choosing a mission file checks it at once (no more text box or Analyze / Fit / Clear buttons). At the bottom: Building data, then **config.ini** in an editable box (Save writes it; a file with a mistake is refused). The Home and Margin boxes fit on one line.
- Fix: on missions that end back at home, the next-waypoint card no longer jumps to the wrong waypoint.
- Test tools: a 2 km close-waypoints mission with a slow fake flight, and a map speed test (Leaflet vs MapLibre GL).

### Install

Download `uavmap-VERSION-windows-setup.exe` below and run it. No administrator rights needed.
The installer is not signed, so Windows may show "Windows protected your PC": click **More info** → **Run anyway**.

- **uavmap** (Start menu / desktop): starts the app and opens it in the browser. The first time it asks for your Earth Engine Cloud project ID (Enter skips it).
- **uavmap - Earth Engine sign-in**: sign in once, to check new missions.
- **uavmap data folder** (`%LOCALAPPDATA%\uavmap`): `config.ini`, city data, missions, recordings, downloaded areas. Kept when you update; **uninstalling deletes it** with everything else uavmap made (it asks before removing the Earth Engine sign-in, which other Earth Engine programs share).
- Windows Firewall asks once: allow it, for telemetry over WiFi (UDP).
- Radio over USB: pick the radio's COM port in the page (Device Manager → Ports shows which one).
- Building data: in the page, **Building data** → **Import file** (Buenos Aires: tejido.zip from BA Data) ([docs/BUILDING_DATA.md](https://github.com/Gorrex666/uavmap/blob/main/docs/BUILDING_DATA.md)).

First Windows version: tested by the build on GitHub's Windows machine (self-test, demo mode, silent install), not yet with a real radio. Please report problems in Issues.
