# uavmap

Mission planner and live telemetry map for ELRS radios, tested with Buenos Aires , in theory usable anywhere were you can get building height data.

- **Mission planner:** load an INAV / mwp `.mission` file and see building height and ground along
  the route around your planned altitudes. Each leg is marked UNSAFE / CAUTION / OK, plus
  line of sight and an estimated radio link quality from home.
- **Live telemetry straight from the radio** (EdgeTX / ELRS, USB or WiFi): the UAV on the
  map and a flight panel.
- **Line of sight with a ray every 2 m** along the whole route, whatever its length (**Automatic**
  precision, or Custom), with **adaptive rays** (dense where the view from home
  changes fast, sparse where nothing can get in the way). Inside the city data a 16 km route
  takes about a second, needs **no Earth Engine** and works offline.
- **Make a mission on the map:** double-click to place the first waypoint and each next one, or
  press the middle mouse button for a small menu (waypoint, home, target).
- **Mission editor**, **flight recordings**, and **works offline** for missions already checked.
- **Demo flight:** the **Load demo flight** button (bottom of the left panel) replays a recorded
  flight with its mission, so you can try the map and the flight panel with no radio.

> **Planning aid only. This is not collision avoidance.** The building data is
> incomplete and partly out of date, and no dataset reliably includes wires,
> masts, antennas, cranes or trees. Always check the route yourself.

## Requirements

- Linux (64-bit) or Windows 10/11
- A processor from about 2006 on (SSE3: Intel Core 2, AMD Athlon 64 X2 or newer); 2 GB of
  memory, 4 GB for long line-of-sight checks
- Internet for the install and for checking new missions
- A free Google Earth Engine project ID (see below), for checking new missions outside the city
  data (inside it, only once, to download the city's ground heights)
- No graphics card needed ([docs/GRAPHICS_CARD.md](docs/GRAPHICS_CARD.md))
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

**Windows 10/11:** `uavmap-…-windows-64bit-setup.exe` (or `…-windows-32bit-setup.exe` on 32-bit
Windows) from [Releases](https://github.com/Gorrex666/uavmap/releases) (not signed: More info → Run anyway).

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
  [docs/BUILDING_DATA.md](docs/BUILDING_DATA.md)), instead of or added below the data you have
  (several datasets, highest first, arrows to reorder), or **Remove**.
  **Downloaded areas**: Open Buildings and ground heights for a box (*This mission's area* or
  *Draw a box*), downloaded once and kept on this computer, so checks there need no Earth Engine
  (long flights in seconds, and offline). The switch *Downloaded areas on the map* draws them.
- **Calculation precision** menu: the line under it shows the route length, the rays and the
  time it should take on this computer. The **Line of sight** box turns the rays off (route
  check only); **Calculate now** works them out later.
- Radio over USB: plug it in and pick it in the page. The first time, log out and in once
  after installing.
- Settings: `config.ini`. It lists every setting, with a note on each in a README at the end of the file. You can edit it in the box at the bottom of the left panel: **Save** writes it (a file with a mistake is refused), and most settings are used at once.
- Try it with no account and no radio: `cd ~/uavmap && .venv/bin/python app.py --fake-obstacles --demo`
- **Aircraft (ADS-B):** real aircraft around an airport, from [adsb.fi](https://adsb.fi/), [adsb.lol](https://adsb.lol/) (500 requests a day without a key, so it is paced to that; a free key goes in `[adsb] adsblol_api_key`; [airplanes.live](https://airplanes.live/) only answers computers that feed it, add it to `sources` if yours does) and the [OpenSky Network](https://opensky-network.org/) (no account: 400 requests a day, paced the same way; its own receivers), asked in parallel (each network has its own receivers; an aircraft seen by several is shown once, newest position wins; hover the status box to see how many each one sends; `[adsb] sources`), on by default. Set the airport in `config.ini`, `[adsb] airport`: ICAO or IATA code (default `SABE`, Aeroparque; `SAEZ` or `EZE` for Ezeiza); a change is picked up without restart. The round **✈** button above the theme button (bottom right) turns the aircraft on and off and saves it in `config.ini` (`enabled`); while off, nothing is asked from either network. The small box at the top left shows a status dot (green connected, yellow waiting, red no data or a wrong airport code), the airport (click it to fit the area on the map) and the radius in km; hover it for details. Its **A** button turns the gliding between updates on and off (saved as `animate_aircraft`).
- Defaults: within 10 km of the airport, below 3,000 m, ground traffic hidden, a new query to each network every second (the most they allow: `live_refresh_ms`). Hovering the status box shows how many aircraft these filters hid and why. To see more, raise `fetch_radius_km` and `display_radius_km` (keep them equal), `max_altitude_m`, or set `hide_ground_aircraft = no`. Labels: bearing from your drone to the aircraft (none while there is no drone position) and height in metres above sea level, like the rest of the map: the aircraft's GNSS altitude minus the local geoid height (EGM96). Aircraft that send only barometric altitude are corrected by the difference seen on the others; `~` marks one that could not be corrected, `GND` one on the ground. Between updates each aircraft moves along its track at its reported ground speed, redrawn on every screen refresh (`animate_aircraft = no` turns this off; `[map] aircraft_icon_rate` caps the rate). When a new report puts an aircraft somewhere else than its glide, the difference is blended out over a second (`smoothing_ms`) instead of the icon jumping. Old positions dim, then disappear. Every ADS-B setting is listed in `config.ini` `[adsb]`, with a note on each in the README at the end of the file.
- Information only, not for avoiding traffic: many aircraft and drones send no ADS-B, and coverage depends on reception. Use it for personal, non-commercial use under the [adsb.fi terms](https://github.com/adsbfi/opendata#terms), the [airplanes.live API terms](https://airplanes.live/api-guide), the [OpenSky terms of use](https://opensky-network.org/about/terms-of-use) and adsb.lol's [ODbL](https://opendatacommons.org/licenses/odbl/) open data licence. Use independent flight information for operational decisions.
- At map zoom level 17 and above, the small cyan diamond shows the estimated current position of a moving aircraft. It leads the existing icon along its reported ground track by `[adsb] aircraft_position_lead_ms` (default `330` ms, measured with aircraft animation on). Set it to `0` to hide the diamonds.
- `--adsb-live LAT LON` uses a fixed point instead of the airport. `--demo` shows no aircraft; `--demo --adsb-demo` shows three fictional ones.
- Set `diagnostic_logging = on` in `[adsb]` to record provider and snapshot timing in CSV files under `logs/adsb` in the data directory.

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
| Aircraft positions (ADS-B) | [adsb.fi](https://adsb.fi/) open data and the [airplanes.live](https://airplanes.live/) API (personal non-commercial use), [adsb.lol](https://adsb.lol/) API (ODbL), [The OpenSky Network](https://opensky-network.org/) (non-commercial use) |
| Airport list (`airports.csv`) | [OurAirports](https://ourairports.com/data/), public domain |
| Geoid heights in `airports.csv` | EGM96 (NGA), public domain |

[Leaflet](https://leafletjs.com/) is included in `static/` under its own licence
(`static/LEAFLET_LICENSE`).

## Licence

The code is under the MIT licence: see [LICENSE](LICENSE).
