# uavmap manual

For version 0.616. How to use uavmap, short and with pictures. Exactly how it works: [DETAILS.txt](DETAILS.txt).

> **Planning aid only, not collision avoidance.** Wires, masts, antennas, cranes, trees and new
> buildings can be missing. Always check the route yourself.

[The screen](#the-screen) · [Check a mission](#check-a-mission) · [Make a mission](#make-or-change-a-mission) ·
[Fly](#fly-with-live-telemetry) · [FPV video](#fpv-video) · [Replay](#replay-a-flight) ·
[No internet](#fly-without-internet) · [Building shapes](#sharp-building-shapes) · [Left panel](#the-left-panel) · [Standalone](#the-standalone-version) ·
[Settings](#settings) · [Problems](#if-something-is-wrong) · [Not checked](#what-is-not-checked)

## Start

| | In the browser | Standalone: its own window, lighter |
|---|---|---|
| Linux | **uavmap** icon | **uavmap standalone** icon |
| Windows | **uavmap** icon | **uavmap standalone** icon |
| Stop | Close the terminal window | Close the window |

Both do the same. This manual shows the browser version. What is different: [The standalone version](#the-standalone-version).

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
| **6** | Flight panel. Drag it by its top. Pull a side or the corner to resize it |
| **7** | Your radio |
| **8** | Save the mission |

## Check a mission

Press **Choose File** and pick your mission. It is checked by itself.

| Result | Meaning |
|---|---|
| **CLEAR** | At least 10 m above everything in the data, up to 20 m to each side |
| **CAUTION** | Less than 10 m above a building or the ground |
| **UNSAFE** | Lower than a building or the ground |
| **INCOMPLETE** | No data for part of the route: that part was not checked |

The 10 m is the **Margin** box. The drone's GPS height can be wrong (15 m in a real flight), and the margin
has to cover that too. Use more if you can.

**The route line**: the same signs on the map (3) and on the graph (4)

| You see | It is |
|---|---|
| Whole line | Full radio signal |
| Dashes | Weak signal: the wider the gaps, the weaker |
| Fine dots, close together | Signal lost |
| Orange | Too close to a building: less than the margin |
| Red | **Would hit** a building or the ground |

The kind of line is the radio, the colour is the buildings. Red dots = would hit, and no signal there.

**The rest of the graph (4)**

| You see | It is |
|---|---|
| Red bars | Buildings under the route |
| Orange lines | The tallest thing near the route plus the margin: stay above them |
| Dotted grey line | Fly below it and the signal is lost |
| Dashed grey line | Fly below it and the signal is weak, above it full |
| Purple triangle | A building that blocks the radio |

**Worst for radio**, top left of the map, lists the buildings that block the radio, the worst first. **×7** under a
triangle = 7 buildings in a row that block one stretch of the route together. Dashes and dots under it: where the signal is weak and lost. Click one
to see its shadow on the map, in purple.

## Make or change a mission

| Do this on the map | What happens |
|---|---|
| **Double-click** | Adds a waypoint. With nothing open, it starts a new mission, 100 m above the ground |
| **Drag** a waypoint | Moves it |
| **Click** a waypoint | Opens its box |
| **Right-click** | Opens a small menu |
| **Middle click** | Places a target, for example a drop zone. Right-click the target to remove it |

<img src="img/waypoint.png" width="305" alt="Waypoint box"> <img src="img/menu.png" width="245" alt="Right-click menu">

In the waypoint box:

- Top: its height, and how far that is above the buildings (**+50**). The **trashcan** deletes the waypoint.
- **▼** shows the rest: speed, type, **+** to add a waypoint before or after, and **‹ ›** to go to the next box.

A few seconds after your last change the mission is checked again.

Then press **Save mission**. uavmap never sends anything to the drone: load the saved file in INAV yourself.

## Fly with live telemetry

1. Choose your radio in **Telemetry > From**:
   - **USB:** on the radio, USB mode *Serial (VCP)*, and in EdgeTX *System > Hardware > USB-VCP =
     Telemetry Mirror*. On Windows, type its port, like `COM3`.
   - **WiFi:** ELRS backpack telemetry, port 14550. Close mwp first.
2. Open your mission.
3. Arm. Home moves to where the drone armed.

**The next waypoint card (5)**

| A is orange: automatic | A is grey: manual | Within 50 m |
|---|---|---|
| <img src="img/card-auto.png" width="266" alt="Card in automatic"> | <img src="img/card-manual.png" width="266" alt="Card in manual"> | <img src="img/card-near.png" width="266" alt="Zoomed view near the waypoint"> |
| Goes to the next waypoint by itself | Stays on the waypoint you chose with ◀ ▶ | Shows the drone over the waypoint, zoomed |

**Which home is used?** The first one there is:

1. The one you set: right-click the map > **Home here** (**Reset** removes it)
2. Where the drone armed
3. The one in the mission file
4. Waypoint 1

A saved mission opens with the home it was checked with.

## FPV video

The drone's analog video in the flight panel, under the speed and altitude. A USB Wi-Fi card is the 5.8 GHz
receiver. Nothing is sent to the drone.

**You need**

| | |
|---|---|
| On the drone | Any analog 5.8 GHz video transmitter (VTX), PAL or NTSC. Note its channel in MHz (A1 = 5865) |
| Card | TP-Link Archer T4U v3, T3U or T3U Plus (chip RTL8812BU), in a **blue USB 3** port |

**Set up the card, once.** It then no longer works for Wi-Fi.

| | |
|---|---|
| Linux | `sh packaging/linux/2video_setup.sh` in the app folder (the installer offers it). To get Wi-Fi back: the same with `undo` |
| Windows | [Zadig](https://zadig.akeo.ie) > Options > List All Devices > the card > **WinUSB** > Replace Driver |

**Use it**

| Video on | Video receiver… |
|---|---|
| <img src="img/video-panel.png" width="300" alt="Flight panel with the video"> | <img src="img/video-settings.png" width="330" alt="Video receiver settings"> |

1. **Telemetry > Video receiver…**: **Channel** = your VTX's MHz. NTSC: **Resolution** 720x484. Press **Save**.
2. The camera button in the flight panel starts the video. Orange = on. Press it again to stop.
3. The button beside it (camera and arrow) moves the video to its own window. Press it again to bring it back.

**The video window**

- It stays on top of uavmap (Chrome, Edge and the standalone version). Other browsers: an ordinary window.
- The bar over the picture is the signal: green = good, yellow = weak, red and empty = no picture.
- As big as the screen: the square button in the browser (that window does not stay on top), a double-click or **F11** in the standalone version.
- **Video receiver… > Stats box** shows pictures a second, delay, processor use and lost data.
- How late is the video? Point the drone's camera at the video window. Standalone version: press **D** in that window. Browser: open http://127.0.0.1:8766/delay and press **Start**. It flashes slowly.

**Sound** (off until you tick it, for a VTX with a microphone)

1. **Video receiver…**: **Quality** 20 or 40 MS/s, tick **Sound**, press **Save**.
2. Start the video. The sound comes out of the computer's speakers.

**Only the sound, no picture** (a slow computer): **Quality** = Sound only, **Save**, and the camera button. The sound also comes sooner than with the picture.

**Video receiver…** says at the top what it hears and how late it is, beside the FPS: "Sound: 6.5 MHz, 16 ms late", or that the VTX sends none. The terminal says it too.

No signal looks like static, as in goggles.

**Slow computer?** Quality 10 MS/s, Colour off, Fast decoder on, Level fix off, Panel FPS limit 12. Hover over
a setting to see what it does.

## Replay a flight

Every flight is recorded by itself. To see one: **Telemetry > From > Replay a recording**.

No radio? Press **Load demo flight**. Do not fly that mission: it is in controlled airspace.

## Fly without internet

Before you go, with internet:

1. Open each mission you will fly. It is then in **Saved** and opens without internet.
   Made it on the map? Save it first, then open the file.
2. Outside the city building data: **Building data > This mission's area > Download**. New missions
   there then work without internet too.

The street map needs internet. The black background and the buildings do not.

**Another computer for the field:** [FIELD_INSTALL.txt](FIELD_INSTALL.txt).

**Copy only the downloaded areas** to another computer, Linux or Windows:

| | Linux (in the app folder) | Windows |
|---|---|---|
| **1. Here** | `python3 lib/share_areas.py export` | Start menu > *uavmap - Share areas*, then **E** |
| **2.** | Copy the file from Downloads to the other computer | The same |
| **3. There** | `python3 lib/share_areas.py import FILE` | Drop the file on the uavmap icon |

## Sharp building shapes

Outside the city data, buildings are blurred 4 m squares (Google Open Buildings 2.5D). To see their real outlines:

1. **Building data > This mission's area** (or **Draw a box**) > **Download**. The outlines come after the heights.
2. An area you already have: press **+ outlines** in its row.
3. On or off: layers button, top right > **Building outlines**.

They are for the map and the height at the mouse. The checks do not use them.
More: [BUILDING_DATA.md](BUILDING_DATA.md#building-outlines).

## The left panel

| | |
|---|---|
| <img src="img/panel-1.png" width="320" alt="Left panel, top half, numbered"> | <img src="img/panel-2.png" width="320" alt="Left panel, bottom half, numbered"> |

Click a title to fold or open a section. Hover over a setting to see what it does.

| Number | What it is |
|---|---|
| **1** | Open a `.mission` file. **Saved**: missions checked before. **Clear all** removes them; your mission files stay |
| **2** | The result. **Details of the check**: the worst point of each leg |
| **3** | Home: set it on the map, go back to the file's (**Reset**), or use where the drone armed (**Follow UAV home**) |
| **4** | Height of home above the sea. Empty = the ground there |
| **5** | How the heights in the file are read: as the file says, above home, or above the sea |
| **6** | **Margin**: how far above everything counts as clear |
| **7** | Which building data the check uses |
| **8** | Your radio |
| **9** | **Precision**: Automatic, or your own numbers. **Re-check**: the wait after a change. **Line of sight**: the radio check |
| **10** | Telemetry from USB, WiFi or a recording |
| **11** | Which arming sets home. Below it: send the telemetry on to mwp |
| **12** | The flight panel in its own window, the video settings, the demo flight |
| **13** | What the map and the graph show |
| **14** | Building data of your city: import or remove it |
| **15** | Downloaded areas, for flying without internet |
| **16** | All settings: change the text, **Save**. **Reload** shows the file as it is |
| **17** | Save the mission |
| **18** | Hide the panel |

## The standalone version

Everything the browser version does, in its own window. In flight it needs about a quarter of the work.

![The standalone window with a drone in flight](img/window.png)

| Number | What it is |
|---|---|
| **1** | Left panel, the same as in the browser |
| **2** | The result of the check, and the clearance now |
| **3** | Save the mission |
| **4** | Next waypoint |
| **5** | Flight panel. **↗** opens it in its own window, for a second screen |
| **6** | Your route from the side |
| **7** | What the map shows |
| **8** | Aircraft on or off, light or dark |

Only here, in **Map and graph**: height graph on or off, full screen, and the size of everything.

| Key | |
|---|---|
| **Ctrl S** | Save mission |
| **F** / **C** | Show the whole mission / go to the drone |
| **+ -** and arrows | Zoom, and move the map |
| **Space** | Play or pause a recording |
| **F11** | Full screen |

## Settings

| I want | Do this |
|---|---|
| A faster check, without radio | **Route check**: untick **Line of sight** |
| No wait after I move a waypoint | **Route check > Re-check**: 0 |
| Streets on the map | Layers button, top right |
| A light screen | ☀ button, bottom right |
| No aircraft | ✈ button, bottom right |
| uavmap as an app, without browser bars | Chrome or Edge: browser menu > **Install uavmap** |

These are in **All settings (config.ini)**, at the bottom of the left panel:

| I want | Change |
|---|---|
| Aircraft at another airport | `[adsb]` `airport = SAEZ` |
| My battery | `[battery]` `cells_series`, `cells_parallel` |
| Heights above home in saved files, not above the sea | `[waypoints]` `altitude_mode = relative` |
| No recordings | `[recording]` `record_flights = no` |

## If something is wrong

| You see | Do this |
|---|---|
| Not signed in to Earth Engine | Linux: `cd ~/uavmap && .venv/bin/earthengine authenticate`. Windows: Start menu > *uavmap - Earth Engine sign-in*. More: [EARTH_ENGINE.md](EARTH_ENGINE.md) |
| No telemetry | Close mwp. Check the USB or WiFi steps above |
| USB radio does not open (Linux) | After installing, log out and in once |
| No home altitude | Type it in **Home m ASL** |
| STALE | No new position for 10 seconds: do not trust the map |
| !ERR | INAV refuses to arm: look at the OSD |
| No camera button | Linux: `sh packaging/linux/2video_setup.sh check` says what is missing. Windows: **Video receiver… > Camera button** = when kp_live is found |
| Video: "permission denied" | Set up the card (see FPV video), then unplug it and plug it in |
| Video: no picture, or snow | The channel must match the VTX. Card in a blue USB 3 port |
| Video: no sound | **Video receiver…** says why, at the top. It needs Quality 20 or 40 MS/s or Sound only, and a VTX with a microphone |
| Video: "Sound breaks off" | The computer is too busy or too warm. Close other programs, plug in the charger, keep it cool. The sound comes back by itself |
| Video: "Sound: 6.5 MHz", but silent | Check the microphone's wires at the VTX: 5 V, ground, audio |
| Video breaks up | Settings for a slow computer, above. Close other programs |

Something else? `logs/uavmap.log` in the app folder (Windows: Start menu > *uavmap data folder*) has everything
that happened since the last start. Send it with a bug report.

## What is not checked

- Wires, masts, antennas, cranes and trees. In Buenos Aires, buildings newer than 2021.
- The flight from home to waypoint 1, from the last waypoint to home, and RTH.
- The radio link is an estimate, not a promise.
