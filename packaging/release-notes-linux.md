Mission check and live telemetry map for INAV aircraft, for Linux (tested on Linux Mint).

**Planning aid only, not collision avoidance.** Building data is incomplete and misses wires, masts, antennas, cranes and trees.

### Install

Download `uavmap-VERSION-linux.tar.gz` below, then in a terminal:

```sh
tar -xzf uavmap-VERSION-linux.tar.gz -C ~
sh ~/uavmap/1install.sh
```

It installs Python and the libraries (asks for your password), adds the desktop and menu icon, and offers the Earth Engine sign-in. It asks for your Earth Engine project ID and saves it in `~/uavmap/config.ini` (`[earthengine] project`); change it there any time.

Or, without downloading anything first: `wget -qO- https://raw.githubusercontent.com/Gorrex666/uavmap/main/1install.sh | sh`

Building data: the installer offers the Buenos Aires download; later, use the **Building data** box in the page (Download Buenos Aires, or Import file for another city). See [docs/BUILDING_DATA.md](https://github.com/Gorrex666/uavmap/blob/main/docs/BUILDING_DATA.md).

Try it with no account and no radio: `cd ~/uavmap && .venv/bin/python app.py --fake-obstacles --demo`
