# uavmap

Check an INAV mission against building and ground heights before you fly, and see the drone
live on the map. Made for Buenos Aires; works in other places that have building height data.

> **Planning aid only, not collision avoidance.** The building data is incomplete and partly out
> of date. Wires, masts, antennas, cranes and trees can be missing. Always check the route yourself.

## What it does

- **Checks the route** of an INAV / mwp `.mission` file: CLEAR, CAUTION, UNSAFE or INCOMPLETE, with the worst point of each leg.
- **Radio link:** line of sight and estimated signal from home, along the whole route.
- **Live telemetry** straight from an EdgeTX / ELRS radio, by USB or WiFi. It only listens.
- **FPV video** in the telemetry panel: analog 5.8 GHz, with a Wi-Fi card as the receiver (Kepyur's kp_live: included in the Windows installer; on Linux the installer offers to set up the card).
- **Two versions:** in the browser (plan, check, fly), or standalone: its own window for flying, much lighter for an old notebook.
- **Mission editor:** double-click the map to start a mission, drag the waypoints, save the file.
- **Records your flights** and replays them.
- **Works offline** for missions already checked, and for new ones inside the city data or a downloaded area.
- **Shows aircraft nearby** (ADS-B). Information only, not for avoiding traffic.

## Install

**Linux (Mint / Ubuntu, 64-bit):** paste this in a terminal. The same line updates it.

```sh
wget -qO- https://raw.githubusercontent.com/Gorrex666/uavmap/main/packaging/linux/1install.sh | sh
```

**Windows 10 / 11:** download the setup file from
[Releases](https://github.com/Gorrex666/uavmap/releases/latest) (64-bit for most computers) and
run it: `browser` or `standalone` in its name says which version. You can install both, they share
missions and settings. It is not signed: click *More info*, then *Run anyway*.

## Earth Engine ID

To check new missions the app gets heights from Google Earth Engine (inside the Buenos Aires
building data, only once). You need your own project ID, free for non-commercial use:

1. [Register here](https://code.earthengine.google.com/register) and create a project.
2. Copy its **ID** (like `ee-yourname`), not its name.
3. Give it to the installer, or write it in `config.ini`, under `[earthengine]`:
   `project = ee-yourname`

Help: [manuals/EARTH_ENGINE.md](manuals/EARTH_ENGINE.md)

## Start

Click the **uavmap** icon. The page opens at http://127.0.0.1:8766. For flying, the **uavmap standalone**
icon opens its own window instead.

No radio? Press **Load demo flight**, in the **Telemetry** section of the left panel.

## More

- [Manual](manuals/MANUAL.md): short, with pictures
- [All the details](manuals/DETAILS.txt)
- [Building data for other cities](manuals/BUILDING_DATA.md)
- [Field notebook](manuals/FIELD_INSTALL.txt)
- [Earth Engine help](manuals/EARTH_ENGINE.md)
- Everything is in the [manuals](manuals) folder

## Data and credits

Each dataset keeps its own licence:

| Data | Licence |
|---|---|
| FABDEM ground heights | CC BY-NC-SA 4.0, **non-commercial only**. Commercial work: start with `--ground copernicus` |
| Google Open Buildings (heights and outlines) | CC BY 4.0 |
| Tejido Urbano © Gobierno de la Ciudad de Buenos Aires | CC BY 2.5 AR |
| Map | © OpenStreetMap contributors |
| Aircraft (ADS-B) | [adsb.fi](https://github.com/adsbfi/opendata#terms) and [OpenSky Network](https://opensky-network.org/about/terms-of-use), non-commercial; [adsb.lol](https://adsb.lol/), ODbL |

The code is under the [MIT licence](LICENSE). [Leaflet](https://leafletjs.com/) has
[its own](static/LEAFLET_LICENSE).
