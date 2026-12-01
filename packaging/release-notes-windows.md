Mission check and live telemetry map for INAV aircraft, for Windows 10 and 11 (64-bit).

**Planning aid only, not collision avoidance.** Building data is incomplete and misses wires, masts, antennas, cranes and trees.

### Install

Download `uavmap-VERSION-windows-setup.exe` below and run it. No administrator rights needed.
The installer is not signed, so Windows may show "Windows protected your PC": click **More info** → **Run anyway**.

- **uavmap** (Start menu / desktop): starts the app and opens it in the browser. The first time it asks for your Earth Engine Cloud project ID (Enter skips it).
- **uavmap - Earth Engine sign-in**: sign in once, to check new missions.
- **uavmap data folder** (`%LOCALAPPDATA%\uavmap`): `config.ini`, city data, missions, recordings. Kept when you update or uninstall.
- Windows Firewall asks once: allow it, for telemetry over WiFi (UDP).
- Radio over USB: pick the radio's COM port in the page (Device Manager → Ports shows which one).
- Building data: in the page, **Building data** → **Download Buenos Aires**, or **Import file** for another city ([docs/BUILDING_DATA.md](https://github.com/Gorrex666/uavmap/blob/main/docs/BUILDING_DATA.md)).

First Windows version: tested by the build on GitHub's Windows machine (self-test, demo mode, silent install), not yet with a real radio. Please report problems in Issues.
