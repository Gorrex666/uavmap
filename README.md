# uavmap

Mission planner and live telemetry map for ELRS radios, tested with Buenos Aires , in theory usable anywhere were you can get building height data.

- **Mission planner:** load an INAV / mwp `.mission` file and see building height and ground along
  the route around your planned altitudes. Each leg is marked UNSAFE / CAUTION / OK, plus
  line of sight and an estimated radio link quality from home.
- **Live telemetry straight from the radio** (EdgeTX / ELRS, USB or WiFi): the UAV on the
  map and a flight panel.
- **Mission editor**, **flight recordings**, and **works offline** for missions already checked.

> **Planning aid only. This is not collision avoidance.** The building data is
> incomplete and partly out of date, and no dataset reliably includes wires,
> masts, antennas, cranes or trees. Always check the route yourself.

## Requirements

- Linux or Windows 10/11
- Internet for the install and for checking new missions
- A free Google Earth Engine project ID (see below), only for checking new missions
- For live telemetry: an EdgeTX radio with ELRS (USB or WiFi)

## Install

**Linux (Mint / Ubuntu):** open a terminal and paste:

```sh
wget -qO- https://raw.githubusercontent.com/Gorrex666/uavmap/main/1install.sh | sh
```

It puts the app in `~/uavmap`, asks for your password once, and adds a **uavmap** icon to
the desktop and menu. It asks three things: download the Buenos Aires building data,
your Earth Engine project ID (Enter = later), and the Earth Engine sign-in.
**To update, paste the same line again.**

**Windows 10/11:** `uavmap-…-windows-setup.exe` from
[Releases](https://github.com/Gorrex666/uavmap/releases) (not signed: More info → Run anyway).

## Earth Engine project ID

Needed only to check **new** missions (it downloads building and ground heights). Free for
non-commercial use. Each user needs their own:

1. Open <https://code.earthengine.google.com/register>, sign in, choose non-commercial use,
   create a project.
2. Copy its **ID** (like `ee-yourname`), not its name.
3. Put it in `config.ini` in the app folder (`~/uavmap/config.ini`) and save:

   ```ini
   [earthengine]
   project = ee-yourname
   ```

No restart needed. If it doesn't work, the page and the terminal say what to fix. All the
details: [docs/EARTH_ENGINE.md](docs/EARTH_ENGINE.md).

## Use

- Click the **uavmap** icon: a terminal opens, then the page (http://127.0.0.1:8766).
- **Building data** box in the page: **Import file…** (Buenos Aires: `tejido.zip`, see
  [docs/BUILDING_DATA.md](docs/BUILDING_DATA.md)) or **Remove**.
- Radio over USB: plug it in and pick it in the page. The first time, log out and in once
  after installing.
- Settings: `config.ini` (comments in the file explain each one).
- Try it with no account and no radio: `cd ~/uavmap && .venv/bin/python app.py --fake-obstacles --demo`
- To show the informational aircraft simulation, add `--adsb-demo` to that command. The fictional aircraft appear near the map's initial view.
- Copy the `[adsb]` section from `config.ini.example` into your local `config.ini` to override the defaults. Set `enabled = off` to hide the overlay. Stale samples dim and expired samples disappear.
- Set `diagnostic_logging = on` in `[adsb]` to record demo snapshot processing time and synthetic sample age in CSV files under `logs/adsb` in the data directory. The CSV measures activity inside the simulation.
- For an informational live overlay, add `--adsb-live LAT LON` when starting UAVMap without `--demo`. The coordinates are the fixed query center sent to [adsb.fi](https://adsb.fi/). Use live mode only for personal, non-commercial use under the [adsb.fi terms](https://github.com/adsbfi/opendata#terms). Coverage depends on reception and the API.
- Live mode defaults to five seconds between provider queries, a 10 km display radius, and a maximum barometric altitude of 3,000 m. The labels show initial bearing from the query center and barometric altitude converted to metres. Use independent flight information for operational decisions.

Full manual: [README.txt](README.txt). Field notebook: [FIELD_INSTALL.txt](FIELD_INSTALL.txt).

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
