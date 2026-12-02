Mission check and live telemetry map for INAV aircraft, for Linux (tested on Linux Mint).

**Planning aid only, not collision avoidance.** Building data is incomplete and misses wires, masts, antennas, cranes and trees.

### New in VERSION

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

Download `uavmap-VERSION-linux.tar.gz` below, then in a terminal:

```sh
tar -xzf uavmap-VERSION-linux.tar.gz -C ~
sh ~/uavmap/1install.sh
```

It installs Python and the libraries (asks for your password), adds the desktop and menu icon, and offers the Earth Engine sign-in. It asks for your Earth Engine project ID and saves it in `~/uavmap/config.ini` (`[earthengine] project`); change it there any time.

Or, without downloading anything first: `wget -qO- https://raw.githubusercontent.com/Gorrex666/uavmap/main/1install.sh | sh`

Building data: the installer offers the Buenos Aires download; later, use the **Building data** box in the page (Import file: for Buenos Aires, tejido.zip from BA Data). See [docs/BUILDING_DATA.md](https://github.com/Gorrex666/uavmap/blob/main/docs/BUILDING_DATA.md).

Try it with no account and no radio: `cd ~/uavmap && .venv/bin/python app.py --fake-obstacles --demo`
