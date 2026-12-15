# UAVMap VERSION

All downloads below contain the same version.

- **Linux Mint or Ubuntu:** extract `uavmap-VERSION-linux.tar.gz`, enter the extracted `uavmap` folder, and run `sh 1install.sh`.
- **Windows 10 or 11, 64-bit (most computers):** run `uavmap-VERSION-windows-64bit-setup.exe`.
- **Windows 10 or 11, 32-bit:** run `uavmap-VERSION-windows-32bit-setup.exe`. Not sure which one? Settings > System > About > System type.

Installing over an existing copy keeps your settings and saved missions. You can install the 32-bit one over the 64-bit one (or the other way round): it replaces it.

The 32-bit version works out the line of sight on the processor only (no graphics card: there is no 32-bit PyOpenCL) and can use at most 2 GB of memory on 32-bit Windows (4 GB on 64-bit Windows), so very long line-of-sight checks may not fit. Use the 64-bit version when the computer can run it.

### Fixes in VERSION

**If you have 0.578, please update: its radio result can be too good.**

- **Wrong home height (0.578).** With home on WP1, moving or deleting WP1, or adding a waypoint before it, used the waypoint's altitude as the height of the ground station. A weak link could show as OK. Fixed. Saved checks made that way are recognised when you open them: press Calculate now.
- A home set with "Set home on map" stays when you open another mission file. Open a saved mission after arming and it follows the arm point again.
- Save works again after a refused edit, such as deleting a waypoint that a JUMP goes to.
- Missions with JUMP: moving a waypoint in flight no longer puts another waypoint on the card. A loop inside a loop is followed as INAV flies it.
- Fly-by-home waypoints are checked at home, where INAV flies them. Files that have them open again.
- The page now says that the flight home of an RTH is not checked.
- Radio numbers are redrawn about 4 times faster than in 0.578 on long routes, with the same results.
- Replay keeps the whole flight when the computer's clock was corrected in flight. New recordings do not jump.
- A saved mission opens with its last home height and altitude mode. Downloaded areas use half the memory again.

UAVMap is a planning aid. Building and terrain datasets can omit obstacles.
