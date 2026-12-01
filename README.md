# uavmap

A mission editor and live telemetry map for INAV aircraft, made for
Buenos Aires but usable anywhere.

- **Mission check:** load an INAV / mwp `.mission` file and see, along the whole
  route, how high the buildings and ground are compared with your planned altitudes.
  Each leg is marked UNSAFE / CAUTION / OK, and you get line of sight and an
  estimated radio link from your home point.
- **Live telemetry straight from the radio** (EdgeTX / ELRS over USB or WiFi,
  CRSF): the UAV on the map and on the route graph, plus a telemetry panel with
  link, attitude, speed, altitude, vertical speed and battery. mwp is not needed.
- **Mission editor:** move, add and delete waypoints on the map and save the file.
- **Flight recordings:** every flight is saved and can be replayed.
- **Works offline in the field** once missions are analyzed.

> **Planning aid only. This is not collision avoidance.** The building data is
> incomplete and partly out of date, and no dataset reliably includes wires,
> masts, antennas, cranes or trees. Always check the route yourself.

## Download

Ready-made packages are on the [Releases](https://github.com/Gorrex666/uavmap/releases) page:

- **Windows 10/11**: `uavmap-…-windows-setup.exe`. Run it (no administrator rights needed; the
  installer is not signed, so Windows may ask: More info → Run anyway). Start menu: **uavmap**,
  **uavmap - Earth Engine sign-in** and **uavmap data folder** (`%LOCALAPPDATA%\uavmap`, where
  `config.ini`, city data and missions are kept). For the radio over USB, pick its COM port in the page.
- **Linux**: `uavmap-…-linux.tar.gz`. `tar -xzf uavmap-*-linux.tar.gz -C ~` then
  `sh ~/uavmap/1install.sh`.

Or install from source as below.

## Requirements

- Linux (tested on Linux Mint) with Python 3, or Windows 10/11 (installer above).
- A Google account with **your own** Google Cloud project registered for
  [Earth Engine](https://earthengine.google.com/) (free for non-commercial use).
  It's used to download building and ground heights. See
  [Earth Engine setup](#earth-engine-setup). You can try the app without one
  (see "Try it" below).
- For live telemetry: an EdgeTX radio with ELRS, over USB (Serial VCP,
  Telemetry Mirror) or WiFi (ELRS backpack, UDP).

## Install

```sh
git clone https://github.com/Gorrex666/uavmap.git
cd uavmap
sh 1install.sh      # libraries, desktop + menu icon, Earth Engine project and sign-in
```

The last step of `1install.sh` asks for **your** Earth Engine project ID and signs you in.
Get the project first: see [Earth Engine setup](#earth-engine-setup) below.

Start it with the **uavmap** icon on the desktop or in the menu: a terminal opens and the
page (http://127.0.0.1:8766) opens by itself. From a terminal: `./run_mid.sh`.

`1install.sh` asks for your password once (system packages) and can be run again at any
time. Only the icons again: `sh install_launcher.sh`.

## Earth Engine setup

The app uses Google Earth Engine to download building and ground heights for **new**
missions. Missions already analyzed work without it (also offline). Earth Engine needs a
**Google Cloud project of your own**: the app doesn't come with one, and you can't use
someone else's project unless its owner gives your Google account access.

**1. Register a Cloud project for Earth Engine**

1. Open <https://code.earthengine.google.com/register> and sign in with your Google account.
2. Choose the type of use that applies to you (non-commercial use is free), then create a
   new Cloud project or pick one you have. This also turns on the Earth Engine API for it.
3. Copy the **project ID**. It's in the project picker at the top of
   <https://console.cloud.google.com>, in the *ID* column (not the name). It looks like
   `ee-yourname` or `my-project-123456`.

**2. Put the project ID in `config.ini`**

`1install.sh` asks for it and saves it. To set or change it later:

```sh
.venv/bin/python ee_setup.py --set my-project-123456
```

or edit `config.ini` by hand (restart the app after changing it):

```ini
[earthengine]
project = my-project-123456
```

`config.ini` is never uploaded to GitHub (`.gitignore`), so your project ID stays on
your PC. `UAVMAP_PROJECT=...` or `app.py --project ...` override it. Older installs kept
it in `project_id.txt`: that still works, and `1install.sh` moves it to `config.ini`.

**3. Sign in and check**

`1install.sh` signs you in (a browser opens) and checks everything. To do it by hand:

```sh
.venv/bin/earthengine authenticate     # once; saved in ~/.config/earthengine, not in the app folder
.venv/bin/python ee_setup.py           # checks the project and every dataset the app uses
.venv/bin/python ee_setup.py --at -32.95 -60.66   # ...also at your flying area (lat lon)
```

On Windows, use the Start menu item **uavmap - Earth Engine sign-in**: it signs you in,
asks for the project ID if it's missing and runs the same check.

`ee_setup.py` prints OK or FAILED for each dataset (Open Buildings 2.5D, Copernicus DEM,
FABDEM) and for the query the app runs. Open Buildings only covers parts of the world
(Africa, Latin America, South and Southeast Asia); elsewhere, import local building data
(see "Other cities and data sources").

**If something goes wrong**

The app, the installer and `ee_setup.py` say what's wrong in plain words. The usual ones:

| Message | What to do |
|---|---|
| The project ID is still the example value | Put your own project ID in `config.ini` (step 2). |
| `... is not a valid Cloud project ID` | Use the project **ID**, not its display name (step 1.3). |
| Your Google account can't use project ... (`Caller does not have required permission to use project`) | Wrong project ID, or you signed in with another Google account. Check the ID, then sign in again with the right account: `.venv/bin/earthengine authenticate --force`. If someone else owns the project, they must give your account the **Service Usage Consumer** role (Cloud console > IAM & Admin > IAM). |
| ... is not registered for Earth Engine | Register the project (step 1). |
| The Earth Engine API is off | Cloud console > APIs & Services > Library > *Google Earth Engine API* > Enable. |
| Not signed in to Earth Engine | `.venv/bin/earthengine authenticate` |

### Buenos Aires city buildings (optional, much better inside the city)

Download the city's **Tejido Urbano** shapefile from
[BA Data](https://data.buenosaires.gob.ar/), then:

```sh
sh 1install.sh /path/to/tejido.shp       # or: .venv/bin/python build_city.py /path/to/tejido.shp
```

This creates `city_buildings.sqlite` (about 230 MB, takes about a minute). Outside
the city, Google Open Buildings is used.

### Other cities and data sources

You can use building data from another city, OpenStreetMap, Overture Maps or a
global dataset instead. [docs/BUILDING_DATA.md](docs/BUILDING_DATA.md) lists where to
get it and shows how to import it, step by step.

## Try it without an account or a radio

```sh
.venv/bin/python app.py --fake-obstacles --demo
```

Or, with the app running and "Radio over WiFi (UDP)" selected, load
`test/dummy_mission.mission` and run `python3 test/fake_flight.py`. It pretends
to be the radio and flies the mission.

## Settings

`config.ini` is created at the first start. Edit and save it; the app picks up
changes within a few seconds. Among other things:

```ini
[earthengine]
project = my-project-123456   # your Earth Engine Cloud project ID

[horizon]
invert_pitch = yes      # INAV sends pitch with the opposite sign
invert_roll = no
panel_style = pfd       # pfd = flight display (default), classic = round horizon

[map]
building_layers = city, openbuildings   # where both have buildings, only the first is drawn
```

All the details (precision levels, home position, telemetry setup, field
notebook install, test tools) are in [README.txt](README.txt) and
[FIELD_INSTALL.txt](FIELD_INSTALL.txt).

## Data and credits

The app downloads or builds these datasets on your machine. They are not in
this repository, and each keeps its own licence:

| Data | Licence |
|---|---|
| FABDEM ground heights (default) | CC BY-NC-SA 4.0: **non-commercial use only**. For commercial work start with `--ground copernicus`. |
| Google Open Buildings 2.5D | CC BY 4.0 |
| Tejido Urbano © Gobierno de la Ciudad de Buenos Aires | CC BY 2.5 AR |
| Background map | © OpenStreetMap contributors |

[Leaflet](https://leafletjs.com/) is included in `static/` under its own licence
(`static/LEAFLET_LICENSE`).

## Licence

The code is under the MIT licence: see [LICENSE](LICENSE).
