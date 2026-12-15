# UAVMap VERSION

All downloads below contain the same version.

- **Linux Mint or Ubuntu:** extract `uavmap-VERSION-linux.tar.gz`, enter the extracted `uavmap` folder, and run `sh 1install.sh`.
- **Windows 10 or 11, 64-bit (most computers):** run `uavmap-VERSION-windows-64bit-setup.exe`.
- **Windows 10 or 11, 32-bit:** run `uavmap-VERSION-windows-32bit-setup.exe`. Not sure which one? Settings > System > About > System type.

Installing over an existing copy keeps your settings and saved missions. You can install the 32-bit one over the 64-bit one (or the other way round): it replaces it.

The 32-bit version works out the line of sight on the processor only (no graphics card: there is no 32-bit PyOpenCL) and can use at most 2 GB of memory on 32-bit Windows (4 GB on 64-bit Windows), so very long line-of-sight checks may not fit. Use the 64-bit version when the computer can run it.

### Fixes in VERSION

- Mission export preserves the altitude shown in the editor and waits for pending input. Switching files or segments discards stale replies.
- The checker follows JUMP legs, including one repeated cycle for infinite loops. It refuses unsupported jumps and date-line crossings instead of showing partial results as clear.
- New offline maps support heights above 3,276.7 m. Recheck older saved missions and download any area flagged for clipped heights again. Missing waypoint data now displays a question mark.
- Radio profiles account for the interior of flat obstructions. Saved checks restore their home and reject profiles from a different location. Large terrain extents fall back to uniform sampling.
- Replay restores the recorded mission number and skips damaged frames. Older recordings default to mission 1. Switching ports resets telemetry. Expired ADS-B references no longer affect current aircraft.
- Building database replacement can recover from locked or invalid files. The chart finds the nearest sample by binary search, and identical obstacle profiles share encoding.
- Silent Windows uninstall preserves shared Earth Engine sign-in data. Linux releases now test clean installation and the legacy CPU upgrade path.

UAVMap is a planning aid. Building and terrain datasets can omit obstacles.
