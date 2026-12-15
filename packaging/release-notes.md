# UAVMap VERSION

All downloads below contain the same version.

- **Linux Mint or Ubuntu:** extract `uavmap-VERSION-linux.tar.gz`, enter the extracted `uavmap` folder, and run `sh 1install.sh`.
- **Windows 10 or 11, 64-bit (most computers):** run `uavmap-VERSION-windows-64bit-setup.exe`.
- **Windows 10 or 11, 32-bit:** run `uavmap-VERSION-windows-32bit-setup.exe`. Not sure which one? Settings > System > About > System type.

Installing over an existing copy keeps your settings and saved missions. You can install the 32-bit one over the 64-bit one (or the other way round): it replaces it.

The 32-bit version works out the line of sight on the processor only (no graphics card: there is no 32-bit PyOpenCL) and can use at most 2 GB of memory on 32-bit Windows (4 GB on 64-bit Windows), so very long line-of-sight checks may not fit. Use the 64-bit version when the computer can run it.

### New in VERSION

- **Waypoint editor: deleting or adding a waypoint could change the wrong one.** When two waypoints were exactly alike (for example a loop that ends where it started), deleting the later one deleted the first, and adding after it could put the new waypoint in the wrong place or split the mission in two. Fixed.
- **Route check: a waypoint inside a comment (`<!-- ... -->`) was checked as part of the route**, although INAV does not fly it, and editing that file then failed. Files written with 'single quotes' or with action numbers (1, 3, 8) now work too.
- Windows: config.ini is read as UTF-8 everywhere (a capital accented letter typed in a comment could make the app ignore its settings).
- WiFi telemetry: the manual and the test tools now use port 14550, like the app (they said 14551).
- Includes 0.576: runs on processors from before 2009 (Core 2, Athlon 64 X2).

UAVMap is a planning aid. Building and terrain datasets can omit obstacles.
