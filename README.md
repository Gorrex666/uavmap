# uavmap

Checks an INAV mission against building and ground heights before you fly, and shows the drone
live on the map. Made for Buenos Aires. It works in other places that have building height data.

> **Planning aid only, not collision avoidance.** The building data is incomplete and partly out
> of date. Wires, masts, antennas, cranes and trees can be missing. Always check the route yourself.

![The app with a mission open and a drone in flight](manuals/img/screen.png)

*Example with made-up buildings.*

## What it does

- **Checks the route** of an INAV / mwp `.mission` file: CLEAR, CAUTION, UNSAFE or INCOMPLETE.
- **Estimates the radio link** from home, along the whole route.
- **Makes and changes missions** on the map, and saves the file.
- **Shows live telemetry** from an EdgeTX / ELRS radio, by USB or WiFi. It only listens.
- **Shows FPV video:** analog 5.8 GHz, with a USB Wi-Fi card as the receiver.
- **Records every flight** and replays it.
- **Shows aircraft nearby** (ADS-B). Information only, not for avoiding traffic.
- **Works offline** for missions already checked, and for new ones inside the city data or a downloaded area.

You get two versions. They do the same and share your missions and settings:

| | |
|---|---|
| **uavmap** | In the browser |
| **uavmap standalone** | In its own window. Much lighter: for an old notebook |

## Install

**Linux (Mint / Ubuntu, 64-bit):** paste this in a terminal. The same line updates it.

```sh
wget -qO- https://raw.githubusercontent.com/Gorrex666/uavmap/main/packaging/linux/1install.sh | sh
```

**Windows 10 / 11:** download the setup file from
[Releases](https://github.com/Gorrex666/uavmap/releases/latest) (64-bit for most computers) and
run it. It is not signed: click *More info*, then *Run anyway*. To update, run a newer one.

## Get an Earth Engine ID

uavmap gets the heights for new missions from Google Earth Engine. You need your own project ID.
It is free for non-commercial use.

1. [Register here](https://code.earthengine.google.com/register) and create a project.
2. Copy its **ID** (like `ee-yourname`), not its name.
3. Linux: give it to the installer when it asks. Windows: Start menu > **uavmap - Earth Engine sign-in**.

Problems? [Earth Engine help](manuals/EARTH_ENGINE.md)

## Start

Click the **uavmap** icon (the page opens at http://127.0.0.1:8766) or the **uavmap standalone** icon.

No radio? Press **Load demo flight**, in the **Telemetry** section of the left panel.

## Read more

| | |
|---|---|
| [Manual](manuals/MANUAL.md) | How to use it. Short, with pictures |
| [Field notebook](manuals/FIELD_INSTALL.txt) | A second computer, for flying without internet |
| [Building data](manuals/BUILDING_DATA.md) | Another city, and downloaded areas |
| [Earth Engine](manuals/EARTH_ENGINE.md) | Setup and error messages |
| [All the details](manuals/DETAILS.txt) | Exactly how everything works |
| [Version history](CHANGELOG.md) | What changed in each version |

## Data and credits

Each dataset keeps its own licence:

| Data | Licence |
|---|---|
| FABDEM ground heights | CC BY-NC-SA 4.0, **non-commercial only**. For paid work start with `--ground copernicus` |
| Google Open Buildings (heights and outlines) | CC BY 4.0 |
| Tejido Urbano © Gobierno de la Ciudad de Buenos Aires | CC BY 2.5 AR |
| Map | © OpenStreetMap contributors |
| Aircraft (ADS-B) | [adsb.fi](https://github.com/adsbfi/opendata#terms) and [OpenSky Network](https://opensky-network.org/about/terms-of-use), non-commercial; [adsb.lol](https://adsb.lol/), ODbL |

The code is under the [MIT licence](LICENSE). [Leaflet](https://leafletjs.com/) has
[its own](static/LEAFLET_LICENSE). The FPV video uses [Kepyur](https://github.com/gilankpam/kepyur) (GPL-2.0).
