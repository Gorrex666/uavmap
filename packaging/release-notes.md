# UAVMap VERSION

**One download for your computer. It has both versions of uavmap, with an icon for each:**

- **uavmap**: plan, check and fly in the browser, as before.
- **uavmap standalone**: the same in its own window, without a browser. About a quarter of the work in flight: for an old notebook.

| Your computer | Download |
|---|---|
| **Windows 10 or 11, 64-bit** (most computers) | `uavmap-VERSION-windows-64bit-setup.exe` |
| **Windows 10 or 11, 32-bit** | `uavmap-VERSION-windows-32bit-setup.exe` |
| **Linux Mint or Ubuntu** | `uavmap-VERSION-linux.tar.gz` |

Linux: extract it, enter the `uavmap` folder and run `sh packaging/linux/1install.sh`. Windows: 32 or 64-bit? Settings > System > About > System type.

Installing over an existing copy keeps your missions and settings, and the 32-bit one can replace the 64-bit one (or the other way round).

The 32-bit version can use at most 2 GB of memory on 32-bit Windows (4 GB on 64-bit Windows). Use the 64-bit version when the computer can run it.

### New in VERSION

- **The video no longer gets late on a computer that is too slow or too hot.** It could be up to half a second late, for as long as the computer could not keep up. Now a few pictures are skipped instead, and the video stays on time.
- **Standalone version: the video window takes a third of the processor work it took**, a quarter in colour.
- **Colour no longer goes away** after video data was lost for a moment.
- **Sound only:** after the computer was busy, the delay comes back down by itself.
- **Less delay with a good computer too:** with the normal settings every picture waited 20 ms on average (up to 40) in uavmap before it went on. Now it goes at once, at any "Panel FPS limit".
- **On a slow computer old pictures no longer pile up in the browser:** in colour at full size that could be 0.2 to 0.6 seconds of delay (tried with a page slowed down 20 times and made-up pictures: 335 ms before, 19 ms now).
- **uavmap measures the whole delay**, from the camera to the screen: point the drone's camera at the video window. Standalone version: press D in it. Browser: open `http://127.0.0.1:8766/delay` and press Start.
- **Linux: the video receiver must be built again once** (about 20 minutes on a slow computer): `sh packaging/linux/1install.sh` does it, or `sh packaging/linux/2video_setup.sh update`. On Windows it comes with the installer.

### New in 0.615

- **FPV video in colour is much lighter:** 40 % less of the processor at 10 MS/s, 31 % less at 20 MS/s with sound (measured on a slow computer with a real transmitter). Black and white is still the lightest, by a little.
- **Colour at 10 MS/s no longer has orange and green stripes** over the whole picture. Leave "Colour stripe filter" off: it takes a lot of work in colour and is only for false colours on small text.
- **Linux: the video receiver must be built again once** (about 20 minutes on a slow computer): `sh packaging/linux/1install.sh` does it, or `sh packaging/linux/2video_setup.sh update`. On Windows it comes with the installer.

| Video receiver, MHz of processor | 0.613 | 0.614 | 0.615 |
|---|---|---|---|
| Black and white, 5 MS/s | 930 | 680 | as 0.614 |
| Black and white, 10 MS/s | 1140 | 770 | 800 (the same, measured again) |
| Black and white, 20 MS/s with sound | 2140 | 1590 | as 0.614 |
| Colour, 10 MS/s | not measured | 1510 | **910** |
| Colour, 20 MS/s with sound | not measured | 2570 | **1780** |

Celeron N3450, Linux, real transmitter, runs of 30 s, Fast decoder on, Level fix off, half size, every 2nd picture. Two runs of the same thing differ by up to 14 %. 0.613 was measured with 0.614's lighter way of reading the card, so as it was published it took more than this.

### New in 0.614

- **FPV video in black and white takes about a third less of the processor** (with Level fix off; a sixth less with it on), with the same lock, delay and range. A slow computer that gets hot keeps the picture longer. The least work: Video receiver… > Quality "Low", Colour off, Level fix off.
- **Linux: the video receiver must be built again once** (about 20 minutes on a slow computer): `sh packaging/linux/1install.sh` does it, or `sh packaging/linux/2video_setup.sh update`. On Windows it comes with the installer.

### New in 0.613

- **The transmitter's sound no longer goes silent for good.** When the video card's data broke off for a moment, the sound stayed away until you started the receiver again. Now it comes back by itself, as loud as before.
- **Sound only is lighter for the processor**, and on Linux the video receiver goes before other programs, so a busy computer breaks it off less. Nothing to set.
- **If the video receiver ends in flight, uavmap starts it again by itself.** With a picture too.
- **Video receiver… says when the computer is too busy** for the card's data: "Sound breaks off: data from the card gets lost".
  - Linux: `sh packaging/linux/1install.sh` builds the video receiver again by itself.

### New in 0.612

- **Video receiver, Sound only: the shortest delay your computer can do.** About 16 ms in uavmap on Linux, before 80 to 250 ms. If the computer can't keep up, uavmap makes the delay a few ms longer by itself. Nothing to set.
  - Bluetooth speakers add 0.1 to 0.3 s of their own: use a cable.
  - Linux: `sh packaging/linux/1install.sh` builds the video receiver again by itself.
- **Video receiver… shows what it hears of the sound and how late it is**, at the top beside "Running: 25 FPS": "Sound: 6.5 MHz, 16 ms late", or why there is no sound. With a picture too.
- Sound with a picture sounds as it did.

### New in 0.611

- **Aircraft on the map glide smoothly again.** Since 0.606 they could jump at every update when the computer's clock was a second or two behind. Now uavmap works out how old each position really is, whatever the clock says and however often it asks. Nothing to set.
- **Video receiver: only the sound, no picture**, for a slow computer in the field. **Telemetry > Video receiver…**: **Quality** = **Sound only (no picture)**, **Save**, then the camera button.
  - No picture is worked out: about a third of the processor work of picture and sound at 20 MS/s.
  - Linux: `sh packaging/linux/1install.sh` builds the video receiver again by itself.

### New in 0.610

- **The grey lines of the graph agree with the route.** "Lost below" and "weak below" cross your flight line exactly where it changes to dots or dashes. Before, they crossed it a little too early or too late.
- They have the same dots and dashes as the route, also in the graph's legend.

### New in 0.609

- **Signal lost is now a row of very fine dots, close together**, and weak signal has longer dashes. Before, they looked much the same. On the map, on the graph and in "Worst for radio".
- Orange or red dots are thicker: no signal there, and too close to a building or would hit one.

### New in 0.608

- **The same signs everywhere.** The route looks the same on the map, on the graph and in "Worst for radio":
  - **The line is the radio:** whole = full signal, dashes = weak, dots = lost.
  - **The colour is the buildings:** orange = too close, red = would hit.
  - Purple = a building that blocks the radio, and its shadow.
  - Before, orange and red were buildings on the map, but radio signal on the graph and in the list.
- **The graph now shows where the route would hit a building**: red on the flight line. The flight line is white (black in the light theme), no longer green.
- The purple numbers no longer cover an orange or red part of the route.

### New in 0.607

- **FPV video with sound**, if your video transmitter has a microphone. **Telemetry > Video receiver…**: tick **Sound**, set **Quality** to 20 or 40 MS/s, **Save and restart**. It comes out of the computer's speakers, in both versions. It is off until you tick it.
  - 10 and 5 MS/s cannot have sound: the transmitter sends it too far beside the picture.
  - The terminal says "Sound: 6.5 MHz" when it hears the transmitter, or why there is no sound.
  - "Sound: 6.5 MHz" and still silent? Check the microphone's wires at the transmitter.
  - Tried with a real transmitter with its own microphone, at 40 MS/s.
- Linux: run `sh packaging/linux/1install.sh` (or `sh packaging/linux/2video_setup.sh update`) to build the video receiver again. It now also builds on Mint 21 and Ubuntu 22.04.
- **Manual:** how to get sharp building outlines where there is no city data, step by step.

### New in 0.606

- **Aircraft from adsb.fi come steadily again.** adsb.fi allows one request a second, and uavmap asked exactly that often: some arrived a little too close together, were refused, and uavmap then waited 30 seconds. Now it asks every 1.3 s, waits only a few seconds after a refusal, and then asks a little less often for a while. That also helps with two computers on the same internet connection. Your config.ini gets the new value by itself (`[adsb] live_refresh_ms`, if it was still 1000).

### New in 0.605

- **"Worst for radio": buildings one after the other are one entry.** Before, seven towers in a row were seven lines. Now one line gives the worst loss, the whole length and the height with full signal behind all of them. "×7" under the triangle = 7 buildings. A click shows their shadow as one shape. The check results are the same.
- **Standalone version:** after closing the video window, the flight panel showed no video, also not after pressing the camera button. Fixed.

**Published again on 25 Dec, with:**

- **A trashcan deletes a waypoint** in the waypoint box. It was an X, which looked like "close". Both versions.

### New in 0.604

- **FPV video lighter:** 5 MS/s (quality lowest) takes about half the processor work it did, and is the lightest quality again. 10 and 20 MS/s with the light decoder, and 40 MS/s: about 5 % less. The same lock.
- 5 MS/s: the picture no longer breaks up for a moment when the receiver changes its gain, and the signal bar shows the real signal.
- Windows, an older processor without AVX2: the fast video receiver crashed. It now steps aside for the plain one at once.
- **24 bugs fixed** after a review of the whole program. Among them: going back to a replay opened its mission again over your changes; a waypoint held still while dragging was dropped; the standalone map asked for each square two or three times on a slow connection; a file dropped on the standalone icon stopped it from starting. All of them: CHANGELOG.md.
- Linux: run `sh packaging/linux/1install.sh` (or `sh packaging/linux/2video_setup.sh update`) to build the video receiver again.

### New in 0.603

- **One installer for both versions**, with two icons. It takes the place of the two installers of 0.602: a standalone version of that one is replaced. If you pinned it to the taskbar, pin it again.
- **Standalone version: "Line of sight failed: the line of sight file is damaged"** after a waypoint was moved or added. Fixed: the line of sight comes after every edit.
- **Standalone window, on a slow computer:** the mission from before your last change could come back when an answer came late. Fixed.
- **Zooming in, the buildings are sharp about three times sooner** (both versions). A slow notebook, a large downloaded area: about 1 s instead of 3 s. The middle comes first, and dragging the map shows less black: a strip around it is drawn ahead.

### New in 0.602

- **The standalone version now does everything the browser version does.** Make and change missions in it: double click to add a waypoint, drag to move it, click it for its height, speed and type, then Save mission. The browser is not needed any more.
- **The flight panel in its own window** (standalone), for a second screen: the arrow ↗ in its top bar.
- **The standalone version now has the same left panel as the browser version:** same sections, same names, same order, same fields. The bar at the top with its own menus is gone.
- **More of uavmap in the standalone window:** building data, downloaded areas, All settings (config.ini), the video receiver settings, USB device and UDP port.
- **Both versions:** the config.ini editor shows the file as it is now when you open it. Before, Save was refused after another setting had been changed.
- **uavmap ends when you close it.** Helper processes that draw the building map stayed in the background, unseen, after every run (both versions, Windows and Linux). They end now, also after a crash. The Windows installer stops the ones an older version left.
- **Closing the standalone window ends uavmap**, also when its page is still open in a browser.

- **Two versions:** the standalone one has a small window of its own, without a browser. Same checks, same numbers.

| Processor work, ms a second (computer without a graphics card) | Browser (Chrome) | Standalone |
|---|---|---|
| Map and flight panel in flight | 218 | 52 |
| Dragging the map | 827 | 130 |

- **The browser version is lighter too:** in flight 288 -> 218, FPV video receiver 340 -> 210. Linux: run `sh packaging/linux/1install.sh` to build the video receiver again.
- **Street map without internet** (standalone): places it has shown before are kept.

### New in 0.601

The same results as 0.600, faster. Measured on one computer, with a made-up city of 806,000 buildings:

| | 0.600 | 0.601 |
|---|---|---|
| A map square of the city, far away / near | 79 / 4.4 ms | 25 / 1.9 ms |
| Import 806,000 buildings (GeoJSON) | 19.7 s | 3.1 s |
| Import 103,000 buildings (shapefile) | 4.2 s | 0.5 s |
| Join two datasets | 14 s | 5 s |
| Move a waypoint, 155 km route (Re-check wait 0) | 1.4 s | 1.1 s |

**Since 23 Dec:**

- **Maximize button in the video window:** the square under its camera button. The video goes on in an ordinary window as big as the screen; that one does not stay on top.
- **Linux download:** `2video_setup.sh` could not build the video receiver, a file was missing.

**Fixed:**

- **Shapefiles with deleted rows:** every building after a deleted row got the height of the next one. If you deleted buildings from a shapefile yourself before importing it, import it again.
- Building files with accents in another encoding, or with a mark in front, were refused.
- A full disk no longer stops the telemetry when the UAV arms: only the recording stops, and it is tried again.
- Building outlines were missing where three downloaded areas overlap.
- config.ini is read however your editor saves it (`name: value`, Notepad's mark, accents).

### New in 0.600

- **Clearer left panel:** seven sections that fold (Mission, Home and heights, Route check, Telemetry, Map and graph, Building data, All settings). It remembers which are open; a folded one shows its main value.
- **Flight panel resizes either way:** pull its right edge, its bottom or the corner. It keeps its shape. Same in its own window. Its top bar (flight mode, camera, arrow, minus) keeps its normal size.
- **FPV video in its own window:** the camera button with the arrow, beside the flight panel's camera button. The picture as big as the window, with its own camera button. In Chrome and Edge it stays on top of uavmap, also when you click the map. While it is open the flight panel shows no video; press the button again to close it.
- **Signal bar in the video window:** `[▬▬▬   ]`, green, yellow when weak, red and empty when lost. Static when no picture comes (no lock). Optional stats box (FPS, LAT, CPU, DROP): Video receiver… > Stats box, on or off at once.
- **Install as app (Chrome, Edge):** the browser's menu > Install uavmap. The uavmap icon opens uavmap in its own window.
- **"UAV GPS altitude error" removed:** the margin covers it. It is 10 m by default; the GPS was 15 m wrong in a real flight, so use more if you can.
- **Video receiver errors:** one short line in the terminal, not repeated for 5 minutes. Nothing in the flight panel.
- **Session log:** `logs/uavmap.log`, new at each start. Send it with a bug report.
- **Linux with a TP-Link Archer T4U v3, T3U or T3U Plus card:** run `sh packaging/linux/2video_setup.sh` once in the uavmap folder for the FPV video (`check` to see what is missing, `undo` to get Wi-Fi back). The installer offers it too.
- **Linux: updating builds kp_live again**, so the video gets the latest fixes (5 MS/s).
- **Faster:** the flight panel and the graph draw only what changed. A waypoint edit on a 57 km route: 490 -> 215 ms, same results. After an edit the radio numbers of the rays that did not change are reused: about 30% less again on a long route.
- **Starts without Earth Engine:** if Earth Engine does not answer (no internet, a network problem), uavmap starts after 20 s and says so in the terminal, instead of hanging. Saved missions and downloaded areas work; the next new check tries again. It also uses IPv4 first, so a broken IPv6 connection no longer stops it.
- **Fixes:** page 1 px too high, replay bar over the flight panel, "Target 10.81 km" on two lines, all three TP-Link cards switched to USB 3, a second uavmap at once is refused, aircraft asked less often while off, the Video receiver window off screen in a narrow window, the flight panel outside the map after showing the left panel again, building outlines drawn over the city data at its edge.

### New in 0.599

- **Tidier program folder:** Python files in `lib/`, manuals in `manuals/`, Linux scripts in `packaging/linux/`. Unused files deleted.
- **One launcher:** `run.sh` starts in Auto; pick Custom in the page and it is remembered.
- **Graphics card option removed** (it was not faster).
- **Manuals rewritten** for this version, with the left panel explained.
- **Linux update:** the install address is now `.../main/packaging/linux/1install.sh`. After `git pull`, run `sh packaging/linux/install_launcher.sh` once.

### New in 0.598

- **Clearer video settings:** Resolution, Receiver FPS, Panel FPS limit, Size, Fast decoder, Level fix... Hover over a setting: an explainer opens beside the window (for the two FPS settings it shows camera → kp_live → panel rates).
- **Quality in MS/s** (million samples a second): 40 (new, the sharpest, USB 3 only), 20, 10 (half the CPU), 5 (may not lock).

### New in 0.597

- **kp_live always stops** when you turn the camera off or close the app. A copy left running from before is closed on Linux too.
- The manual has an FPV video part: the drone's video transmitter, the Wi-Fi card, Zadig on Windows, the Video receiver window, and settings for a slow computer.

### New in 0.596

- **The flight panel can go over the graph:** make it bigger or move it down, to the bottom of the window.
- Windows video: a kp_live left running is closed first, and "permission denied" now says what to do (another program has the card, or give it the WinUSB driver with Zadig).
- Windows uses the kp_live that comes with uavmap, or the one in your settings (no more Downloads\kepyur).

### New in 0.595

- **The Windows installer brings kp_live** for the FPV video: no video settings needed. Once, install the card's WinUSB driver with Zadig (see kepyur\README.txt in the program folder).
- The flight panel keeps its size when the video starts.
- Cleaner video: speed and altitude are white numbers with a thin black outline, and the vertical speed bar keeps only its middle line.

### New in 0.594

- **FPV video on Windows too.** Put kp_live-avx2.exe and kp_live.exe in one folder; the app uses kp_live-avx2.exe, or kp_live.exe on processors without AVX2. kp_live.exe switches the card to USB 3 itself.
- **Video settings window:** Telemetry box > "Video receiver…", beside the left panel. Folder, program, channel, quality, colour and the rest; Save, Save and restart, Start/Stop. It refuses wrong values and says why.
- New `raw_io` setting (Windows only, off): faster USB reading in kp_live, still being tried.

### New in 0.593

- **FPV video in the flight panel** (Linux, with Kepyur's kp_live and its Wi-Fi card as the receiver). The camera button next to ↗ at the top of the panel starts the receiver; press it again to stop. Closing the app stops it too.
- While it runs, the picture fills the flight display, in the map's panel and in the pop-out window. Over it: only the speed and altitude boxes and the vertical speed.
- The button shows when kp_live is found in ~/kepyur. The app switches the card to USB 3 first if needed.
- New `[video]` section in config.ini: channel, quality (full, low, lowest), colour or black and white, comb filter, light decoder, every Nth picture, most pictures a second, picture size sent to the page. Used at the next start.
- Light on the processor: the page gets a quarter-size picture (enough for the panel; `page_size = full` for a sharper one), one byte a pixel in black and white, nothing while the page is hidden or the panel folded.

### New in 0.592

- **Downloaded areas can have up to 5,000 km²** (70 x 70 km). It was 1,000 km². That is what 32-bit Windows can open; the limit is the same for every version. A large area takes time: about 65 Earth Engine requests per 1,000 km².
- **A stopped download goes on.** Stop, an error or closing the app keeps the heights that came. The area is in the list with its percentage: press ▶.
- **Less memory:** the app no longer loads an area, it reads only the places it needs from the disk. The results are the same. New areas take about 130 MB of disk per 1,000 km² (they are not packed any more); exported files are packed.
- A damaged area file gives a message, never wrong heights.
- Areas you already have work as before. Areas can be exchanged with 0.591 (`share_areas.py`); only a large one in mountains over 3,276 m needs 0.592 on both computers.

### New in 0.591

- **Building outlines come many times faster.** For large areas they now come from Google's own files, not from hundreds of Earth Engine requests. 957 km² with 1.4 million outlines, measured with a made-up file of that size: 12 s of work for the computer, 53 s in all at 100 Mbit/s. Small areas still come from Earth Engine, with 16 requests at a time (it was 4). The app takes the way that will be done first.
- A new area gets Google's file while its heights are still coming in. For greater Buenos Aires that file is 650 MB. It is kept 7 days, so that the next area nearby needs no download, and then removed.
- The page shows how many MB are done and how long it still takes.
- **Copy downloaded areas to another computer**, with their outlines, Linux and Windows in any direction:
  - Linux: `python3 share_areas.py export` makes one file in Downloads. On the other computer: `python3 share_areas.py import FILE`.
  - Windows: Start menu > **uavmap - Share areas**, or drop the file on the uavmap icon.
- The roof heights of the outlines can differ a little from 0.590 (86 % by less than 0.5 m, 1 in 100 by more than 4 m). Route check and line of sight do not use them: they are the same.

### New in 0.590

- **Right click on the map opens the small menu** (add waypoint, home, target, new mission). **Middle click places the target.** Until 0.588 these two were the other way round.
- The left button is as it was: drag the map, click for the roof height, double-click to add a waypoint. In 0.589 a left click opened the menu: that was a mistake.
- **The shadow** from a building to the part of the route it blocks is lighter than in 0.588: 65 % see-through.

### New in 0.588

- **Radio signal on the map:** the route line shows it now, always. Whole line = full signal. Dashes = weak, and the gaps grow as the signal gets weaker. Dots = lost. The colours still mean buildings: white OK, orange caution, red unsafe.
- **Radio obstacle list:** only buildings that block more than 5 m of the route.
- **The shadow** from a building to the part of the route it blocks is easier to see.
- A route that is not checked yet is a thin white line (it was dashed).

### New in 0.587

- **Much faster, with the same results.** Measured on one computer, from opening the mission file to the complete result on the map, routes inside the city data:

| Route | 0.586 | 0.587 |
|---|---|---|
| 5 km | 1.0 s | 0.4 s |
| 21 km | 1.6 s | 0.6 s |
| 48 km | 3.1 s | 1.2 s |
| 96 km | 6.9 s | 3.0 s |

- **Moving a waypoint** shows the new radio result about twice as fast.
- **City buildings on the map** are drawn 2 to 5 times faster the first time you see a place (after that they are kept, as before).
- **Less memory:** the app takes about 110 MB after the start (it was 630 MB), and 230 MB after a 48 km check (it was 780 MB).
- Saved missions take a quarter of the space for the route check. The ones you have still open.
- **Clear all**, next to Saved missions in the left panel: removes every saved mission and its line of sight from this computer. It asks first. Your mission files, recordings, city data and downloaded areas stay.

The first start after the update prepares the city data once (about 10 seconds, in the background).

### New in 0.586

- **Radio obstacles, one mark per building:** a tower could get two triangles, because the city data holds it in many parts. Now its parts are one building: one outline and one triangle on the map.
- **The list is as long as needed:** it was always the worst 3. Now every building that blocks a part of the route is in it, the worst first. Each part of the route belongs to one building: one that only blocks what another one already blocks is left out.
- **Weak and lost radio link on the graph:** orange and red on the green flight line.
- **City buildings and outlines at every zoom:** zoomed out they went black (outlines below 14.5, city below 12.5). Open Buildings outlines of a downloaded area are there at every zoom too.

### Fixed in 0.586

- **Telemetry froze when the computer's clock was set back** during a flight (time sync), and an old position did not show as old. Also: no aircraft on the map when the clock was 15 s or more ahead.
- At half zoom steps (14.5, 15.5...) the buildings went black after changing "Map shows".
- The Open Buildings picture stopped after some hours with the page open.
- Stop, an error or closing the app during an outlines download lost all of it. Now **+ outlines** goes on from there.
- Opening the same mission file again after changing it elsewhere did nothing.
- The app could close by itself when building data was replaced, or an area removed, while the map was drawing.
- Odd characters in config.ini were damaged by the switches of the page.
- A check needs up to 270 MB less memory, and short routes are done about 3 times faster. The results are the same.

### New in 0.585

- **Building outlines for Open Buildings:** in a downloaded area the map now shows the real shape of each building, on top of the 4 m squares. The shapes are Google's (Open Buildings v3, from 50 cm pictures; Latin America, Africa, South and Southeast Asia). Each one gets a roof height from the squares inside it, and the height at the mouse is the roof of the shape under it. New areas bring them along; for an area you already have, press **+ outlines** in its row (Building data box). From zoom 15, also without internet. The layers button switches them off.
- **The checks did not change:** route check and line of sight read the squares, as before. Open Buildings is still an estimate: against the Buenos Aires city data most roofs are too high, and some tall ones too low. Use city data where you can.

### Fix in 0.584

- **Roof height at the mouse:** it is now the height of the roof under the mouse, the one whose colour you see. Before, it was the highest roof within 3 m, so the edge of a building could show the height of a higher part next to it. The label also follows the mouse while it moves, and no longer carries an old height along. The same for a click on a building and for Set home on a roof. The route check was not affected.

### New in 0.583

- **Make a mission on the map:** with nothing open, double-click the map. Waypoint 1 goes there, 100 m above the ground, and each double click adds the next one. The route is checked from two waypoints on. Save mission writes the file.
- **Middle mouse button on the map:** a small menu at that point: add a waypoint, home here, target here, new mission here. Right-click still places the target, as before.
- **Next waypoint card:** the A button is always there. Orange = automatic: the card and the zoomed view go to the next waypoint once the one shown is reached. Normal colour = manual: they stay on the waypoint you chose until you press A. ◀ and ▶ choose one and switch to manual.
- **Waypoint popup:** ‹ and › next to the add buttons open the waypoint before or after. The popup stays where it is and the map slides, so you can press › again and again. What you typed is kept.

### Fix in 0.581

- **Map at zoom 12.5:** the area of the city data was black. It shows the city buildings again.

### Much faster since 0.580

The same results as 0.579, number by number, in a fraction of the time. Measured on one computer, from opening the mission file to the radio result on the map, route inside the city data:

| Route | 0.579 | 0.580 and later |
|---|---|---|
| 7 km | 3.5 s | 0.5 s |
| 16 km | 11.7 s | 1.2 s |
| 36 km | 39 s | 2.8 s |

- **Moving a waypoint** shows the new result 6 to 16 times sooner, after the Re-check wait (3 s; you can set it to 0 or 1 now, next to Calculation precision). **Changing the home height or the radio** redraws 6 to 19 times faster: the page no longer stops for seconds on long routes.
- Rays in a downloaded area are worked out about 10 times faster too.
- A long check needs far less memory (the 36 km one: 265 MB instead of 1,450 MB). Saved lines of sight are new, smaller files; the ones you have still open.
- How: the heavy work is now done by a small library of the app itself, on the processor. It is in the Linux download and in both Windows installers; there is nothing to install. A graphics card is no longer needed for speed (`ray_device = gpu` still uses it).

Not faster: the parts that Earth Engine works out (outside the city data). Download the area once (Building data > Downloaded areas) and they are.

**If you have 0.578, please update: its radio result can be too good.** It could use a waypoint's altitude as the height of the ground station. Fixed in 0.579; checks saved that way are recognised when you open them.

UAVMap is a planning aid. Building and terrain datasets can omit obstacles.
