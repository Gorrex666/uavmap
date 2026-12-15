# UAVMap VERSION

All downloads below contain the same version.

- **Linux Mint or Ubuntu:** extract `uavmap-VERSION-linux.tar.gz`, enter the extracted `uavmap` folder, and run `sh 1install.sh`.
- **Windows 10 or 11, 64-bit (most computers):** run `uavmap-VERSION-windows-64bit-setup.exe`.
- **Windows 10 or 11, 32-bit:** run `uavmap-VERSION-windows-32bit-setup.exe`. Not sure which one? Settings > System > About > System type.

Installing over an existing copy keeps your settings and saved missions. You can install the 32-bit one over the 64-bit one (or the other way round): it replaces it.

The 32-bit version works out the line of sight on the processor only (no graphics card: there is no 32-bit PyOpenCL) and can use at most 2 GB of memory on 32-bit Windows (4 GB on 64-bit Windows), so very long line-of-sight checks may not fit. Use the 64-bit version when the computer can run it.

### New in VERSION

- **Runs on older computers again (processors from before 2009, like Core 2 and Athlon 64 X2).** NumPy 2.4 and newer need SSE4.2, so 0.575 and earlier stopped at start there. The Windows installers now use NumPy 2.3.5; on Linux the installer picks NumPy 2.3 only when the processor needs it (run the install line again to update). Newer computers stay about as fast: NumPy still picks their faster instructions while running.

UAVMap is a planning aid. Building and terrain datasets can omit obstacles.
