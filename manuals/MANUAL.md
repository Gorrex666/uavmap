# uavmap manual

For version 0.602. Short, with pictures. Every detail is in [DETAILS.txt](DETAILS.txt).

> **Planning aid only, not collision avoidance.** Wires, masts, antennas, cranes, trees and new
> buildings can be missing. Always check the route yourself.

## The screen

![The app with a mission open and a drone in flight](img/screen.png)

*Example with made-up buildings.*

| Number | What it is |
|---|---|
| **1** | Open a `.mission` file, or a saved one |
| **2** | The result of the check |
| **3** | Your route on the map |
| **4** | Your route from the side |
| **5** | Next waypoint and distance |
| **6** | Flight panel: drag it by its top. Pull it at a side, the bottom or the corner: it keeps its shape. Its top bar and buttons keep their size |
| **7** | **Telemetry**: where the telemetry comes from (your radio) |
| **8** | Save the mission |

## The left panel

| | |
|---|---|
| <img src="img/panel-1.png" width="320" alt="Left panel, top half, numbered"> | <img src="img/panel-2.png" width="320" alt="Left panel, bottom half, numbered"> |

Seven sections. Click a title to fold or open it; the app remembers. Folded, it shows its main value.
Hover over a setting in the app: it says what it does.

| Number | What it is |
|---|---|
| **1** | **Mission**: open a `.mission` file. **Saved**: ones checked before, they open offline. **Clear all** removes them |
| **2** | The result of the check. **Details of the check** under it |
| **3** | Where home is: **Set home on map**, back to the file's (**Reset**), or where the drone armed (**Follow UAV home**) |
| **4** | **Home m ASL**: home height above the sea |
| **5** | **WP heights**: how the mission's heights are read: Auto (as in the file), above home, or above the sea |
| **6** | **Margin**: how high above everything counts as clear (10 m) |
| **7** | **Buildings**: which building data the check uses |
| **8** | **Radio**: your radio (for the line of sight) |
| **9** | **Precision**: Automatic, or Custom (your numbers in config.ini). **Re-check**: seconds to wait after a waypoint edit. **Line of sight**: the radio check, off = faster |
| **10** | Telemetry **From**: radio on USB, over WiFi, or a recording |
| **11** | **Home is set at**: which arm sets home. Also: send it on to mwp |
| **12** | **Flight panel window**, **Video receiver…** (see FPV video), **Load demo flight** |
| **13** | **Map shows**: which buildings. Also: downloaded areas on the map, the approach scope (zoomed view near a waypoint), GPS coordinates at the mouse, Open Buildings on the graph |
| **14** | Building data of your city: **Import file…**, or **Remove** |
| **15** | **Downloaded areas**: for flying without internet (see Fly without internet) |
| **16** | **All settings (config.ini)**: change, **Save**. **Reload** shows the file as it is |
| **17** | **Save mission** (with your edits) as a `.mission` file |
| **18** | Hide the panel |

## Check a mission

Press **Choose File** and pick your mission. It is checked by itself.

| Result | Meaning |
|---|---|
| **CLEAR** | At least 10 m above everything in the data, up to 20 m to each side |
| **CAUTION** | Less than 10 m above a building or the ground |
| **UNSAFE** | Lower than a building or the ground |
| **INCOMPLETE** | No data for part of the route: that part was not checked |

The 10 m is the **Margin** box. It also covers the drone's GPS height being wrong (15 m in a real flight): raise it if your GPS is poor.

**Your route on the map (3):**

| You see | It is |
|---|---|
| White, orange, red | Buildings: OK, caution, unsafe |
| Whole line | Full radio signal (or no line of sight yet) |
| Dashes | Weak signal: the wider the gaps, the weaker |
| Dots | Signal lost |

**The graph (4):**

| You see | It is |
|---|---|
| Green line | Your flight |
| Red | Buildings under the route |
| Orange | The tallest thing near the route plus the margin: stay above it |
| Dotted grey | Below it the radio link is lost |
| Dashed grey | Above it the radio signal is full |
| Orange or red on the green line | The radio link is weak or lost there |
| Purple triangle | A building that blocks the radio. The list at the top left has them all, the worst first. Same number = together they block one stretch of the route (×7 = 7 buildings) |

## Make or change a mission

| Do this on the map | What happens |
|---|---|
| **Right-click** | Opens a small menu (below) |
| **Double-click** | Adds a waypoint. With nothing open, it starts a new mission, 100 m above the ground |
| **Drag** a waypoint | Moves it |
| **Click** a waypoint | Opens its box (below) |
| **Middle click** | Places a target, for example a drop zone. Right-click the target to remove it |

<img src="img/waypoint.png" width="305" alt="Waypoint box"> <img src="img/menu.png" width="245" alt="Right-click menu">

In the waypoint box: the height, then how many metres it is above the buildings (+50). Below, the
speed and the type. **+** adds a waypoint before or after. **‹ ›** go to the next box. The **trashcan** deletes.

Then press **Save mission**. The app never sends anything to the drone: load the saved file
in INAV yourself.

## Fly with live telemetry

1. Choose your radio in **Telemetry > From**:
   - **USB:** on the radio, USB mode *Serial (VCP)*, and in EdgeTX *System > Hardware > USB-VCP =
     Telemetry Mirror*. On Windows, type its port, like `COM3`.
   - **WiFi:** ELRS backpack telemetry, port 14550. Close mwp first.
2. Open your mission.
3. Arm. Home moves to where the drone armed.

**The next waypoint card (5):**

| A is orange: automatic | A is grey: manual | Within 50 m |
|---|---|---|
| <img src="img/card-auto.png" width="266" alt="Card in automatic"> | <img src="img/card-manual.png" width="266" alt="Card in manual"> | <img src="img/card-near.png" width="266" alt="Zoomed view near the waypoint"> |
| Goes to the next waypoint by itself | Stays on the waypoint you chose with ◀ ▶ | Shows the drone over the waypoint, zoomed |

## The standalone version: its own window

Everything the browser version does, without a browser: make and change missions, check them, fly. On an old
notebook it needs about a quarter of the work in flight.

![The standalone window with a drone in flight](img/window.png)

| Number | What it is |
|---|---|
| **1** | The left panel, as in the browser: same sections, same names, same order. ◀ hides it |
| **2** | The result of the check, and the clearance now |
| **3** | **Save mission**: the mission with your changes, as a file |
| **4** | Next waypoint |
| **5** | Flight panel. The camera buttons (when there is a receiver) are in its top bar |
| **6** | Your route from the side |
| **7** | What the map shows |
| **8** | Aircraft on or off, light or dark |

Only here: **Map and graph** also has the height graph on or off, full screen, and the size of everything.

| Start it | |
|---|---|
| Linux | The **uavmap standalone** icon, or `./run.sh --window` in the app folder |
| Windows | The **uavmap standalone** icon, on the desktop or in the Start menu |

- Missions: as in the browser. Double click = add a waypoint, drag it to move it, click it for its height, speed and type.
- Mouse: as in the browser (drag, right click = menu, middle click = target).
- The arrow ↗ in the flight panel's top bar: the panel in its own window, for a second screen. Close that window: it comes back.
- Keys: **Ctrl S** save mission, **F** whole mission, **C** to the drone, **+ -** zoom, **Space** play or pause a recording, **F11** full screen.
- Close the window: uavmap stops too.

## FPV video

The drone's analog video, under the speed and altitude, in the telemetry panel. A Wi-Fi card
works as the 5.8 GHz receiver. Nothing is sent to the drone.

| On the drone | On this computer |
|---|---|
| Any analog 5.8 GHz video transmitter (VTX), PAL or NTSC | TP-Link Archer T4U v3, T3U or T3U Plus (chip RTL8812BU), in a **blue USB 3** port |
| Note its channel in MHz (A1 = 5865) | Windows: once, [Zadig](https://zadig.akeo.ie) > Options > List All Devices > the card > **WinUSB** > Replace Driver. kp_live comes with uavmap |
| | Linux: once, `sh packaging/linux/2video_setup.sh` in the app folder (the installer offers it). `check` = what is missing, `undo` = a Wi-Fi card again |

1. **Telemetry > Video receiver…**: **Channel** = your VTX's MHz. NTSC: **Resolution** 720x484.
2. Press the camera button at the top of the panel. Press it again to stop.
3. The camera button with the arrow opens the video alone in its own window, as big as you make it. It stays on top of uavmap (Chrome or Edge; other browsers: an ordinary window). It has its own camera button. The square button under it = as big as the screen, in an ordinary window (not on top). While it is open, the flight panel shows no video. Press the button again (or close the window): the video is back in the panel.
4. The video window shows the signal as a bar: `[▬▬▬▬▬▬   ]`, green = good, yellow = weak, red and empty = no picture. It sits over the top of the picture.
5. No picture coming (no lock): static, as in goggles.

| Install as app (Chrome, Edge) | |
|---|---|
| The browser's menu > **Install uavmap** (or the install icon in the address bar) | Once. The uavmap icon then opens uavmap in its own window, and the browser's own uavmap icons start uavmap first |
| The video window | Still on top of everything (until you press its square button) |

**Video receiver… > Stats box**: FPS, LAT (delay in the receiver), CPU (how busy it is) and DROP (data thrown away, USB / decoder) at the top left of the video window. On or off at once, no restart.

| Video on | Video receiver… |
|---|---|
| <img src="img/video-panel.png" width="300" alt="Telemetry panel with the video"> | <img src="img/video-settings.png" width="330" alt="Video receiver settings"> |
| Speed, altitude and the climb bar stay on the picture | **Save and restart** uses the changes at once |

Slow computer: **Quality** 10 MS/s, **Colour** off, **Fast decoder** on, **Level fix** off, **Receiver FPS** 25, **Panel FPS limit** 12. MS/s = million samples a second: more is sharper and uses more CPU. Chrome or Chromium is lighter than Firefox.
Hover over a setting to see what it does. Receiver FPS = what kp_live sends to uavmap; Panel FPS limit = what the panel draws, at most.

## Replay a flight

Every flight is recorded by itself. To see one: **Telemetry > From > Replay a recording**.

No radio? Press **Load demo flight**, in the **Telemetry** section. Do not fly that mission: it is
in controlled airspace.

## Fly without internet

Before you go, with internet:

1. Open each mission you will fly. It is then in **Saved** (Mission section) and opens without internet.
   (Made it on the map? Save it first, then open the file.)
   **Clear all** removes everything in that list. Your mission files stay.
2. Outside the city building data: **Building data > This mission's area > Download**. New
   missions there then work without internet too.

Another computer for the field: [FIELD_INSTALL.txt](FIELD_INSTALL.txt).

## Copy downloaded areas to another computer

Linux and Windows, in any direction. The building outlines come along.

| | Linux (in the app folder) | Windows |
|---|---|---|
| **1. Here** | `python3 lib/share_areas.py export` | Start menu > *uavmap - Share areas*, then **E** |
| **2.** | Copy the file from Downloads to the other computer | The same |
| **3. There** | `python3 lib/share_areas.py import FILE` | Drop the file on the uavmap icon |

## Which home is used

The first one there is:

1. The one you set: right-click the map > **Home here**, or **Set home on map** (**Reset** removes it)
2. Where the drone armed
3. The one in the mission file
4. Waypoint 1

A saved mission opens with the home it was checked with.

## Settings

Most are in **All settings (config.ini)**, at the bottom of the left panel. Change the text, press **Save**.

| I want | Do this |
|---|---|
| A faster check, without radio | Untick **Line of sight** |
| Less waiting after I move a waypoint | **Re-check**: 0 |
| Streets on the map | Layers button, top right |
| A light screen | ☀ button, bottom right |
| No aircraft | ✈ button, bottom right |
| Aircraft at another airport | `[adsb]` `airport = SAEZ` |
| My battery | `[battery]` `cells_series`, `cells_parallel` |
| Save heights above home, not above the sea | `[waypoints]` `altitude_mode = relative` |
| No recordings | `[recording]` `record_flights = no` |

## If something is wrong

| You see | Do this |
|---|---|
| Not signed in to Earth Engine | Linux: `cd ~/uavmap && .venv/bin/earthengine authenticate`. Windows: Start menu > *uavmap - Earth Engine sign-in* |
| No telemetry | Close mwp. Check the USB or WiFi settings above |
| USB radio does not open (Linux) | After installing, log out and in once |
| No home altitude | Type it in **Home m ASL** |
| STALE | No new position for 10 seconds: do not trust the map |
| !ERR | INAV refuses to arm: look at the OSD |
| No camera button | kp_live not found: **Video receiver…** > **Kepyur folder** and **Program**. Linux: `sh packaging/linux/2video_setup.sh check` |
| Video: "permission denied" | Windows: give the card WinUSB with Zadig. Linux: `sh packaging/linux/2video_setup.sh`. Then unplug and plug it in |
| Video: no picture, or snow | Channel in MHz must match the VTX; card in a blue USB 3 port |
| Video black at 5 MS/s (Linux) | kp_live is from an older uavmap: `sh packaging/linux/2video_setup.sh` |
| Video breaks up | Settings for a slow computer, above. Close other programs |

Something else? Look in `logs/uavmap.log` (Windows: `%LOCALAPPDATA%\uavmap\logs`): written again at each start, it has everything the terminal shows and more (failed requests, page errors, what kp_live said). Video receiver errors show one short line in the terminal.

More: [EARTH_ENGINE.md](EARTH_ENGINE.md)

## What is not checked

- Wires, masts, antennas, cranes and trees. Buildings newer than 2021 in Buenos Aires.
- The flight from home to waypoint 1, from the last waypoint to home, and RTH.
- The radio link is an estimate.
- The drone's GPS height: it can be 15 m wrong. Keep the **Margin** big enough.
