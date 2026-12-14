# UAVMap VERSION

All downloads below contain the same version.

- **Linux Mint or Ubuntu:** extract `uavmap-VERSION-linux.tar.gz`, enter the extracted `uavmap` folder, and run `sh 1install.sh`.
- **Windows 10 or 11, 64-bit (most computers):** run `uavmap-VERSION-windows-64bit-setup.exe`.
- **Windows 10 or 11, 32-bit:** run `uavmap-VERSION-windows-32bit-setup.exe`. Not sure which one? Settings > System > About > System type.

Installing over an existing copy keeps your settings and saved missions. You can install the 32-bit one over the 64-bit one (or the other way round): it replaces it.

The 32-bit version works out the line of sight on the processor only (no graphics card: there is no 32-bit PyOpenCL) and can use at most 2 GB of memory on 32-bit Windows (4 GB on 64-bit Windows), so very long line-of-sight checks may not fit. Use the 64-bit version when the computer can run it.

### New in VERSION

- **Windows 32-bit installer**, next to the 64-bit one.
- **Telemetry: a radio link lost in flight no longer forgets home.** Since 0.573, 30 s without telemetry cleared home and the last position, so when the link came back the app said "home unknown". Now home and the last position stay; only when the aircraft comes back disarmed is the next arm counted as the first one (new battery), as before 0.573.
- Windows: an update removes the libraries of the version installed before, so nothing old is left in the program folder.
- Line of sight: a check that finishes while another one saves a large result no longer holds up the progress of the others.

UAVMap is a planning aid. Building and terrain datasets can omit obstacles.
