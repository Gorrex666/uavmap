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
- No accounts, no radio: `.venv/bin/python app.py --fake-obstacles --demo`, then open http://127.0.0.1:8766
- Real data: `./run_mid.sh` (also run_low / run_high). The Earth Engine project ID comes from
  `--project`, `UAVMAP_PROJECT`, `config.ini [earthengine] project` or the old `project_id.txt`
  (all git-ignored; never commit an ID). `ee_setup.py` resolves it, explains Earth Engine errors
  and checks every dataset (`python3 ee_setup.py`).
- Fake radio over WiFi: start the app with source "Radio over WiFi (UDP)", load
  `test/dummy_mission.mission`, then `python3 test/fake_flight.py`.
- Checks: `python3 -m py_compile *.py test/*.py`, `sh -n *.sh`, `node --check static/app.js`,
  the ADS-B tests (`python3 -m unittest discover -s test`, `node --test test/test_adsb_render.js`),
  then start the app in demo mode.

## Layout

- `app.py`: HTTP server and `/api/*` routes, start-up, Earth Engine init (through `ee_setup.py`)
- `ee_setup.py`: Earth Engine project ID (config.ini), plain error messages, dataset check; used by
  app.py, 1install.sh and the Windows launcher. Add new Earth Engine datasets to its DATASETS list.
- `analysis.py`: mission parsing, route sampling, obstacle and line-of-sight checks; precision PRESETS (LOW/MID/HIGH)
- `build_city.py`: imports building data (.zip/.shp/.geojson(l), WGS84-compatible datums) into
  `city_buildings.sqlite`: `inspect()` lists the number fields and guesses height/floors (the page
  shows them to confirm), `build()`, `--download-ba` for Tejido Urbano; `job()` runs it for the page.
  `city.py`: queries on it and map tiles. `app.py` `swap_city()` installs new data while running
  (closes the old file first: Windows cannot replace an open file). Page: Building data box.
- `mission_io.py`: lossless read/write of INAV/mwp `.mission` files; `mission_edit.py`: waypoint edits through it
- `radio_feed.py`: CRSF reader (USB serial or UDP); reads config.ini (`config()`, which also converts an older
  file once). `config_layout.py`: every setting, its default and its note; `render()` is the default config.ini
  (settings first, README at the end; config.ini.example is a copy). A new setting goes there.
- `feed.py`: shared live UAV state, `/latest` and `/stream` (SSE)
- `adsb_feed.py` (settings, fictional aircraft for `--adsb-demo`, airport lookup in `airports.csv`),
  `adsb_live.py` (adsb.fi), `adsb_diagnostics.py` (optional CSV logs): served at `/api/adsb`; page side
  `static/adsb*.js`. Without `--demo` the default is live around `config.ini [adsb] airport` (ICAO
  or IATA, default SABE); `--adsb-live LAT LON` is a fixed point; plain `--demo` has no aircraft. The map's
  aircraft button POSTs `/api/adsb` and saves `[adsb] enabled`; off = no requests to adsb.fi. Live markers are
  moved between updates by dead reckoning (ground speed + track, `predict()` in `static/adsb.js`, every screen frame):
  settings `animate_aircraft`, `animation_fps`. `prediction_enabled` / `prediction_delay_ms` belong to the user's
  own real-time-position feature: never reuse or rewrite them. Label bearing: from the drone (`ADSB.setOrigin()`,
  called from `placeUav()` in app.js), not from the airport.
- `trace_log.py`: optional freeze/bug tracing to `logs/` (`config.ini [debug] trace`)
- `static/`: the page (`index.html`, `app.js`, telemetry panel `panel.*`); Leaflet is vendored, don't edit it
- `test/`: hand-run tools (fake flight, GPS rate test, radio probe), not unit tests
- `paths.py`: `APP` (code, static) and `DATA` (everything the app writes). Never use `__file__` for data:
  the Windows build keeps data in `%LOCALAPPDATA%\uavmap`. `version.py`: the version number.
- `packaging/windows/`: `uavmap_win.py` (entry of uavmap.exe: browser, project ID, `--sign-in`,
  `--selftest`, building file drop), PyInstaller spec, Inno Setup script, icon
- `.github/workflows/release.yml`: builds and publishes releases (see Releases below)

## Rules

- Planning aid only, not collision avoidance. Keep the safety wording in the docs and UI.
- Telemetry is listen-only: never send anything to the radio or the aircraft.
- Keep the app working offline for missions already analyzed (cached in `missions/`).
- `mission_io` must keep every part of a mission file it doesn't understand (load + save = same mission).
- INAV reports pitch with the opposite sign: `config.ini [horizon] invert_pitch = yes` is correct.
- Never commit generated or personal data: see `.gitignore` (sqlite, npz, city_tiles, missions,
  recordings, logs, config.ini, telemetry_settings.json, project_id.txt, .venv).
- FABDEM ground data is non-commercial (CC BY-NC-SA); `--ground copernicus` is the commercial option.
- The user writes plain, short English; keep docs and messages in that style.

## Workflow

- Every change goes on its own branch with a pull request. Never push to `main` directly.
- Merge your own pull requests yourself, right after the checks in "Run and test" pass
  (the user chose this). Then tell the user to run `git pull` in `~/Downloads/uavmap`.
- If a check fails or GitHub refuses the merge, leave the pull request open and say why.

## Releases

Bump `version.py`, merge, then push two tags on that commit: `vX.Y-linux` and `vX.Y-windows`
(must match version.py). Each tag runs `.github/workflows/release.yml`, which tests the build
(Linux demo mode; Windows self-test, demo mode, silent install) and creates the GitHub release with
its package. Platform differences in code go through `paths.WINDOWS`; the USB radio uses pyserial
on Windows only.

## Known issue

The WiFi telemetry UDP port is inconsistent: `config.ini` / `radio_feed.py` default to 14550
(what the TX12 backpack actually uses), but the page's port box, README.txt and the test tools
default to 14551.
