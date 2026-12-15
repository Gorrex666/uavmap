# uavmap: notes for Claude

Local web app (Python standard-library HTTP server + plain JS/Leaflet page) for INAV
aircraft: checks a `.mission` route against buildings and ground heights, and shows
live CRSF telemetry straight from an EdgeTX/ELRS radio. Made for Buenos Aires.
User docs: README.md (GitHub), README.txt (full manual), FIELD_INSTALL.txt.

## Run and test

- Install from nothing (users): `wget -qO- https://raw.githubusercontent.com/Gorrex666/uavmap/main/1install.sh | sh`
  (clones or updates ~/uavmap, then runs it; keep 1install.sh working both piped and inside a folder).
  The Earth Engine project ID lives in `config.ini [earthengine] project`, picked up without restart.
- Setup: `python3 -m venv .venv && .venv/bin/pip install earthengine-api shapely pyshp pillow numpy`
  (optional: `pyopencl`, line of sight on a graphics card; `pyopencl[pocl]` = OpenCL on the processor)
- No accounts, no radio: `.venv/bin/python app.py --fake-obstacles --demo`, then open http://127.0.0.1:8766
- Real data: `./run_auto.sh` (also run_custom; run_mid.sh is kept for old desktop icons and runs run_auto.sh). The Earth Engine project ID comes from
  `--project`, `UAVMAP_PROJECT`, `config.ini [earthengine] project` or the old `project_id.txt`
  (all git-ignored; never commit an ID). `ee_setup.py` resolves it, explains Earth Engine errors
  and checks every dataset (`python3 ee_setup.py`).
- Fake radio over WiFi: start the app with source "Radio over WiFi (UDP)", load
  `test/dummy_mission.mission`, then `python3 test/fake_flight.py`.
- Line of sight engine: the self-test in
  `packaging/windows/uavmap_win.py` compares rays.py with shapely (run `selftest()` directly to check).
- Checks: `python3 -m py_compile *.py test/*.py`, `sh -n *.sh`, `node --check static/app.js`,
  the tests (`python3 -m unittest discover -s test`, `node --test test/test_*.js`),
  then start the app in demo mode.

## Layout

- `app.py`: HTTP server and `/api/*` routes, start-up, Earth Engine init (through `ee_setup.py`)
- `ee_setup.py`: Earth Engine project ID (config.ini), plain error messages, dataset check; used by
  app.py, 1install.sh and the Windows launcher. Add new Earth Engine datasets to its DATASETS list.
- `analysis.py`: mission parsing, route sampling, obstacle and line-of-sight checks. PRESETS AUTO and CUSTOM:
  2 m route samples and rays, 5 m `bin_m` steps along rays. AUTO keeps that on any route (`full_km` = `AUTO_KM`,
  100); `fit_work`: `make_rays()` spreads rays just enough to stay within `WORK_LIMIT` (info `widened`) instead
  of refusing. The old LOW/MID/HIGH/EXTREME (and LITE...) map to AUTO (`OLD_NAMES`);
  CUSTOM and the adaptive settings come from config.ini on every check (`preset_values()`, `P.values()`; pass
  the values, never just the name, to anything in another process). Inside full city coverage the ground comes
  from the city ground file (`inside_city_local()`, `local_route()`, `local_ground_bins()`); only the rest goes
  to Earth Engine (`query_route(only=...)`, `query_los_ee()` in chunks of `EE_CHUNK`, fixed bins). `make_rays()`:
  rays by distance, adaptive (danger reach: roof + Fresnel + 2 m vs the line; docs/v0.5/ADAPTIVE_RAYS.md).
  `build_profiles()` returns runs of equal height `[[d...], [H...]]` (start and end of each run, its height twice: `"v": 2`).
  The check uses `build_profiles_many(as_json=True)`: each ray's profile as `RawJSON` text in the `"v": 3` form
  `[[boundaries...], [heights...]]` in whole decimetres (each run's start, then the ray's end; one height per run:
  half the numbers, and whole numbers are written 4x faster; `v3_to_v2()` expands it). Python lists of floats took ~10x the memory of their text (25 km: 4.7 GB).
  `"max"` is `0` where it equals `"city"`. `los_json_chunks()` writes a result piece by piece; app.py saves it to
  `missions/<stem>.los.json.gz` and sends that file as it is (`LosFile`, gzip); `<check stem>.los-link` ties a route
  check to its line of sight (`/api/mission` sends both). The page's `unpackLos()` reads v1, v2 and v3 into `{d, H}`
  Float64Arrays, radio results cached per ray in `rayCache()`. `build_profiles_many()` / `local_ground_bins_many()`:
  the same numbers as the one-ray functions for a batch of rays (`chunks_of()`), batches on threads
  (`run_parallel()`, `[performance] threads`; it passes the thread-local precision `P` to the workers). Earth Engine chunks go `ee_parallel` at a time. Every Earth Engine request goes through `ee_call()`: one `EE_LIMIT` for the whole app (route + line of sight), halved on busy answers ("Too many concurrent aggregations", 429) and tried again (`EE_WAITS`), growing back on success; `ask_split()` halves a ray chunk that stays busy (down to `MIN_EE_CHUNK`). test/test_ee_busy.py.
  test/test_threads.py checks the batched results equal the one-ray functions. A newer `/api/los` from the same
  page (`page` = the page's id) stops the older one: its progress callback raises `analysis.Stopped` (409),
  checked between stages, Earth Engine chunks, profile batches and rays.py batches (`tick`). `estimate()` + `DATA/timing.json` for the page's time estimate.
  Reuse between checks (0.571): `ROUTE_MEMO` (Earth Engine route answers per exact sample strip, `route_from_ee()`)
  and `LOS_MEMO` (finished ray profiles per exact home + ray end, `los_memo_ns()` = every setting and data version
  they use) are in-memory `Memo`s (oldest dropped); after a waypoint edit only the legs next to it are worked out.
  Never for made-up heights (`fake`). Checks that reused rays are not used to learn the speed (`record_timing`).
  test/test_reuse.py: reused results equal a fresh check. `add_city()` uses `CITY.strip_max_many()` (pieces of
  ~200 m read once, all strips tested at once with an STRtree): the same numbers as `strip_max()` one by one
  (test/test_strip_many.py), ~10x faster. `ob_at()`: Open Buildings at one point for the mouse readout
  (`/api/ob_at`): a downloaded area first (`areas.at_point()`, offline), else Earth Engine (`OB_EE_TIMEOUT_S`,
  then no new tries for `OB_EE_PAUSE_S`). The page reads areas also when the map has no Open Buildings layer (offline start).
- `rays.py`: city buildings along all rays at once (0.5): packed outlines + grid index (`DATA/city_edges.npz`, per
  data stamp), Liang-Barsky clip per (ray, building), numpy or the OpenCL kernel (PyOpenCL, optional; any GPU or
  PoCL). Must give the same buildings as `City.ray_profile()` (shapely, kept as `ray_device = shapely`).
  With numpy, `pairs()` groups and `clip_numpy()` batches run on `threads` threads.
- `los_settings.py`: `[earthengine] inside_city`, `[performance]`, `[custom_preset]` from config.ini, re-read when
  the file changes; bad values are clamped / defaulted with a warning, never an error. `set_option()` writes one.
- `build_city.py`: imports building data (.zip/.shp/.geojson(l), WGS84-compatible datums) into
  `city_buildings.sqlite`: `inspect()` lists the number fields and guesses height/floors (the page
  shows them to confirm), `build()`, `--download-ba` for Tejido Urbano; `job()` runs it for the page.
  Several datasets: one database each in `DATA/city_sources/` (+ `list.json`, highest first), merged into
  `city_buildings.sqlite` by `merge()` (per coverage square the highest wins; at its edge lower ones fill gaps
  without overlapping). `build(mode="add")`, `rebuild(order)`, `adopt_current()` (pre-0.5 data becomes dataset 1).
  `city.py`: queries on it and map tiles (one read-only connection per thread, closed by `weakref.finalize` when
  the thread ends: each web request is a thread). `app.py` `swap_city()` installs new data while running
  (closes the old file first: Windows cannot replace an open file). Page: Building data box.
- `areas.py`: downloaded areas: Earth Engine's obstacle (Open Buildings on the surface model, read at `FINE_M` 2 m,
  highest of each `STEP_M` 4 m pixel kept: never lower than Earth Engine) and ground for a box, `computePixels` tiles
  through `ee_call()`, kept in `DATA/areas/<id>.npz` + `.json` (`MAX_KM2`). `los()` / `route()` sample them like
  Earth Engine (every `SAMPLE_M`, below one pixel: no pixel skipped), so `analysis.line_of_sight()` / `analyze()` /
  `estimate()` send only what no area holds to Earth Engine; an area is used only with the ground model it was
  downloaded with. `/api/areas` (estimate, download job, cancel, remove); page: Building data box, switch
  `[map] show_areas` (overlay; labels take the mouse, the boxes do not). test/test_areas.py checks every pixel
  Earth Engine would count is read and nothing farther than one pixel; `python3 areas.py compare MISSION`.
- `mission_io.py`: lossless read/write of INAV/mwp `.mission` files; `mission_edit.py`: waypoint edits through it.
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
- `feed.py`: shared live UAV state, `/latest` and `/stream` (SSE)
- `adsb_feed.py` (settings, fictional aircraft for `--adsb-demo`, airport lookup in `airports.csv`),
  `adsb_live.py` (adsb.fi, airplanes.live, adsb.lol and OpenSky polled in parallel, one thread each, `[adsb] sources`;
  raw answers merged by hex, newest `seen_pos` wins, then one `normalize()`; per-network counts in the status box; default sources `adsb.fi, adsb.lol, opensky`: airplanes.live answers feeder IPs only since Aug 2026 (403 = `refused`, retried every 30 min); adsb.lol allows 500 requests a day per IP without a key, so `budget()` paces it from its x-ratelimit headers or `DAILY`, `[adsb] adsblol_api_key` is sent as x-api-key to it only and never to the page; OpenSky (`opensky`, no account) answers a box in its own array format, turned into readsb rows by `from_opensky()` (`CONVERT`), 400 credits a day: paced by `budget()` from X-Rate-Limit-Remaining until 00:00 UTC, never under 10 s (`MIN_INTERVAL`); `source_notes` explain them in the status box), `adsb_diagnostics.py` (optional CSV logs): served at `/api/adsb`; page side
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
- `trace_log.py`: optional freeze/bug tracing to `logs/` (`config.ini [debug] trace`)
- `static/`: the page (`index.html`, `app.js`, telemetry panel `panel.*`); Leaflet is vendored, don't edit it.
  Next-waypoint card (app.js `showNext()`): `nextIdx` from route matching; `pinIdx` holds a waypoint (◀ ▶, or a
  waypoint moved near the UAV in flight: `holdIfFlying()`) until reached and left; `target` = a point placed by
  hand (right-click the map, ⌖), shown instead of the waypoints, kept in localStorage, never sent to the server.
  Home: `homeOverride` is what a check uses; `mapHome` is the one set on the map (kept for the next files, wins over the arm
  point), a saved check's own home does neither. Never pass a waypoint to `altBody()`: its `alt` is not a home height (0.578).
  `editErrors`: refused typed values only; they stop Save once. `worstEdge()` skips flat stretches that cannot matter
  (`cannotBeat()`): must give the numbers of looking at every step (test/test_page_los.js).
  A re-check of the same mission after an edit keeps the progress (`_sameWps`, `syncProgress()`). Waypoint markers
  sit above the home marker (zIndexOffset 850 > 800). Re-check box = `[waypoints] recheck_delay_s` (`/api/recheck_delay`).
- `test/`: hand-run tools (fake flight, GPS rate test, radio probe), not unit tests
- `paths.py`: `APP` (code, static) and `DATA` (everything the app writes). Never use `__file__` for data:
  the Windows build keeps data in `%LOCALAPPDATA%\uavmap`. `version.py`: the version number.
- `packaging/windows/`: `uavmap_win.py` (entry of uavmap.exe: browser, project ID, `--sign-in`,
  `--selftest`, building file drop), PyInstaller spec, Inno Setup script, icon. Uninstalling removes everything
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
  (`mission_io.parse()`, `geographic()`; test/test_route_parsing.py). Read and write config.ini as UTF-8 (surrogateescape when rewriting it);
  the Windows build runs in UTF-8 mode (uavmap.spec, checked by --selftest).
- INAV reports pitch with the opposite sign: `config.ini [horizon] invert_pitch = yes` is correct.
- Never commit generated or personal data: see `.gitignore` (sqlite, ground and edges npz, city_tiles,
  city_sources, missions, recordings, logs, config.ini, timing.json, telemetry_settings.json, project_id.txt, .venv).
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

Update `version.py` and `packaging/release-notes.md`, merge, and push one tag `vX.Y` matching the version. The Linux job and both Windows jobs (matrix: x64 = `windows-64bit`, x86 = `windows-32bit`, each built with a Python of its own bits) must pass before the publish job creates one GitHub release with three files: `uavmap-X.Y-linux.tar.gz`, `uavmap-X.Y-windows-64bit-setup.exe`, `uavmap-X.Y-windows-32bit-setup.exe`. PyOpenCL has no 32-bit Windows package: the 32-bit build uses numpy for the line of sight (rays.py falls back by itself). `uavmap.iss` takes `/DArch=x64|x86`; both share the AppId, so one replaces the other, and every install first removes `{app}\_internal` where uavmap.exe already is (old libraries). Manual workflow runs build artifacts for inspection. `packaging/release-notes-linux.md` / `-windows.md` are the older per-platform notes (history), not used by the workflow. NumPy is held at 2.3.x (build-constraints.txt; 1install.sh adds `numpy<2.4` through `PIP_CONSTRAINT` only when /proc/cpuinfo lacks sse4_2 or popcnt): 2.4+ needs x86-64-v2 and crashed on the user's pre-2009 Sony Vaio. Do not raise it without keeping old processors working. Platform differences in code go through `paths.WINDOWS`; the USB radio uses pyserial
on Windows only.

