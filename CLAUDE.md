# uavmap: notes for Claude

Local web app (Python standard-library HTTP server + plain JS/Leaflet page; since 0.602 also a standalone version with
its own window, in C, which does everything the page does (0.602, the user's choice: "really standalone"): the user wants both, for each system, in every release) for INAV
aircraft: checks a `.mission` route against buildings and ground heights, and shows
live CRSF telemetry straight from an EdgeTX/ELRS radio. Made for Buenos Aires.
User docs: README.md (GitHub page: short, essentials only, the user's choice, stays at the top); all manuals and text docs
in `manuals/` (the user's choice): MANUAL.md (the manual, for people who
don't like to read: pictures, small tables, few words; keep it that way), DETAILS.txt (everything, was README.txt:
new details go here), FIELD_INSTALL.txt, EARTH_ENGINE.md, BUILDING_DATA.md, ADAPTIVE_RAYS.md. All of them describe the current version only: no "since 0.5", no "as before"; what changed goes in CHANGELOG.md (the user's choice, Dec 2026). The version number at the top of MANUAL.md and DETAILS.txt goes with every release. Pictures in manuals/img: the app with made-up buildings and test/fake_flight.py, made by
`test/manual_pictures/` (`make_city.py`, then `pics.js`, `window_pic.py` and `video_pics.js`; how: at their top); take them again when the screen changes. The made-up city lies in the
Atlantic: the pictures show coordinates, never a real place (the user's choice, Dec 2026).

## Run and test

- Install from nothing (users): `wget -qO- https://raw.githubusercontent.com/Gorrex666/uavmap/main/packaging/linux/1install.sh | sh`
  (clones or updates ~/uavmap, then runs it; `packaging/linux/1install.sh`: keep it working both piped and inside a folder; it finds the app two folders up;
  a building file given to it is taken by its full path before anything else. `1pack.sh` (refuses while uavmap answers on 8766: its files change;
  writes `.part` first), `install_launcher.sh` and the CI's `check-install.sh` are there too; test/test_linux_scripts.py; `2video_setup.sh` (0.600: setup, `check`,
  `undo`, `update`; builds kp_live in ~/kepyur (or where `config.ini [video] kepyur_folder` says; `KEPYUR_DIR` sets both) and gives the user the RTL8812BU card; offered by 1install.sh step 6/7, which first runs
  `update`: a kp_live it made from an older patch (`.made-by-uavmap` = commit + cksum of the patch) is built again; the app says so too,
  `video_feed.outdated()`; test/test_video_setup.py).
  The Earth Engine project ID lives in `config.ini [earthengine] project`, picked up without restart.
- Setup: `python3 -m venv .venv && .venv/bin/pip install earthengine-api shapely pyshp pillow numpy`
- No accounts, no radio: `.venv/bin/python app.py --fake-obstacles --demo`, then open http://127.0.0.1:8766
- Real data: `./run.sh` (one launcher, 0.599; Custom precision is chosen in the page and kept in localStorage `uavmap-preset`). The Earth Engine project ID comes from
  `--project`, `UAVMAP_PROJECT`, `config.ini [earthengine] project` or the old `project_id.txt`
  (all git-ignored; never commit an ID). `ee_setup.py` resolves it, explains Earth Engine errors
  and checks every dataset (`python3 lib/ee_setup.py`). `init()` runs Earth Engine's start in a thread and gives up
  after `INIT_TIMEOUT_S` (a network that did not answer hung the app at start, Dec 2026), never two at once;
  `prefer_ipv4()` (app.py, first thing) puts IPv4 addresses first in this process (a broken IPv6 route).
  test/test_ee_start.py.
- Fake radio over WiFi: start the app with source "Radio over WiFi (UDP)", load
  `test/dummy_mission.mission`, then `python3 test/fake_flight.py`.
- Standalone version: `./run.sh --window` (with `--fake-obstacles --demo` too). After every change in `native/window`:
  `python3 native/window/build.py linux-x86_64` (needs `pip install ziglang==0.17.1`, cmake, X11 headers: at its top) and
  commit `native/uavmap-window-linux-x86_64`: the program carries a sum of its sources, one made from others is not started.
- Line of sight engine: `python3 lib/fast.py build` after every change of `native/fast.c` (and commit
  `native/fast-linux-x86_64-64bit.so`: the library carries a hash of its source, an old one is not used);
  `test/test_fast.py` compares it with numpy and shapely; `UAVMAP_NO_FAST=1` runs anything without it. The
  self-test in `packaging/windows/uavmap_win.py` compares rays.py with shapely (run `selftest()` directly to check).
- Checks: `python3 -m py_compile *.py lib/*.py test/*.py`, `sh -n *.sh packaging/linux/*.sh`, `node --check static/app.js`,
  the tests (`python3 -m unittest discover -s test`, `node --test test/test_*.js`),
  then start the app in demo mode.

## Layout

All Python files except `app.py` (which starts the program and puts `lib/` on the path) are in `lib/`, with
`airports.csv` and `icao_aircraft.json` (`paths.LIB`; the user's choice, 0.599: a clean top folder). Run their tools as
`python3 lib/NAME.py`. Tests and the tools in test/ import `test/libpath.py` first.

- `app.py`: HTTP server and `/api/*` routes, start-up, Earth Engine init (through `ee_setup.py`)
- `ee_setup.py`: Earth Engine project ID (config.ini), plain error messages, dataset check; used by
  app.py, packaging/linux/1install.sh and the Windows launcher. Add new Earth Engine datasets to its DATASETS list.
- `native/fast.c` + `fast.py` (0.580): the heavy loops in C, loaded with ctypes (no Python headers, so one file
  per system works with every Python): `uf_rays` (buildings along the rays, ground, the three tables),
  `uf_reach` / `uf_select` (adaptive rays), `uf_full_city`, `uf_strips` / `uf_near` (route check), `uf_area_rays`
  (downloaded areas), `uf_area_route`, `uf_line_cuts` (buildings cut by the route line: the plain cases, the others
  are named in `ask` and cut by shapely), `uf_roof_grid`; since 0.601 `uf_rings` / `uf_fill` (map squares: the pixels of Pillow's
  `polygon()`, compared with Pillow itself in test/test_packed.py), `uf_geojson` / `uf_shp` / `uf_column` / `uf_buildings` (building
  import), `uf_highs` (what the page needs to leave out blocks of steps). Neighbouring rays are looked at in bundles, tallest building
  first (0.587); ground heights four at a time, exactly one by one near a cell's edge. The same arithmetic in the same
  order as the numpy code, which stays as fallback and
  reference: change both, the results must be equal to the last digit. Called in batches on threads (ctypes frees
  Python's lock). Only SSE2, no `-ffast-math`, no FMA (processors of 2006). The struct sizes are checked at load.
  64-bit Linux: in the repository; Windows: built in the workflows (`uavmap.spec` refuses to pack without it); other
  systems: packaging/linux/1install.sh compiles it when there is a compiler.
- `native/window/` + `window_app.py` (0.602): the standalone version, what each C file does: `native/window/README.txt`. SDL2
  (downloaded by build.py, checked) and PlutoVG (in the repository), drawn in memory, only what changed goes to the screen, no graphics
  card, SSE2 only. It asks app.py for everything over 127.0.0.1, like the page: `/api/window?rev=` (state and what is open, every second or
  two), `/stream?window`, `/basemap/`, `/roofs/` (map squares from the internet, kept in `DATA/map_squares`, `Squares`), `/video/stream`.
  Rules, numbers and looks are the page's (app.js, panel.js, adsb.js): **a change in the page's flight part goes into the C file too**, and the
  user's choices for the page (video, HUD, mouse, route line) hold there; test/test_window.py compares the numbers (test/window_page.js
  runs the page's) and the aircraft shapes, and flies it without a screen (`--steps FILE`).
  **It must never need or open the browser** (the user's choice, 0.602; only the Google sign-in, and `browser_instead()` when no window is
  possible): a new feature of the page goes into the window in the same release.
  Missions (0.602): `edit.c` = the page's editor: every edit goes to `/api/mission_edit` (one at a time, a queue; `op: read` gives the waypoints of
  a mission that is opened, with `action`, `p1`, `p2`), re-check, `/api/mission_export` for Save. `UNSAVED` = changed and not saved: a mission of the page is asked about first.
  What a poll brings is not taken when this window sent its own view since it was asked (`shares`): an older mission of its own came back (0.603).
  A steps file waits for the answers by itself (`edit_busy()`); test_window.py `SlowTest`: a slow computer.
  The rays of a line of sight come in the order they were worked out (reused ones first, then city, areas, Earth Engine): find them by their
  sample, as the page does (`los_in()`; 0.602 took it for a damaged file after every edit). `--fake-obstacles` hides such things (nothing is saved,
  linked or reused): `test/pretend_ee.py` = the app with made-up answers of Earth Engine behind the real code; test_window.py `RealTest`, `SlowTest`.
  Steps for it: `told FILE` (what it says, once all is worked out), `wp N`, `wpdrag N DX DY`, `twice X Y`, `wptwice N DX DY`, `save FILE`.
  `own.c` = the extra windows: video (`video.c`), flight panel (`panel.c`: two `Face`s, on the map and in its window, as static/panel.html; steps `panel FILE`, `panelsize W H`).
  A closed one still says "hidden" after it is gone: main.c takes only events of the main window's own number (else its panel had no video).
  Left panel (0.602, the user's choice: the same menu in both): `side.c` + `form.c`, `data.c` (building data, areas), `vidset.c` (video receiver):
  the page's sections, names, order and looks. **A change in the page's left panel goes there too**; the test looks for every name of
  index.html in the C files. `press A_NAME ARG` in a steps file clicks a button wherever it is.
  `View` = what is open, `DATA/view.json`: the page sends it (`shareView()` in app.js, `POST /api/view`), so a mission checked in the
  browser shows in the window, and `/#window` opens the page with what the window has (`openView()`). `app.py --window` starts the window
  at once and ends with it (`run()`; an open page does not keep it running, another window does: the user's choice); a second start only opens a window for the uavmap that runs;
  no window possible: the browser (`browser_instead()`).
  Nothing may stay behind: `stop_pools()`, `END_S` (the end waits for nothing longer), and every process the app starts calls
  `city.end_with_app()` first (it ends when the app is gone, also killed); test_window.py `EndTest`.
- `los_profiles.py` (0.580): a line of sight result. One height per `bin_m` step, whole decimetres in 2 bytes (4 over
  3,276.7 m), `GAP` = no terrain; tables city / ob / max, the last two only for rays where they differ (`own`).
  `high` (0.601, only with the library) = the highest of every 16 steps, as `BLOCK` in app.js; without it the page looks itself.
  `Block` = some rays worked out together, `Profiles` = the result, `pack()` = the bytes of the file and of the
  answer (`"v": 4`, layout in its docstring; the page: `losFile()`), `encode()` = the numpy way to make a Block.
- `route_file.py` (0.587): a route check's samples as columns (`Points`; `pts[i]` gives the dict of before, with its `strip`),
  nan = no data. `pack()` = the bytes of `missions/<stem>.check` and of the answer to the page (`checkFile()` in app.js),
  `plain()` = lists of dicts for tests. Checks saved before (`<stem>.json`) still open (`app.read_check()`); the oldest ones
  (only `obs` per sample) go to the page as they are. No strips in the file: page and server work them out from the neighbours.
- `analysis.py`: mission parsing, route sampling, obstacle and line-of-sight checks. PRESETS AUTO and CUSTOM:
  2 m route samples and rays, 5 m `bin_m` steps along rays. AUTO keeps that on any route (`full_km` = `AUTO_KM`,
  100); `fit_work`: `make_rays()` spreads rays just enough to stay within `WORK_LIMIT` (info `widened`) instead
  of refusing. The old LOW/MID/HIGH/EXTREME (and LITE...) map to AUTO (`OLD_NAMES`);
  CUSTOM and the adaptive settings come from config.ini on every check (`preset_values()`, `P.values()`; pass
  the values, never just the name, to anything in another process). Inside full city coverage the ground comes
  from the city ground file (`inside_city_local()`, `local_route()`, `local_ground_bins()`); only the rest goes
  to Earth Engine (`query_route(only=...)`, `query_los_ee()` in chunks of `EE_CHUNK`, fixed bins). `make_rays()`:
  rays by distance, adaptive (danger reach: roof + Fresnel + 2 m vs the line; manuals/ADAPTIVE_RAYS.md).
  `samples()` gives the route as arrays (`Samples`; `pts[i]` is a dict), `sample_route()` the list of dicts of the route
  check. `planned()`: the rays of a check (`plan_check()`: chosen samples, ends, lengths, `kind` LOCAL / AREA / EE), made
  once for the line of sight and the estimate the page asks for at the same moment. `line_of_sight()`: Earth Engine
  answers first, then `work()` per batch of rays (`batches()`, `run_parallel()`, `[performance] threads`; it passes the
  thread-local precision `P` to the workers): `fast.rays()`, or numpy: `local_ground_bins_many()` +
  `build_profiles_many()` (a Block) with the buildings of rays.py; `build_profiles()` / `local_ground_bins()` are the
  one-ray references for the tests. app.py sends the result from memory (`NewLos`) while `save_los()` writes
  `missions/<stem>.los.gz` (`unsaved` until then); a saved one goes out as it is (`LosFile`). `<check stem>.los-link` ties a
  route check to its line of sight (`/api/mission/<id>` says `has_los`, `/api/mission_los/<id>` sends it). Files of
  before (`.los.json.gz`, text, v1-v3) are sent as they are and read by `unpackLos()` in the page. `clear_missions()`
  (`/api/missions/clear`, 0.587; button Clear all): removes all of these and what is in memory; a file still being written is dropped.
  Earth Engine chunks go `ee_parallel` at a time. Every Earth Engine request goes through `ee_call()`: one `EE_LIMIT` for the whole app (route + line of sight), halved on busy answers ("Too many concurrent aggregations", 429) and tried again (`EE_WAITS`), growing back on success; `ask_split()` halves a ray chunk that stays busy (down to `MIN_EE_CHUNK`). test/test_ee_busy.py.
  test/test_threads.py checks the batched results equal the one-ray functions. A newer `/api/los` from the same
  page (`page` = the page's id) stops the older one: its progress callback raises `analysis.Stopped` (409),
  checked between stages, Earth Engine chunks, profile batches and rays.py batches (`tick`). `estimate()` + `DATA/timing.json` for the page's time estimate.
  Reuse between checks (0.571): `ROUTE_MEMO` (Earth Engine route answers per exact sample strip, `route_from_ee()`)
  and `LOS_MEMO` (finished rays, (Block, number), per exact home + ray end, `los_memo_ns()` = every setting and data version
  they use) are in-memory `Memo`s (oldest dropped); after a waypoint edit only the legs next to it are worked out.
  Never for made-up heights (`fake`). Checks that reused rays are not used to learn the speed (`record_timing`).
  test/test_reuse.py: reused results equal a fresh check. `add_city()` uses `tallest_near()`: `fast.strips()`, and
  `CITY.strip_max_many()` for the few samples with a building within 2 cm of the corridor's edge (or for all without the
  library): the same numbers as `strip_max()` one by one (test/test_strip_many.py). `forget()`: drop everything kept in memory. `ob_at()`: Open Buildings at one point for the mouse readout
  (`/api/ob_at`): a downloaded area first (`areas.at_point()`, offline), else Earth Engine (`OB_EE_TIMEOUT_S`,
  then no new tries for `OB_EE_PAUSE_S`). The page reads areas also when the map has no Open Buildings layer (offline start).
- `rays.py`: city buildings along all rays at once (0.5): packed outlines + grid index (`Edges`, `DATA/city_edges-<data>.bin`:
  whole 1e-7 degrees, neighbours next to each other, mapped not read, so it takes hardly any memory; bump `LAYOUT` when the
  arrays change; a file per data, because Windows cannot replace a mapped one; `Edges.tight()` is the index fast.c walks).
  `odd` = several rings or crossing itself: those still go through the database and shapely. `city.packed()` gives the map
  squares (`tile_png()`, also in the worker processes) and `City.decode()` the same outlines; without the file, both use the
  database: same pixels, same polygons (test/test_packed.py); Liang-Barsky clip per (ray, building): in fast.c (`auto`, `cpu`),
  else numpy (`ray_device = cpu`; the graphics card option, OpenCL, was removed in 0.599, the user's choice: `gpu` in an old config.ini becomes `auto`). Must give the same buildings as `City.ray_profile()` (shapely, kept as `ray_device = shapely`).
  With numpy, `pairs()` groups and `clip_numpy()` batches run on `threads` threads.
- `los_settings.py`: `[earthengine] inside_city`, `[performance]`, `[custom_preset]` from config.ini, re-read when
  the file changes; bad values are clamped / defaulted with a warning, never an error. `set_option()` writes one.
- `build_city.py`: imports building data (.zip/.shp/.geojson(l), WGS84-compatible datums) into
  `city_buildings.sqlite`: `inspect()` lists the number fields and guesses height/floors (the page
  shows them to confirm), `build()`, `--download-ba` for Tejido Urbano; `job()` runs it for the page.
  Several datasets: one database each in `DATA/city_sources/` (+ `list.json`, highest first), merged into
  `city_buildings.sqlite` by `merge()` (per coverage square the highest wins; at its edge lower ones fill gaps
  without overlapping). Two ways to read a file (0.601), the same database (test/test_build_quick.py): `quick()` = in C, piece by
  piece, and `slow()` = Python (json, pyshp, shapely), used without the library and for anything `quick()` does not know
  (`NotQuick`: nothing is written before it is sure). A deleted row of a shapefile's table still counts as a row (`rec.oid`).
  `Buildings` writes the tables; `box_index.py` writes, reads and measures the R-tree through SQLite's own tables
  (`rounded()` = the tightest 4 byte box that holds the building; SQLite 3.45 makes them a step wider). `build(mode="add")`, `rebuild(order)`, `adopt_current()` (pre-0.5 data becomes dataset 1).
  `city.py`: queries on it and map tiles (one read-only connection per thread, closed by `weakref.finalize` when
  the thread ends: each web request is a thread). Map squares: shapes filled in C, outlines (zoom 17 on) and everything
  without the library by Pillow, `png_of()` writes the picture (no filter, level 2: twice as quick, about as small). Queries go through `_Conn` / `_Rows`: `City.close()` waits for the one that runs
  (closing a file that is being read crashes Python) and a closed City never opens its file again; `outlines._shut()` for areas. `app.py` `swap_city()` installs new data while running
  (closes the old file first: Windows cannot replace an open file). Page: Building data section.
- `areas.py`: downloaded areas: Earth Engine's obstacle (Open Buildings on the surface model, read at `FINE_M` 2 m,
  highest of each `STEP_M` 4 m pixel kept: never lower than Earth Engine) and ground for a box, `computePixels` tiles
  through `ee_call()`, kept in `DATA/areas/<id>.npz` + `.json`. Since 0.592 the .npz is not packed and `_open()` maps its grids
  from the disk (`Area.ob` is read-only and may lie in a file: use `Area.values()`, it adds `base`); `check_file()` reads the
  checksums once per start; older packed files are loaded as before. `MAX_KM2` = what 32-bit Windows can map, for all versions (the
  user's choice; measured in test/test_big_area.py with 2 GB of addresses: do not raise it without that test). Mountains over 3,276 m:
  int32, or `high` + `base` in int16 when the area is large (`write()`). `Unfinished` = `<id>.heights.tmp`, the pieces of a download
  that can go on (`resume()`, page: ▶). Windows does not remove a mapped file: `remove()`, `unlink()` (gc). `los_bins()` / `route()` sample them like
  Earth Engine (every `SAMPLE_M`, below one pixel: no pixel skipped), so `analysis.line_of_sight()` / `analyze()` /
  `estimate()` send only what no area holds to Earth Engine; an area is used only with the ground model it was
  downloaded with. `/api/areas` (estimate, download job, cancel, remove); page: Building data section, switch
  `[map] show_areas` (overlay; labels take the mouse, the boxes do not). test/test_areas.py checks every pixel
  Earth Engine would count is read and nothing farther than one pixel; `python3 lib/areas.py compare MISSION`.
- `outlines.py` (0.585, 0.591): building outlines of a downloaded area: Open Buildings v3 polygons (no heights), each with one
  roof height from the area's 4 m pixels inside it (`make()`, `PART`; every outline looks at its own pixels only). `download()`:
  Google's files (`from_files()`, `ob_files.py`) or Earth Engine (`from_earth_engine()`: `getInfo()` per 1.2 km square, `fetch()`: a
  full answer of `LIMIT` is cut in four; `fetch_all()`: several at a time, quarters too; `EE_TABLE_LIMIT`, 16 at a time), whichever
  `files_sooner()` expects to be done first (`analysis.outline_seconds()` learns Earth Engine's speed, `Files.hurry` gives up on a slow
  connection). A building belongs to the area or square that holds its middle. `ahead()`: the files come while a new area's
  heights do. `read_rows()`, `make()`: in fast.c (`uf_outline_rows`, `uf_outline_make`) and in numpy, the same numbers; what is
  inside an outline follows Pillow's polygon() (`covered()`). `box_index.fill_index()` writes the R-tree's own tables (rtreecheck() in the tests). Kept in
  `DATA/areas/<id>.outlines.sqlite`, same tables as the city data, so `city.tile_png()` / `building_at()` draw and read it, but
  heights are above SEA LEVEL and it has no ground grid. Map and mouse label only (`/outlines/z/x/y.png`, `/api/ob_at?outlines=`
  one map pixel in m, page layer `outlines`: same place in the order as Open Buildings, cuts nothing). Where the page shows the city
  layer above them (`underCity()`, `?city=` on both), `under_city()` leaves out what the city data stands for, as `build_city.merge()`
  does: all in its full squares, and at its edge those that overlap a city building (`Hidden`, per area + city stamp; its zoomed-out
  squares in table `LOW_<tag>`), so the two never overlap (the user's choice); test_outlines.py. Never use it to lower or drop
  an obstacle in a check (missing outlines; measured in manuals/BUILDING_DATA.md). `areas.JOB.what` = area, then outlines; an error
  or Stop there keeps the area. test/test_outlines.py builds the requests with Google's own library, offline;
  `test/outlines_vs_city.py` compares a real area with the city data. `Store` (0.586) = what has come so far (`<id>.outlines.tmp`,
  a row per square; `finish()` sorts it by place into the area's file): a stopped, failed or closed download goes on from there; `areas.tidy()` at start removes the
  other leftovers. Map squares up to `KEPT_ZOOM` are kept in the file (table `LOW`), `warm()` makes them in the background.
- `ob_files.py` (0.591): Google's Open Buildings v3 files, one per S2 cell of level 6 (`cells()`; greater Buenos Aires `95bd`, 650 MB):
  `PARALLEL` ranges of `PIECE` bytes into `DATA/areas/google/`, read in order while they come (`Files.text()`), resumed by piece, kept
  `KEEP_DAYS`. No file for a place is not believed alone: Earth Engine is asked. Not reachable from Claude's cloud:
  test/test_ob_files.py plays the server.
- `share_areas.py` (0.591): areas from one computer to another (export / import / list, a menu without arguments); in uavmap.exe as
  `--share-areas`, or a file dropped on the icon. Standard library only, Python 3.8, must work copied alone: import nothing of the app.
  What comes in is checked (`checked()`, `check_heights()`, `check_outlines()`): it ends up in the page. Keep the file format
  (`FORMAT`) readable by older versions. `areas.metas()` sees new areas by the folder's time. test/test_share_areas.py.
- `mission_io.py`: lossless read/write of INAV/mwp `.mission` files; `mission_edit.py`: waypoint edits through it
  (op `new`: a mission of one waypoint; `to_one`: deleting down to one, only for a mission started on the map).
  A file can hold several missions (each ends with flag 165): one is checked and edited at a time
  (`mission_no` in the requests, `mission_io.selected()` / `analysis.read_route(text, mission, home)`; the page's mission menu).
  `read_route()` = (home, flown path, waypoints in file order or None without a JUMP): `wps` / `edit_wps` of a check. The page's
  `nextIdx`, `pinIdx`, `scopeIdx` are places on the path (`M.wps`), the editor's numbers are file order: `visitOf()`, `liveWps()`.
  Fly-by-home waypoints (`flies_home()`: flag 72 or 0, 0, as INAV) are put at home (`at_home`); a JUMP that ran out starts
  again with its full count (INAV resetJumpCounter). The RTH flight home is not checked and the page says so (`rth`).
- `radio_feed.py`: CRSF reader (USB serial or UDP); its time is `clock()` (never goes back: a laptop's clock may be
  corrected in flight), also when an older recording is replayed; reads config.ini (`config()`, which also converts an older
  file once). `config_layout.py`: every setting, its default and its note; `render()` is the default config.ini
  (settings first, README at the end; config.ini.example is a copy). A new setting goes there; bump `MARK`
  (layout N) so existing files get it listed once (renamed settings: `RENAMED`, their value carried over).
- `feed.py`: shared live UAV state, `/latest` and `/stream` (SSE). `snapshot()` sends ages (`pos_age`, `link_age`), not times: the page
  turns them into its own clock (`TelemetryPanel.stamp()`, `age()`). Every wait and age uses `time.monotonic()` / `performance.now()`;
  `time.time()` only for dates: a laptop's clock jumps when it gets time from the internet (0.586, test/test_clock.*).
  ADS-B ages: `adsb_live.Clock` learns from the Date headers how far this computer's clock is off (each answer
  gives bounds, `common()` = what all of the last 5 min allow), so an answer's `now` is right to about its travel time. adsb.fi
  has new positions every 2 s (`now` = when they are from): an age that is wrong by a changing amount makes every aircraft jump at
  each update (0.606 to 0.610: a clock 2 s behind made all of them brand new, 65 m; test/test_clock.py `flight()`).
- `adsb_feed.py` (settings, fictional aircraft for `--adsb-demo`, airport lookup in `airports.csv`),
  `adsb_live.py` (adsb.fi, airplanes.live, adsb.lol and OpenSky polled in parallel, one thread each, `[adsb] sources`;
  raw answers merged by hex, newest `seen_pos` wins, then one `normalize()`; per-network counts in the status box; default sources `adsb.fi, adsb.lol, opensky`: airplanes.live answers feeder IPs only since Aug 2026 (403 = `refused`, retried every 30 min); adsb.fi allows 1 request a second per IP and refuses (429) when asked exactly that often, so `live_refresh_ms` = 1300 and `LiveFeed.extra()` adds `SLOWER_S` after each 429 (0.606; also two computers behind one IP), never 30 s of nothing; adsb.lol allows 500 requests a day per IP without a key, so `budget()` paces it from its x-ratelimit headers or `DAILY`, `[adsb] adsblol_api_key` is sent as x-api-key to it only and never to the page; OpenSky (`opensky`, no account) answers a box in its own array format, turned into readsb rows by `from_opensky()` (`CONVERT`), 400 credits a day: paced by `budget()` from X-Rate-Limit-Remaining until 00:00 UTC, never under 10 s (`MIN_INTERVAL`); `source_notes` explain them in the status box), `adsb_diagnostics.py` (optional CSV logs): served at `/api/adsb`; page side
  `static/adsb*.js`. Without `--demo` the default is live around `config.ini [adsb] airport` (ICAO
  or IATA, default SABE); `--adsb-live LAT LON` is a fixed point; plain `--demo` has no aircraft. The map's
  aircraft button POSTs `/api/adsb` and saves `[adsb] enabled`; off = no requests to adsb.fi. Live markers are
  moved between updates by dead reckoning (ground speed + track, `predict()` in `static/adsb.js`, every screen frame):
  settings `animate_aircraft`, `[map] aircraft_icon_rate` (was `animation_fps`), `smoothing_ms` (a new report is
  blended in, `glide()`). The drone icon: `liveUav()` in app.js, `[map] uav_icon_rate`. `prediction_enabled` / `prediction_delay_ms` belong to the user's
  own real-time-position feature: never reuse or rewrite them. Label bearing: from the drone (`ADSB.setOrigin()`,
  called from `placeUav()` in app.js), not from the airport.
- `demo/`: the demo flight (`demo_flight.mission` and its recording `demo_flight.jsonl`, made with
  `test/fake_flight.py --mission demo/demo_flight.mission --port 14550 --ground 12 --arm-away 0 --cruise 40
  --max 40 --turn-speed 25 --slow-dist 15` while the app recorded). "Load demo flight" (`/api/demo_flight`,
  `radio_feed.load_demo()`) copies it to recordings/ as `flight_demo.jsonl` and replays it. Packaged in both builds.
- `video_feed.py`: FPV video in the telemetry panel from Kepyur's `kp_live` (Wi-Fi card as a 5.8 GHz receiver). Started
  and stopped by hand with the panel's camera button (`POST /api/video`, the user's choice: never start or stop it by
  itself, except at app exit, and again when it ended by itself (`_again()`)); `/video/stream` sends raw pictures (16-byte `HEADER`, then 1 byte a pixel grey or 4 rgb0,
  at most `max_fps`), the page draws them under the flight display (`Video()` and `overlay()` in panel.js: only the speed
  and altitude numbers (a black outline, `OUTLINE`, no box) and the vertical speed bar, nothing behind it, over the picture, the user's choice; the line under it
  stays and the classic style keeps the horizon's height (`fit()`): the panel does not change size). `[video]` settings in config_layout.py, read
  with los_settings.py; they become kp_live options and the `KP_*` variables of the user's patched kp_live (`command()`).
  Delay (0.616, the user's wish: as little as possible without more work): `Pace` = which pictures go (`max_fps`), never when: a wait of its own
  clock made all of them 20 ms old. The page reads the stream in a worker (`static/video_worker.js`), which keeps the newest and gives it when the page
  has drawn the one before: read in the page itself, a slow computer had 0.2 to 0.6 s of pictures in the buffers (a WebSocket with an answer to each
  picture was tried: three times fewer pictures, as late). `/delay` (static/delay.html, delay.js) = the whole delay with the camera: an area flashes at
  uneven times, `find()` seeks the delay at which the pictures follow it; the window does it itself (key D in the video window, `late_find()` in
  video.c: the same numbers, test_window.py). The window here: 2 ms, 4 under valgrind (field PC: below). Receiver 12 ms, 9 of them the field itself; page 6, window 2 (Xvfb).
  The user's 300 ms (field PC, 20 MS/s, 600 MHz at 70 °C) were kp_live's queues, whose limits count banks: full for as long as it was too slow
  (0.43 s at 10 MS/s). `Behind` in radio/rules.h: over 30 ms, or never under 12 in 250 ms, and `Radio::left_out()` throws away one frame of samples, exact
  to the sample, as it comes: still in step. `left_out` in kp_live's status, `SlowLine` in video_feed.py. After it (or any gap) the burst has another
  phase: `BurstLock::line()` takes the mean of the last bursts (`_turn`), else PAL's swing held it in the wrong place. To try it: a spin per bank in
  watch_analog(), and kp_sim.
  Window: `film()` (gfx.c) draws straight into the window's own picture (`own_dots()`), grey and colour, and only the picture and the strip at the top
  are sent (`fresh`; `own.again` = all of it). Field PC, before this: picture to composited screen 28 ms (this work is about 7 times slower there).
  Left: every picture (`picture_every` 1: 10 ms fresher, kp_live 3 % more work, 8 % in colour), a picture in two halves (5 ms, window only).
  Since 0.602 kp_live draws only what is shown: `KP_EVERY` in its decoder (`DecoderOpts::every`), `KP_SMALL` (the field's own lines, every
  other dot), `KP_BYTES` (1 byte a dot), and `KP_GROUP=4` wakes its threads once per 4 banks (a quarter less work, 1 ms). The pictures are those
  `shrink()` made, bit for bit. `makes_small()` looks for `KP_SMALL` in the program's file: an older one sends whole pictures, shrunk here.
  Settings popup beside the left panel (Telemetry section > "Video receiver…", `static/video_settings.js`): `POST /api/video`
  `{"settings": {...}}` -> `save_settings()` checks every value (hover: `#vptip` explainer beside the popup, `tipShow()`; Receiver FPS = `picture_every` shown as rates of a 50/60 a second camera, Panel FPS limit = `max_fps`), then `los_settings.set_option()`. Windows: `program()` / `windows_program()` find
  kp_live-avx2.exe / kp_live.exe (bundled: `packaging/windows/kepyur`, built from Kepyur GPL-2.0 with the patches there; `BUNDLED`),
  kp_live.exe does the USB 3 switch, no console window. A failure: one short line in the terminal (`cause()`), the same
  one again only after `SAME_S` (5 min), the rest in the session log; no error text in the HUD (the user's choice).
  Linux: `card()` finds the three TP-Link cards and Realtek's own ID (`CARDS`, also in 2video_setup.sh).
  Video window (`videoWindow()` in panel.js: the same `Video()` with only the button, picture and message; the user's choice:
  no overlay), opened by the panel's `vpop` button (shown when the receiver is available), `openVideo()`: always on top
  (the user's choice) through Document Picture-in-Picture (Chrome, Edge), else `/video` (static/video.html).
  Its square button (`maximize()`; under the camera button, both 16x14 px, the user's choice): Chrome limits a window on top to about 80 % of the screen, draws its frame and refuses full screen, so the
  video moves to an ordinary `/video` window as big as the screen (not on top; `moved`: no panel shows it in between; test/test_video_maximize.js). `Video()` uses the
  timers and screen frames of its own window (`win`, `doc`); `close()` when that window goes. One picture at a time (the
  user's choice): while a video window is open and not hidden, the flight panels show no video (`VideoWindows`: the window says
  it is there every second over BroadcastChannel `uavmap-video`, `open()` = heard in the last 3.5 s; `alone` = the video window);
  `vpop` again closes every video window (`closeAll()`).
  Signal: kp_live's status (JSON on its stderr once a second: `_errors()` copies stderr to kp_live.log and keeps
  `radio_status()`) goes in the same stream as `MAGIC_STATUS` packets, also when no pictures come (no lock). The page
  (`signal()` in `Video()`): static without a lock (`noiseTile()`, as Kepyur's StaticView), and only in the video window
  (the user's choice: not in the HUD) the bar (`signalLevel()`, `signalText()`: `[▬▬▬   ]` as wide as it has room, no
  dB number) over the top of the picture, transparent, ending before the camera button (`.vsig`), and the stats box
  (`[video] stats`, `statsLines()`: FPS, LAT, CPU, DROP; ticked in the popup it is saved alone and the video windows told at
  once over `uavmap-video` (`{stats}`, `VideoWindows.stats()`): no restart). Installed as an app (Window Controls Overlay)
  the frame is a plain "UAV video" strip that drags the window (`.vw.wco .vtitle`).
  test/test_video_signal.js. Install as app (`static/manifest.webmanifest`, from the browser's menu, no button (the user's choice), `/api/app_installed`,
  `lib/app_window.py`): uavmap.exe opens the app's window (Chromium app id of the origin) and rewrites the browser's
  shortcuts of the app to uavmap.exe (`fix_shortcuts()`, PowerShell); installed too, `openVideo()` uses PiP (on top, the user's choice).
  test/test_app_window.py.
  Sound (0.607, off by default, the user's choice; `[video] sound` -> `KP_SOUND=1`): kp_live plays it itself (`native/tools/speaker.h`: waveOut;
  PulseAudio or ALSA by dlopen), so page and window need nothing and nothing plays twice. `native/dsp/sound.h`: the VTX's sound carrier
  (6.5, 6.0, 5.5 MHz above the picture, found by its constant envelope) out of the discriminator's output, so only at 20 and 40 MS/s
  (`SOUND_RATES`); `FrontEnd::demod(wide)` gives it the output without the channel filter, which cuts it off. What it hears is said in the
  terminal and, since 0.612, beside "Running: X FPS" in the settings window with how late it is now (the user's choice; nowhere else): `sound_note()`, `SoundLine`
  (when it stays so: 2 s, 10 s for "none"; `now` = `sound` in `/api/video`, None without a picture). `KP_SOUND=FILE` writes s16 at 50 kS/s instead; to try it: `fake_vtx.py --sound 6.5 --models raw40`, then kp_replay `--sound FILE`
  or kp_sim (`KP_SIM_FILE`, `KP_SIM_CENTRE`). The Windows one ran under Wine.
  A real VTX (Dec 2026, Rush Max Solo, close by): at 40 MS/s Kepyur holds the gain at 30 dB when the carrier is 4.5 MHz or more off centre; the
  overloaded I/Q gives each sync pulse overtones whose beat falls on 6.5 MHz: crackle, 3 to 5 dB. With sound the gain is not held (`held` in
  watch_analog.cpp; 18 dB at gain 0), samples whose size is off do not count, and it is on from 7 dB, off under 5 (`kOnDb`, `kOffDb`).
  A voice was heard from another real VTX (its own microphone, no camera: no lock is needed, 25 dB; then 5.5 MHz may be "heard" too, 10 to 15 dB,
  probably the still carrier's beat with the card's own centre: harmless). The gain going down by itself was not yet seen on the card. "Sound: 6.5 MHz" and silence was that
  Max Solo or its microphone: a bare, steady carrier. To measure one: `--gain 0 --record 2 PREFIX` in Extra options (about 1 s, 150 MB).
  With the Max Solo it was its microphone: another one gave sound, and the gain going down by itself (30, 15, 0 dB) was seen on the card.
  Quality `sound` (0.611, "Sound only (no picture)", for the field PC; the user's choice: in the Quality menu) -> `KP_SOUND_ONLY=1`, no `--frames`:
  20 MS/s, nothing is decoded or locked onto (`_sound_only` in watch_analog.cpp), no channel filter, no DC repair (2 dB for the sound at best, as
  much work as the discriminator), no signal reading: 0.12 of a core where picture and sound at 20 take 0.30 and the picture at 10 takes 0.13.
  Lowest latency (0.612, the user's choice: as low as possible, and only here; with a picture all is as before): `Speaker(where, low)` in speaker.h
  waits for 8 ms of sound and 10 in the device (20 on Windows, by WASAPI; waveOut is the way with a picture), and grows by itself: `wait_more()` 3 ms
  each time it runs dry, `too_low()` the next `Depth`, and back down the same steps after a minute without a break (`Calm`; `KP_SOUND_CALM` = its seconds, for tests); `cut()` drops what a stall left waiting (with a picture it still takes half a minute to go).
  `speaker_ms` in kp_live's status = what waits (`SoundLine`). `KP_GROUP` 8 for it. Measured with a real PulseAudio (null
  output, the clicks at its monitor): 14 to 18 ms, before 83 to 250. Wine needs a clean environment (`env -i`), or it ends with "invalid pointer".
  The chip stays on the carrier's centre: 5 MHz beside it the sound is 5 dB worse; only a still carrier (no camera) within some 3 kHz of the centre is lost.
  Gaps in the card's data (0.613; the user: "its impossible to restart on the middle of a flight"): 35 ms of zeros left `size` in sound.cpp at
  the smallest number there is, silent for good and 2.4 times the work; and the junk at a gap's edges set `_peak`, the sound a third as loud for
  20 s (`kEnough`, `least`). radio_unit's `test_sound_after_a_gap()`. Sound only takes its own way: `Radio::listen()` with `dsp/sound_fm.h`, on the DSP
  thread, no decoder thread; banks of 4 bytes a sample (`_only_a`), as long as nothing records and one antenna is used. Linux, set by kp_live for it:
  `KP_USB_NAP` (the USB thread looks every 1.5 ms, not at each of 12,000 transfers a second) and `KP_USB_DIRECT` (usbfs mmap: no copy in the kernel; 0 = off).
  Threads: `boost_thread()` asks rtkit over D-Bus (dlopen) for nice -15 where setpriority is refused. Never its realtime: with it Linux killed the
  program on the field PC when it slowed down (RLIMIT_RTTIME, 0.2 s without waiting). A kp_live that ran and ended by itself is started again
  (`_again()`, `AGAIN_S`; not one that never ran, nor after the button). The field PC (Celeron N3450) slows its processor to 200 to 400 MHz
  at 70 °C (thermald cuts the RAPL limit from 6 to 3 W: `/sys/class/powercap/intel-rapl:0/constraint_0_power_limit_uw`): count work, not percent.
  With a picture video_feed.py sets `KP_USB_DIRECT=1` and `KP_USB_NAP` 500, 1500 at 10 and 5 MS/s (0.614; with 1500 data was lost at 20 MS/s there, cause not known).
  Black and white (0.614): the rings hold the samples as they are; `LineDrawer::draw_raw()` filters each pixel as it is drawn (least squares taps for 32 places
  between two samples: low-pass, subcarrier and interpolation in one; the notch chain worked on every sample, also of pictures not shown), `run_grey()` = the
  sync's 1 MHz low-pass as a short symmetric filter (`as_before` keeps the sync snr's scale). `demod_words.cpp`: the discriminator from the card's words, when
  one antenna, no DC repair (`--no-undc`), nothing recording and the channel filter is out (`words_do()`; `kWarm` samples again at each change).
  Colour (0.615): the same way (`draw_raw_colour()`): brightness as in black and white, colour at every `_cell` of 0.29 us with a filter turned onto the
  subcarrier (`design_raw()`, 16 or 24 taps), the burst looked at 12 times a line (`LineDrawer::burst()`). At 10 MS/s PAL's subcarrier has its mirror image 1.13 MHz
  beside it: the old 1.2 MHz filter let it through (orange and green stripes over the whole picture), now cut at 0.7. The notch chain stays as the
  reference (`DecoderOpts::chain`, `KP_CHAIN=1` for kp_replay; test `colour_is_the_same_picture`). The comb filter goes its own old way: 5 times the work in colour.
  Field PC, live, MHz old / new: 10 MS/s 1507 / 910 (black and white 804), 20 with sound 2570 / 1779.
  Field PC, MHz of processor old / new: 10 MS/s 1144 / 770, 5 MS/s 931 / 679, 20 with sound 2137 / 1588; 10 with DC repair 1362 / 1129. Tests: `black_and_white_is_the_same_picture`, `the_words_read_as_the_floats`. `LOST` in video_feed.py = 3 restarts of the stream in 10 s.
  `VIDEO.only` / `sound_only` in `/api/video` = how it runs now: panels keep the flight display, the video window says so, nothing reads the
  stream; it "runs" from its first status on, as no picture comes. `PICTURE` in video_settings.js and vidset.c = the settings not shown then.
  test/test_video.py with `test/fake_video.py` (made-up pictures, also for trying it by hand).
  5 MS/s (quality lowest): the patch makes it lock (Dec 2026). Kepyur's luma filter (3 MHz) blew up past half the rate;
  a VTX swings 4.3 to 6.7 MHz, wider than the 5 MHz stream, so its whites fold onto the sync: `native/dsp/unwrap.h`
  unfolds the readings (the card's 5 MHz channel makes samples outside it weak; Viterbi over three folds); at 5 MS/s
  the chip's centre is 1 MHz above the carrier to 4 under it (`rules.cpp analog_centre`), no DC repair, no colour.
  Lighter (Dec 2026: the field PC, a Celeron N3450, showed 40 % at 5 MS/s against 20 % at 10): `FrontEnd::demod_narrow()`
  reads the stream without the mixer, four samples at a time, and the Viterbi keeps the three folds in one vector; no
  division and no blend there (a Goldmont runs a blend from microcode): less than half the instructions. Where two
  folds cost about the same, rounding picks another than before; the lock is the same (140 + 16 made-up signals).
  0.604, the other rates: without the channel filter (`light_decoder`) 10 and 20 MS/s read the stream without the mixer
  too (`demod_plain()`: each sample's product with the one before is turned back by the mixer's step), the discriminator
  works four samples at a time (`atan2_4()`, every rate) and the halfband of 40 MS/s four outputs at a time: about 5 % less
  work in all (callgrind, whole kp_replay); with the channel filter 10 and 20 cost what they did (the next thing to make
  lighter: the filter out still mixes and delays 11 samples, `ChannelFilter::run()`). The same lock; pictures differ
  in rounding only. At 5 MS/s the unwrap is told the receiver's gain (`FrontEnd::gain()` -> `Unwrap::gain()`): after a
  15 dB step half the samples were put in the wrong fold for 40 ms. Below 7.5 MS/s `measure_snr()` means nothing: the
  signal bar comes from the sync (`snr_from_sync()`, watch_analog.cpp). The comb filter's edge stays under the rate
  (`line_separator.cpp`). The "pictures WxH N" line at kp_live's end counts every whole picture, also those KP_FRAME_H
  leaves out (config_layout's picture_size note). kp_live-avx2.exe starts without AVX (`main()` with `target("no-avx")`,
  the program in `run()`): without AVX2 it says so and ends with 3, no crash; `video_feed` changes to kp_live.exe for
  both (`NO_AVX2_CODES`). `packaging/windows/kepyur/built-from.txt` = the cksum of each patch the .exe were built from
  (test_video.py fails when a patch changed and they were not built again).
  `test/fake_vtx.py` makes a VTX as the card streams it, for Kepyur's kp_replay. After a patch change: rebuild both .exe
  (MinGW-w64 GCC 13, packaging/windows/kepyur/README.txt), write built-from.txt, and run 2video_setup.sh again on Linux
  (1install.sh does it by itself after an update).
- `trace_log.py`: optional freeze/bug tracing to `logs/` (`config.ini [debug] trace`)
- `session_log.py` (0.600): `logs/uavmap.log`, written again at each start (`start()` only after the port is taken: a
  second uavmap is refused before it touches any file). Everything printed (stderr marked ERROR), failed requests,
  page errors (`/api/page_error`, from panel.js), kp_live's last words; a repeated line once with its count; `MAX_BYTES`.
  `note()` = the log only, `error()`. test/test_session_log.py.
- `static/`: the page (`index.html`, `app.js`, telemetry panel `panel.*`); Leaflet is vendored, don't edit it.
  Left panel (0.600): seven `<details class="sec">` sections (Mission, Home and heights, Route check, Telemetry, Map and
  graph, Building data, All settings (config.ini)), one `.row` a setting; `SECTIONS` in app.js keeps open / folded in
  localStorage `uavmap-sections`, a folded one shows its main value (`hint-*`). The margin also covers the GPS height
  error (no separate GPS error box since 0.600, the user's choice). Flight panel (HUD): pulled at the right edge, the
  bottom or the corner it scales, same shape (`setScale()`, `opts.room()`; panel.html the same); its top bar (mode,
  camera, ↗, –) keeps its normal size (zoom 1 / scale, the user's choice): heights through `heightAt()` / `scaleFor()`. It and the
  graph draw only what changed (`drawn`, `parts`): keep that when adding to them. The graph (0.601) is three layers, each with what
  is below it (`graphLayer()`: walls, flight, marks): what a layer shows must be in its key. A redraw keeps the heights above
  the obstacles of all samples (`clearances()`, `graphVer`) and the route lines on the map (`drawRoute()`) until something they
  depend on changes. test/test_redraw.js.
  What costs in flight (0.602) is the browser: each screen picture has nearly the same price however little changed, so everything a message
  changes is written in one screen frame: `liveSoon()` / `liveDraw()` (panel and all `liveParts`; a part that comes too soon waits for the next
  message, never for a picture of its own; test/test_live_loop.js). No CSS transition while positions come fast. `fitDots()` (panel.js):
  the display's canvas has the dots it takes on the screen. Building squares (`createTile()`) are `<img>`, a canvas only where something is cut
  out (`cutsOf()`); marks that stand still share one layer (2D transform; `ownLayer` = the drone), in Firefox the squares too, not in Chrome
  (slower zoom). Measure before adding layers, blending or a second timer.
  Next-waypoint card (app.js `showNext()`): `nextIdx` from route matching. The A button is always shown: `autoNext`
  on (orange) = on to the next waypoint once the one shown is reached (`goOn()`); off = manual, the card and scope stay
  on the chosen one (`pinIdx`) whatever the UAV does, until A (the user's choice: no other release). ◀ ▶ choose and switch
  to manual; `shiftPin()` keeps it when waypoints are added or deleted; a waypoint moved near the UAV in flight is held until
  reached, in automatic only (`holdIfFlying()`, `pinMoved`). test/test_next_card.js flies a route. `target` = a point placed by
  hand (middle click on the map, the menu, ⌖), shown instead of the waypoints, kept in localStorage, never sent to the server.
  Mission started on the map (`newMission()`): double click on the empty map (`mapEmpty`) or the right-click menu
  (`openMapMenu()`). The mouse on the map is the user's choice (0.590): left = drag (and roof height, double click), right = menu,
  middle = target; test/test_map_clicks.js. `NEW` is set until another document is opened; until the first check `M` is
  null and `drawDraft()` draws `EDIT.wps`; no check, estimate or Save with one waypoint (`tooShort()`). WP1 = `NEW_ALT_M` above the
  ground (`/api/ground_at`, `analysis.ground_here()`: the order of a check's home ground). No hint text on the map (the user's choice).
  Home: `homeOverride` is what a check uses; `mapHome` is the one set on the map (kept for the next files, wins over the arm
  point), a saved check's own home does neither. Never pass a waypoint to `altBody()`: its `alt` is not a home height (0.578).
  `editErrors`: refused typed values only; they stop Save once. Radio maths: a ray's profile is
  `stepProf()` (a window on the heights as they came); `worstEdge()` leaves out blocks of steps that cannot matter
  (`prepare()`, `tooLow()`) and what does not depend on the altitude is reused:
  must give the numbers of looking at every step (test/test_page_los.js).
  `Link` (0.587) = the radio numbers of one ray; `floor()` (lost below, full signal from) is worked out when asked for and stops
  when it cannot be above `bar` any more (`floorBins()` for the graph). `radioNow()` keeps links and obstacles until something
  they depend on changes. After a waypoint edit `linkMargins()` takes over the Link of a ray of the line of sight before
  (`lastLinks`, `oldLinks()`, `takeOver()`, 0.600) when the key and the ray's end, plan, ground and step heights are the same: the
  same numbers and floors (test/test_link_takeover.js); `beginDocument()` drops it. `askShapes()` asks all marks, `SHAPE_MARKS` at a
  time, then redraws once. `routeLine()`: the route on the map with few points. test/test_check_file.js.
  Route line (0.588, the user's choice of four sketches): `SignalLine` draws itself on Leaflet's canvas; `signalMarks()`: whole = full
  signal, dashes with growing gaps = weak, very fine dots = lost (0.609, the user's choice: nothing like the dashes; one mark = a whole lost part, `dot` = how many; orange and
  red ones thicker, `DOT_R`), all in screen pixels, each mark the worst of what it covers; the colour is only
  ever the buildings'. The same signs wherever the route is drawn (0.608, the user's choice of four sketches): `drawSignal()` for the map
  (`SignalLine`), the graph (`drawPlan()`, legs not merged) and its legend, `.ostrip .weak` / `.lost` in "Worst for radio"; in C `legs_draw()`,
  `signal_graph()`, `signal_sample()`. Orange and red = buildings only, never the radio (no colour for a link anywhere on the route); purple = a radio
  obstacle and its shadow (under the route line). `peakShift()` / `peak_shift()`: an obstacle's number goes beside an orange or red part, never on it;
  on the graph it is under the flight line. The graph's grey lines (0.610): the same signs (`WEAK_LINE`, `LOST_LINE`), nothing smoothed, of the rays that decide each sample (`floorBins()`), so they cross the
  flight line where its signs change; `Link.floor()` / `floor_of()` search on the side of the planned altitude where the margin says it is. Legs flown twice are one line (`signalLegs()`), or their dashes would fill each other's gaps. Dashes mean the
  radio: draw nothing else on the route dashed (`UNCHECKED` = thin). test/test_signal_line.js.
  Waypoint popup `wpPopup()`: ‹ › (`jump()`) wait for the edits typed in it, then open the next one; the map slides so the
  popup stays at the same place on the screen.
  Height at the mouse (`askRoof()`, `cityAt()`, `city.building_at()`): the roof whose colour is there, on the ground at
  the building's centre like `tile_png()`, `near` = one map pixel. Never a wider circle, never an older height carried
  along (test/test_roof_label.py compares label and tile pixels; test_roof_label.js moves the mouse).
  Building layers: `masksFor()` cuts Open Buildings out where the city layer is shown; map squares are those of the zoom
  rounded (12.5 -> 13), also in `BuildingTiles.redraw()` (Leaflet's own asks for 15.5). City and outlines have squares at every
  zoom (0.586): drawn from the buildings from `city.MIN_ZOOM` (page: `SHAPES_ZOOM`) on, below it four of the next zoom made smaller
  (`city.low_tile()`, `smaller()`); no `minZoom` on these layers (test/test_low_zoom.py, test_map_layers.js).
  How soon squares are sharp (0.603, measured on a processor slowed to a 2008 one: 3.4 s -> 1 s): `appTiles` takes the nearest first over
  all layers (`job.rank`), what is beside the map (`TILES_AHEAD`) last; `_abortLoading()` lets go of the zoom before (Leaflet does that only for its
  own TileLayer); no city square where the city has none (`noCity()`, `edge` of /api/city_cover; `City.nothing_in()` in the app, `hidden()` in
  map.c); outlines are drawn by one thread (`outlines._drawing`: several fight over Python's lock at every database row); `png_of()` writes a
  list of colours (`uf_colours`) when there are at most 256. `warm()` and `predraw()` wait while the map is used. The window asks
  for a square once: one its threads took is COMING (`coming()` in map.c; before 0.604 every answer put the others on their way back
  in the list, and a slow connection got them two or three times; test_window.py `test_a_map_square_is_asked_for_once`).
  `loadRoofs()`: the Earth Engine picture's address is good for a few hours; when its squares fail the page asks for a new one.
  Radio obstacles (`radioObstacles()`, 0.586): the main edges of the rays that decide a weak or lost sample are the marks; marks on one
  building are one (`askShapes()` -> `/api/building_shapes`, `city.Shapes`: the highest part, and what touches it, at least half as
  high, within `SHAPE_M`; without city data: within `OBST_MERGE_M`). `blockers()`: what each building blocks alone, then the one
  with the most route first and only what is left for the others; spare ones, slivers (`SLIVER_M`) and those of 5 m or less (`LEAST_M`, the user's choice) go. All the others are listed, no
  fixed number (the user's choice). Buildings whose parts of the route follow each other without a break (`OBST_STRIP_GAP_M`) are one obstacle
  (0.605, the user's choice; `oneStretch()`: `peaks[k].parts`, `p.obk` = its number, `p.tower` = the building (`p.ob` is the Open Buildings height);
  in obstacles.c `one_stretch()`: `Peak`, `Tower`, `of` = the tower). The list is made when the buildings under all marks are known (0.587). Only for showing. test/test_radio_obstacles.js, test/test_building_shapes.py.
  A re-check of the same mission after an edit keeps the progress (`_sameWps`, `syncProgress()`). Waypoint markers
  sit above the home marker (zIndexOffset 850 > 800). Re-check box = `[waypoints] recheck_delay_s` (`/api/recheck_delay`).
- `test/`: the unit tests (`test_*.py`, `test_*.js`), and hand-run tools that are not tests (fake flight, fake video, fake VTX,
  GPS rate test, radio probe, `outlines_vs_city.py`, `manual_pictures/`)
- `paths.py`: `APP` (the app folder: app.py, static, native, demo), `LIB` (lib/: the Python files and their data) and `DATA` (everything the app writes). Never use `__file__` for data:
  the Windows build keeps data in `%LOCALAPPDATA%\uavmap`. `version.py`: the version number.
- `packaging/windows/`: `uavmap_win.py` (entry of uavmap.exe: browser, project ID, `--sign-in`,
  `--selftest`, building file drop; and of uavmap-standalone.exe: no console, `STANDALONE`), PyInstaller spec (both programs in one
  folder), Inno Setup script (one installer with both programs and an icon for each, the user's choice, 0.603; `RemoveOldStandalone`: the
  standalone version of 0.602 had an installer, folder and AppId of its own and goes, without its uninstaller, which could remove the data), icons. Uninstalling removes everything
  uavmap made (the user's choice): stops uavmap.exe, deletes `%LOCALAPPDATA%\uavmap` and `%TEMP%\uavmap-*`, the
  program folder only at the default install path. Silent uninstalls preserve the shared Earth Engine
  directory. Interactive uninstall offers to remove its credentials file. Updates keep the data.
- `.github/workflows/checks.yml`: the checks above on every pull request and push to main (Linux: everything
  plus the Windows self-test's library/city/rays part; Windows, 64-bit and 32-bit Python: the Python tests).
- `.github/workflows/release.yml`: builds and publishes releases (see Releases below)

## Rules

- Planning aid only, not collision avoidance. Keep the safety wording in the docs and UI.
- Telemetry is listen-only: never send anything to the radio or the aircraft.
- Keep the app working offline for missions already analyzed (cached in `missions/`; re-checks while editing
  waypoints are drafts in `missions/drafts/`, newest `KEEP_DRAFTS` kept; the list reads `<stem>.meta.json`).
- `mission_io` must keep every part of a mission file it doesn't understand (load + save = same mission).
  Find nodes by identity (`_node_index()`, `is`), never `list.index()` / `remove()`: alike waypoints exist
  (test/test_mission_identity.py). The route check and the editor read a file with the same parser
  (`mission_io.parse()`, `geographic()`; test/test_route_parsing.py). Read and write config.ini only with `config_file.read_text()`, `write_text()`, `with_option()` (one option): UTF-8 with or without a mark in front, other bytes kept (surrogateescape), `key: value` too;
  the Windows build runs in UTF-8 mode (uavmap.spec, checked by --selftest).
- INAV reports pitch with the opposite sign: `config.ini [horizon] invert_pitch = yes` is correct.
- Never commit generated or personal data: see `.gitignore` (sqlite, ground npz, edges bin, city_tiles,
  city_sources, map_squares, view.json, missions, recordings, logs, config.ini, timing.json, telemetry_settings.json, project_id.txt, .venv; the Windows window programs).
- The route check's saved name (`check_stem`) must not hold the home height or altitude mode: the line of sight is
  linked to it. Bump `RESULT_VERSION` when the same file gives another result.
- Line of sight: never show a ray-less or partly checked result as "clear"; say what was not checked
  (below 5 m, Open Buildings inside the city, altitudes below the adaptive margin).
- FABDEM ground data is non-commercial (CC BY-NC-SA); `--ground copernicus` is the commercial option.
- The user writes plain, short English; keep docs and messages in that style.

## Workflow

- Every change goes on its own branch with a pull request. Never push to `main` directly.
- Merge your own pull requests yourself, right after the checks in "Run and test" pass, here and on
  GitHub (the `checks` workflow on the pull request; the user chose this). Then tell the user to run `git pull` in `~/Downloads/uavmap`.
- If a check fails or GitHub refuses the merge, leave the pull request open and say why.

## Releases

Update `version.py`, `packaging/release-notes.md` and `CHANGELOG.md` (every version: a line in the table, a section above the last one, and "Current version" at the top; short, what changed for the user), merge, and push one tag `vX.Y` matching the version. The Linux job and both Windows jobs (matrix: x64 = `windows-64bit`, x86 = `windows-32bit`, each built with a Python of its own bits) must pass before the publish job creates one GitHub release with three files, each with both versions (the user's choice, 0.603): `uavmap-X.Y-linux.tar.gz`, `uavmap-X.Y-windows-64bit-setup.exe`, `uavmap-X.Y-windows-32bit-setup.exe`. The `window` job builds the standalone window for all systems first. `uavmap.iss` takes `/DArch=x64|x86`; both bits share the AppId, so one replaces the other, and every install first removes `{app}\_internal` where uavmap.exe already is (old libraries). Manual workflow runs build artifacts for inspection. NumPy is held at 2.3.x (build-constraints.txt; 1install.sh adds `numpy<2.4` through `PIP_CONSTRAINT` only when /proc/cpuinfo lacks sse4_2 or popcnt): 2.4+ needs x86-64-v2 and crashed on the user's pre-2009 Sony Vaio. Do not raise it without keeping old processors working. Platform differences in code go through `paths.WINDOWS`; the USB radio uses pyserial
on Windows only.

