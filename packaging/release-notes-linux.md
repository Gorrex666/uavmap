Mission check and live telemetry map for INAV aircraft, for Linux (tested on Linux Mint).

**Planning aid only, not collision avoidance.** Building data is incomplete and misses wires, masts, antennas, cranes and trees.

### Install

Download `uavmap-VERSION-linux.tar.gz` below, then in a terminal:

```sh
tar -xzf uavmap-VERSION-linux.tar.gz -C ~
sh ~/uavmap/1install.sh
```

It installs Python and the libraries (asks for your password), adds the desktop and menu icon, and offers the Earth Engine sign-in. Put your Earth Engine Cloud project ID in `~/uavmap/project_id.txt`.

Buenos Aires city buildings (optional): `sh ~/uavmap/1install.sh /path/to/tejido.shp`, or see [docs/BUILDING_DATA.md](https://github.com/Gorrex666/uavmap/blob/main/docs/BUILDING_DATA.md) for other cities and sources.

Try it with no account and no radio: `cd ~/uavmap && .venv/bin/python app.py --fake-obstacles --demo`
