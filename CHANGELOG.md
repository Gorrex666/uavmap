# uavmap version history

Every version, newest first, and what it changed. Current version: **0.616** (1 Jan 2027).

Made on 16 Dec 2026 from the git tags, commits and release notes of this repository, and the author's development notes. Dates are Buenos Aires time. "PR" is the pull request on GitHub. For a new version: add a line to the table and a section above the last one.

## At a glance

| Version | Date | Main change |
|---|---|---|
| **0.616** | 1 Jan | **FPV video with less delay**: on a computer that is too slow or hot it no longer gets up to half a second late. uavmap measures the whole delay with the drone's camera |
| 0.615 | 31 Dec | **FPV video in colour much lighter**, and without the stripes it had at 10 MS/s |
| 0.614 | 31 Dec | **FPV video in black and white with a third less work**, on a slow computer the picture holds better |
| 0.613 | 30 Dec | **The transmitter's sound comes back by itself** after the video card's data broke off for a moment. Sound only is lighter |
| 0.612 | 30 Dec | **Video receiver, sound only: the shortest delay** |
| 0.611 | 29 Dec | **Aircraft glide smoothly again**. **Video receiver: sound only**, without the picture (Quality) |
| 0.610 | 27 Dec | **The grey lines of the graph agree with the route**: same dots and dashes, and they cross it where its signal changes |
| 0.609 | 27 Dec | **Signal lost is a row of very fine dots**: nothing like the dashes of a weak signal |
| 0.608 | 27 Dec | **The same signs on the map, the graph and "Worst for radio"**: dashes and dots = radio, orange and red = buildings |
| 0.607 | 27 Dec | **FPV video with sound** (Video receiver… > Sound, off by default) |
| 0.606 | 25 Dec | Aircraft: adsb.fi no longer refuses uavmap again and again |
| 0.605 | 24 Dec, 25 Dec | **"Worst for radio": one entry for buildings in a row**. The standalone version has video in the flight panel again after its video window is closed. A trashcan deletes a waypoint |
| 0.604 | 24 Dec | **FPV video lighter**: 5 MS/s with half the work, the other qualities a little lighter. 24 bugs fixed after a review of the whole program |
| 0.603 | 24 Dec | **One installer for both versions**, with an icon for each. Buildings sharp three times sooner when zooming in |
| 0.602 | 23 Dec, 24 Dec | **Standalone version**: everything the browser version does, in its own window without a browser, for about a tenth to a quarter of its work in flight. Map in flight and FPV video lighter in the browser too |
| 0.601 | 22 Dec, 23 Dec | City map, building import and waypoint edits faster, 10 bugs fixed, video window can be maximized |
| 0.600 | 19 Dec, 21 Dec | Clearer left panel, HUD resizes either way, session log, Linux video setup, video signal bar, install as app; starts without Earth Engine |
| 0.599 | 18 Dec | Tidier program folder, one launcher, manuals rewritten |
| 0.598 | 18 Dec | Clearer video settings, 40 MS/s quality |
| 0.597 | 17 Dec | kp_live always stops, FPV video in the manual |
| 0.596 | 17 Dec | Panel over the graph, clearer Windows video errors |
| 0.595 | 17 Dec | kp_live comes with the Windows installer, cleaner video display |
| 0.594 | 17 Dec | FPV video on Windows, video settings window |
| 0.593 | 17 Dec | FPV video in the flight panel |
| 0.592 | 17 Dec | Downloaded areas up to 5,000 km², a stopped download goes on |
| 0.591 | 16 Dec | Building outlines many times faster, areas can be copied to another computer |
| 0.590 | 16 Dec | Right click opens the map menu, middle click places the target |
| 0.589 | 16 Dec | Map menu on the left click (a mistake, corrected in 0.590) |
| 0.588 | 16 Dec | Radio signal shown on the route line |
| 0.587 | 16 Dec | More than twice as fast, far less memory, Clear all |
| 0.586 | 16 Dec | One mark per building, every radio obstacle listed, crash fixed |
| 0.585 | 16 Dec | Building outlines for Open Buildings |
| 0.584 | 16 Dec | Roof height at the mouse is the roof under it |
| 0.583 | 15 Dec | Make a mission on the map |
| 0.582 | 15 Dec | ‹ › in the waypoint popup (came out with 0.583) |
| 0.581 | 15 Dec | Black city at zoom 12.5 fixed |
| 0.580 | 15 Dec | About 10 times faster, same results |
| 0.579 | 15 Dec | Fixes the wrong home height of 0.578 |
| 0.578 | 15 Dec | JUMP missions checked, many fixes. **Do not use: radio result can be too good** |
| 0.577 | 15 Dec | Waypoint editor and mission reading fixes |
| 0.576 | 15 Dec | Runs on processors from before 2009 |
| 0.575 | 14 Dec | Windows 32-bit installer, link loss keeps home |
| 0.574 | 14 Dec | One release for Linux and Windows |
| 0.573 | 14 Dec | Missing terrain shown, saved missions and telemetry fixes |
| 0.572 | 9 Dec | Roof height at the mouse works offline |
| 0.571 | 9 Dec | Re-checks in seconds, target pin, field-test fixes |
| 0.57 | 8 Dec | Long routes use far less memory |
| 0.56 | 8 Dec | Downloaded areas, OpenSky, Earth Engine "too busy" fixed |
| 0.552 | 8 Dec | Not a release of its own: came out with 0.56 |
| 0.551 | 7 Dec | Quieter start, tracing off |
| 0.55 | 7 Dec | Automatic precision, several threads, files with several missions |
| 0.526 | 4 Dec | Aircraft diamond only from zoom 17 |
| 0.525 | 4 Dec | Diamond for the estimated position of an aircraft |
| 0.524 | 3 Dec | A ray every 2 m, aircraft icons by size |
| 0.523 | 3 Dec | airplanes.live as second aircraft source |
| 0.522 | 3 Dec | Two modes for the waypoint altitude marker |
| 0.521 | 3 Dec | Aircraft database included on Windows |
| 0.52 | 3 Dec | Aircraft icons from the ICAO database |
| 0.51 | 3 Dec | Load demo flight button |
| 0.5 | 2 Dec | Line of sight at 5 m, worked out on the computer |
| 0.45 | 2 Dec | config.ini lists every setting, aircraft every second |
| 0.4 | 2 Dec | Aircraft on the map (ADS-B), config.ini editor |
| 0.3 | 1 Dec | Map much faster on slow notebooks |
| 0.2 | 1 Dec | Building data box, one-line install |
| 0.1 | 1 Dec | First release, Linux and Windows |

---

## December 14 to 31: speed, fixes, mission making

### 0.616 (1 Jan 2027)

- **The video no longer gets late when the computer cannot keep up** (too hot, or busy with something else). The receiver then filled its queues and kept them full: 0.2 seconds late at 20 MS/s, 0.4 at 10, for as long as it was too slow. Seen on a Celeron N3450 that had slowed itself down at 70 °C: the receiver 176 ms late instead of 12. Now it leaves out a whole picture at a time and stays on time. Tried with the receiver slowed down on purpose to just too slow: 219 ms before and 18 now at 20 MS/s, 431 and 26 at 10; 1 to 5 of 50 pictures a second left out. The terminal says when it happens often.
- **Standalone version: the video window takes a third of the work it took**, a quarter in colour (window of 1600 x 843: 5.2 to 1.8 % of a processor core, in colour 12.4 to 2.8), so each picture is on the screen sooner.
- **Colour no longer goes away for good after lost video data** (PAL): it was gone until the next loss.
- **Sound only: the delay comes back down by itself** after the computer was busy. It only grew before.
- **FPV video with less delay.** With the normal settings (25 pictures a second, a limit of 25) every picture waited in uavmap for the limit's own clock, 20 ms on average, up to 40. A picture now goes the moment it is there, whatever "Panel FPS limit" says; the same number of pictures, no more work. In the page and in the standalone version.
- **Old pictures no longer pile up in the browser when the computer cannot keep up.** The page took them out of a queue one after the other, in colour at full size 0.2 to 0.6 seconds of them. They are now read beside the page, which always gets the newest. Tried with made-up pictures and the page slowed down: 20 times, colour, full size: 335 ms before, 19 now, and all pictures drawn instead of half; 12 times: 180 and 14. Black and white at half size was never that late: 14 ms without this, 10 with it.
- While uavmap calculates something, a picture waits 4 ms for it instead of 16.
- **uavmap measures the whole delay** (camera, transmitter, receiver, uavmap, screen) with the drone's camera: http://127.0.0.1:8766/delay, and in the standalone version the D key in the video window.

### 0.615 (31 Dec 2026)

- **FPV video in colour is much lighter.** On a Celeron N3450 with a real transmitter the video receiver takes 40 % less of the processor at 10 MS/s and 31 % less at 20 with sound. At 10 MS/s colour now costs about 13 % more than black and white. The lock, the delay and the colours are the same.
- **Colour at 10 MS/s (Quality "Low") no longer has orange and green stripes** over the whole picture (PAL cameras).
- The colour stripe filter (off by default) works as before and is now by far the heaviest setting in colour: switch it on only if small text shows false colours.

| Video receiver, MHz of processor | 0.613 | 0.614 | 0.615 |
|---|---|---|---|
| Black and white, 5 MS/s | 930 | 680 | as 0.614 |
| Black and white, 10 MS/s | 1140 | 770 | 800 (the same, measured again) |
| Black and white, 20 MS/s with sound | 2140 | 1590 | as 0.614 |
| Colour, 10 MS/s | not measured | 1510 | **910** |
| Colour, 20 MS/s with sound | not measured | 2570 | **1780** |

Celeron N3450, Linux, real transmitter, runs of 30 s, Fast decoder on, Level fix off, half size, every 2nd picture. Two runs of the same thing differ by up to 14 %. 0.613 was measured with 0.614's lighter way of reading the card, so as it was published it took more than this.

### 0.614 (31 Dec 2026)

- **FPV video in black and white takes about a third less of the processor.** On a Celeron N3450 with a real transmitter: a third less at 10 MS/s, a quarter less at 5 and at 20 with sound. This is with Level fix off; with it on, a sixth less. The lock, the delay and the range are the same, the picture looks the same. The least work: Quality "Low", Colour off, Level fix off.
- When that computer got hot and slowed itself down, 20 MS/s with sound went on without a break in a 30 second test, where the version before lost the picture 3 times.
- **Linux: the video card's data is read with less work too**, the lighter way Sound only already used, in colour as well.

### 0.613 (30 Dec 2026)

- **The transmitter's sound no longer goes silent for good** (Sound only, and sound with a picture; Linux and Windows). When the data of the video card broke off for a moment, 35 ms of nothing was enough, the sound stayed silent until the receiver was started again, while the window still said "Sound: 6.5 MHz". Now it is back as soon as the data is.
  - It also comes back as loud as it was: such a gap left it at a third of its loudness for many seconds.
  - After such a gap the receiver took more than twice the processor time, for as long as it ran. Fixed.
- **Sound only is lighter for the processor**: a third less work for the sound, no second thread, and on Linux fewer wake-ups and copies for the card's data.
- **The video receiver is started again by itself** when it ends while it runs, for example when the card's plug came loose. uavmap tries for 5 minutes; the camera button stops it. With a picture too.
- **Linux: the video receiver goes before other programs**, as the sound system does, without a password (through rtkit, which desktops have). A busy computer loses the card's data later.
- Video receiver… and the terminal say "Sound breaks off: data from the card gets lost (is this computer too busy?)" when that is so. Before, they went on saying "Sound: 6.5 MHz".

### 0.612 (30 Dec 2026)

- **Video receiver, Quality = Sound only: the shortest delay this computer can do** (Linux and Windows). About 16 ms in the receiver program and the sound system, measured on Linux with PulseAudio, also with the processor fully busy. Before: 80 to 130 ms, and up to 250 ms for the first half minute or after the computer stood still for a moment.
  - It waits for as little sound as it can. Where that is too little for the computer, it adds a few ms by itself.
  - After a stall the late sound is skipped. Before, it caught up very slowly.
  - Windows: it goes straight to Windows' sound engine.
- **Video receiver… shows what it hears of the sound and how late it is**, at the top beside "Running: 25 FPS": "Sound: 6.5 MHz, 16 ms late", or why there is no sound. Both versions, with a picture too. The terminal says it as well.
- Sound with a picture sounds as it did.

### 0.611 (29 Dec 2026)

- **Aircraft glide smoothly again** (both versions). Since 0.606 they could jump at every update, 65 m on average, on a computer whose clock is a little behind. adsb.fi has new positions every 2 s, so they are up to 2 s old when they come. With the clock 2 s behind, uavmap took them all for brand new. At one request a second the mistake was always the same and nobody saw it; at one every 1.3 s it changed at each update. Now uavmap learns from the answers how wrong the computer's clock is, to a fraction of a second, and knows how old each position is, at any request rate.
- **Video receiver: Quality = Sound only (no picture)** (both versions, Windows and Linux): the sound of the drone's video transmitter alone, for a slow computer in the field. No picture is worked out, so it takes about a third of the processor work of picture and sound at 20 MS/s. The camera button starts and stops it, the flight display stays, and settings that only matter to the picture are hidden. The sound decoder itself also does less work.

### 0.610 (27 Dec 2026)
- The grey "lost below" and "weak below" lines of the graph cross the flight line exactly where it changes to dots or dashes. Before, they were smoothed and crossed it up to 35 pixels too early or too late. They now show the same height as the box at the mouse ("ok ≥14 m").
- They have the same dots and dashes as the route, also in the graph's legend.
- Weak signal starts and ends with a gap, so that the first dash is not taken for full signal.
- Behind several buildings the lowest good height could come out on the wrong side of the planned one. Fixed.
- "full ↑ m" at the top of the graph is shown beside "lost ↑ m" where there is room.

### 0.609 (27 Dec 2026)

The user's choice of sketches. Both versions. The check results are the same.

- **Signal lost = very fine dots, close together** (one every 4.5 pixels, before every 13). Weak = longer dashes (14 pixels, before 9). Before, the dots of a lost part and the dashes of a very weak one looked much the same. On the map, on the graph and in "Worst for radio".
- The gaps between dashes still grow as the signal gets weaker, but less (6 to 12 pixels, before 4 to 18).
- Where a lost part is also too close to a building or would hit one, its orange or red dots are thicker, without the thin line through them.
- The dots end exactly where the signal comes back.
- The grey lines "weak below" and "lost below" of the graph have the same dashes and dots.

### 0.608 (27 Dec 2026)

The user's choice of four sketches. Both versions. The check results are the same.

- **One set of signs for the route**, on the map, on the graph and in "Worst for radio". The kind of line is the radio: whole = full signal, dashes = weak, dots = lost. The colour is the buildings: orange = too close, red = would hit. Before, orange and red meant buildings on the map, but the radio on the graph and in the list.
- The graph shows for the first time where the route is too close to a building or would hit one: orange and red on the flight line, which is white now (black in the light theme), no longer green.
- "Worst for radio": the strip under each entry has dashes and dots. The shadow of the chosen one is purple, as its triangles, and lies under the route line.
- A purple number no longer covers an orange or red part of the route: on the map it goes beside it, on the graph it is under the flight line.
- The two grey lines of the graph are called "weak below" (dashed) and "lost below" (dotted), before "100% link" and "0% link".
- The thin line between orange or red dashes and dots is almost twice as thick.

### 0.607 (27 Dec 2026)

- **FPV video with sound**, both versions, Windows and Linux: the sound of a video transmitter with a microphone, on the computer's speakers. Video receiver… > **Sound**, off by default (`[video] sound`). Only at 20 or 40 MS/s: the sound is 5.5, 6.0 or 6.5 MHz beside the picture, which 10 and 5 MS/s do not reach. uavmap finds which one by itself; the terminal says what it hears ("Sound: 6.5 MHz"), or why there is none. Silent when the signal is too weak. At 40 MS/s with Sound on, the receiver turns its gain down by itself near a strong transmitter, or the sound would crackle. Tried with a real transmitter with its own microphone, at 40 MS/s.
- The picture is the same as before, and without Sound so is the processor work.
- Linux: kp_live is built again by `sh packaging/linux/1install.sh` (or `sh packaging/linux/2video_setup.sh update`).
- Linux Mint 21 and Ubuntu 22.04: kp_live could not be built there (their compiler, GCC 11, lacks something it used). Fixed.
- Manuals: how to get sharp building outlines where there is only Open Buildings, step by step. The pictures show a made-up place in the ocean (PR #162).

### 0.606 (25 Dec 2026)

- **Aircraft: adsb.fi no longer refuses uavmap again and again.** It allows one request a second, and uavmap asked exactly once a second: some arrived a little too close together, and after each refusal uavmap waited 30 s. Now it asks every 1.3 s (`[adsb] live_refresh_ms`; a config.ini with the old 1000 gets 1300 once), waits a few seconds after a refusal, and then asks a little less often for a while. That also makes room for a second computer on the same internet connection.
- READMEs and manuals rewritten, shorter (PR #160).

### 0.605 (24 and 25 Dec 2026, PRs #155, #156 and #158)

- **"Worst for radio": buildings one after the other are one entry.** Several buildings that ruin the route without a break were as many lines. Now it is one line: the worst loss, the whole length, and the height with full signal behind all of them. "×7" under the triangle = 7 buildings; they have the same number on the map. A break of more than 40 m starts another entry. Both versions. No check result changes.
- A click on the entry shows the shadow of all its buildings as one shape.
- **Standalone version, fixed:** after closing the video window (or the flight panel's own window), the flight panel showed no video, also not after pressing the camera button.
- Waypoint box (25 Dec, same version): the button that deletes the waypoint is a trashcan. It was an X, which looked like "close". Both versions. **Installed 0.605 before that? Install it again.**

### 0.604 (24 Dec 2026, PRs #153 and #154)

FPV video (kp_live, both systems):

- **5 MS/s (quality lowest) with about half the processor work** (PR #153). The field notebook (Celeron N3450) showed 40 % at 5 MS/s against 20 % at 10: 5 MS/s is the lightest quality again. Instructions a sample for the demodulator: 158 before, 76 now. The same lock.
- **10 and 20 MS/s with the light decoder, and 40 MS/s: about 5 % less work.** The same lock; the pictures differ only in rounding. 10 and 20 MS/s with the normal decoder cost what they did.
- 5 MS/s: after the receiver changed its gain, the picture broke up for a moment. Fixed.
- 5 MS/s: the signal bar showed a number that meant nothing at that rate. It comes from the picture's sync now.
- Comb filter at 5 and 10 MS/s: it filtered unevenly (its edge was above what the rate can hold). Fixed.
- Windows, a processor without AVX2: kp_live-avx2.exe crashed instead of saying so, and uavmap could start it again and again. It now ends at once and uavmap uses kp_live.exe.
- The video could stop when two pictures came at the same moment. Fixed. A problem while reading the video now stops kp_live and says why.
- kp_live.log ends with every picture size it got: what to put in picture_size.
- Linux: video set up in another folder (`KEPYUR_DIR`): updates rebuilt nothing there. They look where config.ini says now.

A review of the whole program found 24 bugs: the video ones above (from the gain step on), and these. All fixed, each with a test:

- Both versions: switching the telemetry source away from a replay and back opened the recording's mission again, over your changes.
- Browser: a waypoint held still for 10 s while dragging was dropped there; a drag that never ended left a thin line on the map.
- Browser: a waypoint popup opened over another stopped updating its clearance and could lose what was typed.
- Browser: a building file that could not be sent left Import file and Remove disabled.
- Browser: turning off the aircraft gliding (A) left it running unseen.
- Browser at 125 or 150 % screen scale: the graph was drawn from nothing at every update.
- Standalone: map squares were asked for two or three times on a slow connection. Once now: the map fills sooner.
- Standalone: removing a downloaded area while its list changed could remove another one. A long name could write past its place in memory.
- Windows: a file dropped on the uavmap standalone icon stopped it from starting. Building data dropped on the icon while uavmap runs: it says to close uavmap or use Import file, instead of changing files in use.
- Demo flight: a mission it cannot fly ended it without a word. It says why now.
- Linux: `1install.sh buildings.zip` from another folder did not find the file; a wrong name now says so. `1pack.sh` packed files uavmap was writing: it asks to close uavmap first, and a stopped pack leaves no broken file.

### 0.603 (24 Dec 2026)

- **One Windows installer for both versions**, with two icons: uavmap (in the browser) and uavmap standalone (its own window). Missions, settings and downloaded areas stay. It takes the place of the two installers of 0.602: a standalone version of that one is replaced. If you pinned it to the taskbar, pin it again.
- A release has three files instead of six: Windows 64-bit, Windows 32-bit and Linux. Each has both versions.
- **Standalone version: "Line of sight failed: the line of sight file is damaged"** after a waypoint was moved or added, and on routes that leave the city data. The file was good: the window took its order for damage. Fixed. Long messages under "Worst for radio" are shown whole.
- Standalone window, on a slow computer: when an answer came late, the mission from before your last change could come back, or the window asked about "another mission" in the browser without a browser. Fixed.
- **Zooming in, the buildings are sharp about three times sooner** (PR #151, both versions). The sharp squares waited behind city squares that were empty and behind the squares of every zoom on the way. Now: nearest first, none for nothing, and each takes half to a quarter of the processor work. Measured on a processor slowed to one of 2008, with 1 million outlines: 2.3 to 3.7 s before, 0.8 to 1.2 s now.
- Dragging the map shows less black: a strip around it is drawn ahead, after what is seen.

### 0.602 (23 and 24 Dec 2026, PRs #144 to #149)

For the notebook in the field: the same map, panels and video, for less work. From this version on there are two versions of uavmap for each system (Linux, Windows 64-bit, Windows 32-bit):

- **Browser:** as before.
- **Standalone:** its own small window (`native/window`, in C) with everything the browser version does: missions and their checks, map, route, drone, flight panel, graph, next-waypoint card, aircraft, video, recordings. No browser. Same checks and same numbers: a test compares them with the page's.

Measured on a computer without a graphics card, in ms of processor a second:

| | Browser (Chrome) | Standalone |
|---|---|---|
| Map and flight panel in flight | 218 | 52 |
| Dragging the map | 827 | 130 |
| The window's memory | | 30 MB |

- Linux: a second icon, **uavmap standalone**, or `./run.sh --window`. After `git pull`, run `sh packaging/linux/install_launcher.sh` once for the icon.
- Windows: a setup file of its own. Both versions can be installed; they share missions and settings. Uninstalling one keeps the data for the other.
- The names of the downloads have `browser` or `standalone` in them.

The browser version, before and now, in ms of processor a second:

| | 0.601 | 0.602 |
|---|---|---|
| Map and flight panel in flight, Chrome | 288 | 218 |
| Dragging the map, Chrome | 989 | 827 |
| Zooming, Chrome | 1147 | 884 |
| Video: receiver (kp_live, 10 MS/s, black and white) | 340 | 210 |
| Video: uavmap | 42 | 13 |
| Video: the window in the browser (Firefox) | 190 | 158 |

- In flight every message from the radio is one redraw of the page. Before, the panel, the drone, the graph and the card came apart: two or three.
- The flight display has the dots it takes on the screen, not four times as many. The building squares are plain pictures.
- Video: kp_live draws only the pictures and dots that are shown, and its parts wake each other less often (1 ms more delay). The pictures are the same to the last bit. Linux: `1install.sh` builds kp_live again by itself; without that the video works as before.
- Chrome or Chromium is lighter than Firefox: a third less in flight.

Added on 24 Dec, same version. **Installed 0.602 before that? Install it again:**

- **Standalone version: missions are made and changed in it.** As on the page: New mission in the right-click menu, double click to add a waypoint, drag to move it, click it for its height, speed, type and hold time, waypoints before and after, delete, the new check after an edit, Save mission (also Ctrl S). The same edits save the same file as in the browser. "Plan in browser" is gone: nothing needs the browser any more, only the Google sign-in for Earth Engine, once.
- **Standalone version: the flight panel in its own window**, for a second screen: the arrow ↗ in its top bar. It keeps its shape, remembers its place, and shows the video too.
- **Standalone version: the left panel of the browser version.** The bar at the top with its own menus is gone. In its place: Mission, Home and heights, Route check, Telemetry, Map and graph, Building data and All settings (config.ini), with the same names, order, fields and hints as on the page. A test compares the names, so the two stay alike.
- New in the standalone window, before only in the browser: importing building data and its order, downloaded areas (list, download, the boxes on the map), the config.ini editor, the video receiver settings, USB device, UDP port and mwp, precision, Clear all, and the map's layers button.
- ◀ hides the panel, ☰ shows it again. The work in flight did not grow.
- Both versions: the config.ini editor shows the file as it is now when you open its section. Before, Save was refused after another setting had been changed.
- **uavmap ends when you close it.** The helper processes that draw the building map were never told to end: they stayed in the background after every run, unseen (both versions, Windows and Linux). They end now, also after a crash, and the Windows installer stops the ones an older version left.
- Closing the standalone window ends uavmap, also when its page is still open in a browser (a forgotten tab kept it running).
- Closing did not wait well: a network that did not answer could hold it up. Now it takes 10 seconds at most. Starting again right after closing works.
- Windows: a map square asked for twice at the same moment is no longer left out.
- Standalone: saved checks from before 0.587 open too (they are checked again).
- Fix (standalone): the flight panel's place is used again at the next start.

### 0.601 (22 Dec 2026, PRs #139 to #143)

The same results as 0.600: maps, databases, heights and radio numbers were compared one by one. The times are of one computer, with a made-up city of 806,000 buildings.

- City buildings on the map: a square far away (zoom 13) 79 -> 25 ms, near (zoom 16) 4.4 -> 1.9 ms. All squares of the city, once after an import: 6.2 -> 2.5 s. The shapes are filled in C now, with the same pixels as before.
- Importing building data: 806,000 buildings (GeoJSON) 19.7 -> 3.1 s, a shapefile of 103,000 4.2 -> 0.5 s. Joining two datasets 14 -> 5 s. A large GeoJSON file is read piece by piece, no longer whole into memory. The database is 2 to 15 % larger.
- After moving a waypoint (Re-check wait 0): the new result on a 155 km route 1.42 -> 1.09 s, on a 22 km route 0.47 -> 0.36 s. The page draws about 35 to 40 % less: the graph is kept in layers, the route line is only made again when it changed, and the app sends the highest of every 16 heights along.
- The graph no longer moves a little to the right when the first radio obstacle comes.
- Fixes, building import: in a shapefile with deleted rows every building after one got the height of the next (**import such a file again**); files with accents in another encoding than UTF-8, and a GeoJSON file with a mark in front, were refused; a failed import left a large half-finished file.
- Fixes, the rest: with a full disk the telemetry stopped when the UAV armed (now only the recording stops, and it is tried again every 30 s); the building outlines were missing where three downloaded areas overlap; one setting written as `name: value` in config.ini made the whole file unreadable after changing it in the page; config.ini saved by an old Notepad (UTF-8 with a mark in front) was not read; one accent in another encoding switched the aircraft off.
- Video window (23 Dec, same version): a maximize button, the square under its camera button; both buttons are half the size they were. The browser does not let the window on top fill the screen, so the video goes on in an ordinary window as big as the screen, which does not stay on top.
- Linux download (23 Dec, same version): `2video_setup.sh` could not build kp_live from the .tar.gz, a file was left out of it. A copy made with git always had it.
- A line of sight saved by 0.601 cannot be opened by 0.600 or older (after going back to an old version: check the mission again). Older ones open as before.

### 0.600 (19 Dec 2026, PRs #123 to #135)

- Left panel in seven sections that fold: Mission, Home and heights, Route check, Telemetry, Map and graph, Building data, All settings (config.ini). Open or folded is remembered; a folded one shows its main value.
- Flight panel (HUD): resize it at the right edge, the bottom or the corner; it keeps its shape. Same in its own window. Its top bar (flight mode, camera, arrow, minus) keeps its normal size.
- FPV video in its own window, on top of uavmap (Chrome, Edge): the camera button with the arrow, beside the panel's camera button. The picture as big as the window, its own camera button. While it is open the flight panel shows no video; the button again closes it.
- Video window: the receiver's signal as a bar `[▬▬▬   ]` (green, yellow weak, red lost), over the top of the picture. Static when there is no picture (no lock). Optional stats box (FPS, LAT, CPU, DROP): Video receiver… > Stats box, on or off at once.
- Install as app (Chrome, Edge): from the browser's menu; the video window stays on top there too. Windows: the uavmap icon then opens uavmap's own window, and the browser's uavmap icons start uavmap first.
- "UAV GPS altitude error" removed: the margin covers it (10 m by default; the GPS was 15 m wrong in a real flight).
- Video receiver errors: one short line in the terminal, the same one not again for 5 minutes, nothing in the HUD.
- Session log `logs/uavmap.log`, new at each start, with the page's errors too.
- Linux: `sh packaging/linux/2video_setup.sh` sets up a TP-Link card for video (also `check`, `undo`); the installer offers it.
- Linux: updating builds kp_live again.
- Faster: the HUD and the graph draw only what changed; a waypoint edit on a 57 km route 490 -> 215 ms, same results. After an edit the page reuses the radio numbers of the rays that did not change: about 30% less on a long route.
- Earth Engine (21 Dec, same version): the start gives up after 20 s with a line in the terminal instead of hanging at "Rays:" forever; uavmap starts anyway (saved missions, downloaded areas) and the next new check tries again. Addresses: IPv4 first (a broken IPv6 route stopped Google's sign-in).
- Fixes: page 1 px too high, replay bar over the HUD, "Target 10.81 km" on two lines, all three TP-Link cards found for USB 3, a second uavmap is refused, aircraft asked less often while off, the Video receiver window off screen in a narrow window, folded section titles on two lines, the installer's count of saved missions, the flight panel outside the map after showing the left panel again, building outlines drawn over the city data at its edge.

### 0.599 (18 Dec 2026, PRs #114 to #121)

- Tidier program folder: the Python files and their data are in `lib/`, the manuals in `manuals/`, the Linux install scripts in `packaging/linux/`. Unused files deleted.
- One launcher, `run.sh` (Auto). Custom precision is chosen in the page and remembered.
- Graphics card option removed (it was not faster); an old `gpu` setting becomes `auto`.
- Manuals rewritten for this version; the manual explains the left panel.
- New install address: `.../main/packaging/linux/1install.sh`. After updating, run `sh packaging/linux/install_launcher.sh` once to fix the menu icon.

### 0.598 (18 Dec 2026, PRs #111, #113)

- Video receiver window: clearer names (Resolution, Receiver FPS, Panel FPS limit, Size, Fast decoder, Level fix...) and an explainer beside the window for the setting under the mouse.
- Receiver FPS lists real rates (50, 25, 16.7... for PAL); the explainer shows camera, kp_live and panel rates with the values set.
- Quality shown in MS/s (million samples a second): 40 (new, sharpest, USB 3), 20, 10, 5 (may not lock).

### 0.597 (17 Dec 2026, PRs #108 to #110)

- Turning the camera off, or closing the app, always ends kp_live (it is killed if it does not end by itself).
- A kp_live left running from before is closed on Linux too before the video starts.
- MANUAL.md: FPV video section (the drone's VTX, the card, Zadig, the settings window, settings for a slow computer).

### 0.596 (17 Dec 2026, PRs #104 to #106)

- The flight panel can be made bigger and moved down over the graph, to the bottom of the window (it was cut at the map's edge).
- Windows video: a kp_live still running from before is closed first; "permission denied" now says what to do (another program has the card, or it needs WinUSB with Zadig).
- Windows looks for kp_live only where the settings say and in uavmap's own folder (no more Downloads\kepyur).

### 0.595 (17 Dec 2026, PRs #99 to #102)

- The Windows installer brings kp_live (kp_live-avx2.exe and kp_live.exe, with Kepyur's source link, patches and licences): no video settings needed, only the card's WinUSB driver once (Zadig).
- Windows also finds kp_live in the Kepyur folder and in Downloads\kepyur (0.594 looked for the Linux path and said "kp_live not found").
- The flight panel keeps its size when the video starts.
- Over the video: speed and altitude as white numbers with a thin black outline (no boxes), the vertical speed bar with only its middle line.

### 0.594 (17 Dec 2026, PR #97)

- FPV video works on Windows too, with the Windows build of kp_live (kp_live-avx2.exe, or kp_live.exe on processors without AVX2: used by itself when the first one cannot run).
- "Video receiver…" in the Telemetry box opens a window with every video setting; Save, Save and restart, Start/Stop. No need to edit config.ini by hand.
- New setting `raw_io` (Windows only, off): kp_live's faster USB reading, still being tried.

### 0.593 (17 Dec 2026, PR #96)

- **FPV video in the flight panel** (Linux, with Kepyur's kp_live and its Wi-Fi card as the receiver). The camera button next to ↗ at the top of the panel starts the receiver; press it again to stop. Closing the app stops it too.
- While it runs, the picture fills the flight display, in the map's panel and in the pop-out window. Over it: only the speed and altitude boxes and the vertical speed.
- The button shows when kp_live is found in ~/kepyur. The app switches the card to USB 3 first if needed.
- New `[video]` section in config.ini: channel, quality (full, low, lowest), colour or black and white, comb filter, light decoder, every Nth picture, most pictures a second, picture size sent to the page. Used at the next start.
- Light on the processor: the page gets a quarter-size picture (enough for the panel; `page_size = full` for a sharper one), one byte a pixel in black and white, nothing while the page is hidden or the panel folded.

### 0.592 (17 Dec 2026, PR #95)

- **Downloaded areas can have up to 5,000 km²** (70 x 70 km). It was 1,000 km². That is what 32-bit Windows can open; the limit is the same for every version.
- **A stopped download goes on.** Stop, an error or closing the app keeps the heights that came. The area is in the list with its percentage: press ▶.
- The app no longer loads an area into memory: it reads only the places it needs from the disk. Same results. New areas take about 130 MB of disk per 1,000 km² (they are not packed any more).
- A damaged area file gives a message, never wrong heights. Each file is looked over once per start.
- Areas you already have work as before.

### 0.591 (16 Dec 2026, PR #93)

- **Building outlines come many times faster.** For large areas they now come from Google's own files, not from hundreds of Earth Engine requests. 957 km² with 1.4 million outlines, measured with a made-up file of that size: 12 s of work for the computer, 53 s in all at 100 Mbit/s.
- Small areas still come from Earth Engine, with 16 requests at a time (it was 4). The app takes the way that will be done first.
- A new area gets Google's file while its heights are still coming in. The file is kept 7 days: the next area nearby needs no download.
- The page shows how many MB are done and how long it still takes.
- Outlines also come when Earth Engine does not work.
- New **share_areas.py**: copies downloaded areas with their outlines to another computer, Linux or Windows. On Windows: Start menu > uavmap - Share areas.
- Roof heights of the outlines: each outline now looks only at its own pixels, so some change a little (86 % by less than 0.5 m, 1 in 100 by more than 4 m). The checks do not use them.

### 0.590 (16 Dec 2026, PR #90)

- Right click on the map opens the small menu: add waypoint, home, target, new mission.
- Middle click places the target. Until 0.588 these two were the other way round.
- The left button is again as in 0.588: drag the map, click for the roof height, double click to add a waypoint.

### 0.589 (16 Dec 2026, PR #89)

- A left click opened the small menu and a middle click showed the roof height. This was a misunderstanding, corrected in 0.590.
- The shadow from a building to the part of the route it blocks is lighter: 65 % see-through.

### 0.588 (16 Dec 2026, PR #88)

- The route line always shows the radio signal. Whole line = full, dashes = weak (wider gaps = weaker), dots = lost. The colours still mean buildings: white OK, orange caution, red unsafe.
- The radio obstacle list has only buildings that block more than 5 m of the route.
- The shadow from a building to the blocked part is easier to see.
- A route not checked yet is a thin white line (it was dashed).

### 0.587 (16 Dec 2026, PR #87)

- Faster, same results. From opening a file to everything on the map: 5 km 1.0 → 0.4 s, 21 km 1.6 → 0.6 s, 48 km 3.1 → 1.2 s, 96 km 6.9 → 3.0 s. Moving a waypoint: about twice as fast.
- Less memory: 630 → 110 MB after the start, 780 → 230 MB after a 48 km check.
- City buildings are drawn 2 to 5 times faster the first time.
- Saved route checks take a quarter of the space. Older ones still open.
- New **Clear all** button next to Saved missions: removes all saved checks and lines of sight, after asking. Mission files, recordings, city data and downloaded areas stay.

### 0.586 (16 Dec 2026, PR #85 and #86)

New:
- One mark per building: a tower that the city data holds in many parts is one outline and one triangle.
- The radio obstacle list is as long as needed (it was always 3), worst first. Each part of the route belongs to one building.
- The flight line on the graph is orange where the link is weak and red where it is lost.
- City buildings and Open Buildings outlines show at every zoom.

Fixed:
- The app could crash when building data was replaced, or an area removed, while the map was drawing.
- Telemetry froze when the computer's clock was set back.
- Buildings went black at half zoom steps after changing "Map shows".
- The Open Buildings picture stopped after some hours.
- Stopping an outlines download lost all of it. Now it goes on from there.
- Opening the same file again after changing it did nothing.
- The switches of the page damaged odd characters in config.ini.
- Up to 270 MB less memory per check. Short routes about 3 times faster.

### 0.585 (16 Dec 2026, PR #84)

- Downloaded areas show the real shape of each building (Google Open Buildings v3), on top of the 4 m squares. Also offline.
- The height at the mouse is the roof of the shape under it.
- **+ outlines** adds the shapes to an area you already have.
- The route check and line of sight do not use the outlines: they read the squares, as before.

### 0.584 (16 Dec 2026, PR #80 to #83)

- The roof height at the mouse is the roof under it. Before, it was the highest roof within 3 m. The same fix for a click on a building and for Set home on a roof. The route check was not affected.
- Documents: short GitHub page, new MANUAL.md with pictures, and docs/DETAILS.txt rewritten and checked against the code.

### 0.583 (15 Dec 2026, PR #79)

- Make a mission on the map: with nothing open, double-click for waypoint 1 (100 m above the ground), then once for each next one.
- Small menu on the middle button: add waypoint, home, target, new mission.
- Next-waypoint card: the A button is always there. Orange = automatic, normal colour = manual (the card stays on the waypoint you chose).

### 0.582 (15 Dec 2026, PR #78)

No release of its own: it came out with 0.583.

- ‹ and › in the waypoint popup open the waypoint before or after. The popup stays in place and the map slides.

### 0.581 (15 Dec 2026, PR #77)

- Fixed: the city was black at map zoom 12.5.

### 0.580 (15 Dec 2026, PR #75 and #76)

- About 10 times faster, same results. From opening a file to the radio result: 7 km 3.5 → 0.5 s, 16 km 11.7 → 1.2 s, 36 km 39 → 2.8 s.
- Moving a waypoint: 6 to 16 times faster. Changing the home height or radio: 6 to 19 times faster.
- Memory of a 36 km check: 1,446 → 265 MB.
- The heavy work is done by a small library of the app (`native/fast.c`). A graphics card is no longer needed for speed.

### 0.579 (15 Dec 2026, PR #74)

Fixes the bugs of 0.578:
- **Wrong home height:** with home on WP1, moving or deleting WP1 used the waypoint's altitude as the height of the ground station, so a weak link could show as OK. Checks saved that way are recognised when opened.
- A home set on the map stays when another file is opened. A saved mission opened after arming follows the arm point again.
- Save works again after a refused edit.
- JUMP missions: moving a waypoint in flight no longer puts another one on the card. A loop inside a loop is followed as INAV flies it.
- Radio redraw about 4 times faster than 0.578 on long routes.
- Replay keeps the whole flight when the computer's clock was corrected in flight.

Also:
- Fly-by-home waypoints are checked at home.
- The page says that the flight home of an RTH is not checked.

### 0.578 (15 Dec 2026, PR #73)

**Do not use this version: its radio result can be too good (see 0.579).**

- The route check follows JUMP legs. It refuses jumps it does not support and routes that cross the date line, instead of showing a partial result as clear.
- Saving keeps the altitude shown in the editor and waits for values still being typed.
- Downloaded areas can hold heights above 3,276.7 m. Missing waypoint data shows "?".
- The radio result counts what lies between the two ends of a flat roof.
- A saved check opens with its own home. A line of sight from another place is refused.
- Replay opens the mission number that was recorded and skips damaged messages.
- Replacing building data recovers from locked or damaged files.
- A silent uninstall on Windows keeps the Earth Engine sign-in.

### 0.577 (15 Dec 2026, PR #72)

- Fixed: deleting or adding a waypoint could change the wrong one when two waypoints were exactly alike.
- Fixed: a waypoint inside a comment was checked as part of the route.
- Files with 'single quotes' or action numbers now open.
- config.ini is read as UTF-8 everywhere (accents on Windows).
- The manual and test tools use WiFi port 14550, like the app.

### 0.576 (15 Dec 2026, PR #71)

- Made to run on processors from before 2009 (Core 2, Athlon 64 X2), where 0.575 and earlier stopped at the start. It uses an older NumPy (2.3) there, and in both Windows installers.

### 0.575 (14 Dec 2026, PR #70)

- New Windows 32-bit installer, next to the 64-bit one.
- Fixed: a radio link lost in flight for 30 s made the app forget home (bug of 0.573).
- A Windows update removes the libraries of the version before.
- Saving a large line of sight no longer holds up the progress of other checks.

### 0.574 (14 Dec 2026, PR #69)

- One release with the Linux and Windows files together (before: one for each).
- The config.ini editor notices that the file was changed elsewhere, also when both changes have the same time.

### 0.573 (14 Dec 2026, PR #68)

- Line of sight shows where terrain height is missing.
- Saved missions keep the original file and the chosen mission. Checking again after changing the ground data uses the new data.
- Each browser tab shows the progress of its own check.
- Telemetry handles a late GPS fix when arming and disarming. Replay uses the home rule saved with the recording.
- An incomplete aircraft report from one network no longer hides a good one from another.
- Windows: uninstalling from a folder of your choice keeps other files in it.

---

## December 7 to 9: long routes, downloaded areas, field test

### 0.572 (9 Dec 2026, PR #67)

- The roof height at the mouse reads a downloaded area first: at once, and without internet.

### 0.571 (9 Dec 2026, PR #66)

Changes after the field test of 9 December.

- Route check about 10 times faster (27 km: 6.5 → 0.6 s). After moving a waypoint only the legs next to it are worked out again (line of sight 14 → 2 s).
- "Re-check N s after a waypoint edit" can be set in the page.
- WP1 can be dragged when home is on it.
- A waypoint moved near the UAV is held on the card until it is reached and left. ◀ ▶ and A on the card.
- New target pin (for example a drop zone): distance, direction and approach scope. Not part of the mission.
- Roof height at the mouse for Open Buildings too, not only city data.
- The panel explains INAV's `!ERR`, `WAIT` and `OK`.

### 0.57 (8 Dec 2026, PR #64 and #65)

- Long routes use far less memory: 25 km 4.7 → 0.9 GB. A 50 km route, which closed the app before, takes about 1.3 GB.
- Fixed: a saved mission opened without its line of sight (since 0.5).
- Fixed: one short battery message could stop the telemetry until a restart.
- When the daily limit of Earth Engine is used up, the app says so at once.

### 0.56 (8 Dec 2026, PR #58 to #63)

- **Downloaded areas:** download Open Buildings and ground heights for a box once. Checks inside it are fast and work offline. Up to 1,000 km² each. A switch shows them on the map.
- Fixed: the Earth Engine error "Too many concurrent aggregations" stopped long checks.
- Aircraft networks: OpenSky added. adsb.lol is asked only as often as its daily allowance lasts. airplanes.live is no longer asked by default, because it now answers only people who feed it data.
- Windows: uninstalling removes everything the app made.

### 0.552 (8 Dec 2026)

Not a release of its own. The aircraft network changes were made under this number and came out with 0.56. The tags `v0.552-linux` and `v0.552-windows` exist, but they point to the code of 0.551.

### 0.551 (7 Dec 2026, PR #53 and #55 to #57)

- Quieter start: config.ini is no longer printed, and the address to open comes last, in green.
- Tracing is off by default. Flight recordings stay on.

### 0.55 (7 Dec 2026, PR #39 to #52)

Checks:
- **Automatic precision** replaces Low, Mid, High and Extreme: a ray every 2 m on any route length up to 100 km. Custom stays.
- Line of sight about twice as fast, on several processor threads (16 km: 8.2 → 3.9 s).
- A new edit stops the older calculation.
- Files with several missions: one is checked and edited at a time, chosen in a menu.

Page:
- Long routes are much lighter (22 km: 656 → 175 MB of page memory).
- Re-checks while editing are drafts: only the newest 20 are kept.
- Fixed: the app stopped answering after a long session with building data.

Aircraft:
- adsb.lol added as a third network.
- Aircraft update about every second again, glide without jumps, and labels move with their icon.
- Own update rates for the aircraft and drone icons in config.ini.

Development: GitHub runs the tests on every pull request from here on.

---

## December 2 to 4: aircraft on the map, line of sight on the computer

### 0.526 (4 Dec 2026, PR #38)

- The aircraft diamond shows only at zoom 17 and closer.

### 0.525 (4 Dec 2026, PR #36 and #37)

- A small cyan diamond shows the estimated current position of a moving aircraft, 330 ms ahead of its icon. It can be changed or hidden in config.ini.

### 0.524 (3 Dec 2026, PR #35)

- Line of sight: a ray every 2 m (was 5 m) at every precision. About 2.5 times more rays.
- Aircraft icons grouped by size, like FlightRadar24. New: four-engine propeller, four-engine jet, glider, balloon, drone, ground vehicle. Unknown = an X.
- Fixed: after Load demo flight the app started on the demo every time.
- Fixed: helicopter rotor, radar and target icons were almost invisible.

(The old release notes in `packaging/` list these changes under "0.51".)

### 0.523 (3 Dec 2026, PR #34)

- airplanes.live as a second aircraft source, next to adsb.fi. An aircraft seen by both is drawn once.
- Windows: no more error text in the console when the page is closed.

### 0.522 (3 Dec 2026, PR #30)

- Waypoint altitude marker, two modes in config.ini: **normal** (the next waypoint, only in WP flight mode) and **strg** (always shown, as before).

### 0.521 (3 Dec 2026, PR #33)

- The Windows installer includes the aircraft database that 0.52 needs.

### 0.52 (3 Dec 2026)

- Aircraft icons chosen from the ICAO aircraft database. Before, only six types had an icon.

### 0.51 (3 Dec 2026, PR #29)

- **Load demo flight** button: replays a recorded 5-minute flight over Palermo with its mission. Demo only, do not fly it.

### 0.5 (2 Dec 2026, PR #27 and #28)

- Line of sight at 5 m along the whole route. Low, Mid, High and Extreme differ by the route length they keep at that detail (5, 10, 15, 25 km). New Custom level.
- Adaptive rays: 2 to 4 times fewer rays on high flights.
- No Earth Engine needed inside the city data: city missions are faster and work offline.
- Optional graphics card (OpenCL).
- Time estimate and countdown. Line of sight can be switched off.
- Several building datasets, with an order.
- Line of sight results about 10 times smaller.
- Fixed: a route just over a level's length got half the rays.

### 0.45 (2 Dec 2026, PR #24 to #26)

- config.ini lists every setting in order, with a note on each. An older file is converted once and keeps its values.
- Aircraft update every second (was every 5 s).

### 0.4 (2 Dec 2026, PR #26 to #34, then #1 and #3 to #23)

The pull request numbers start again at 1 during this version.

- **Aircraft on the map (ADS-B)** around an airport, from adsb.fi. On/off button, filters by distance, height and ground, bearing from the drone and height above sea level.
- Magenta marker on the altitude tape for the waypoint ahead.
- Telemetry panel follows the flight data, 10 to 30 updates a second.
- Battery colour by charge left, corrected for the load.
- Choosing a mission file checks it at once. The mission text box and the Analyze, Fit and Clear buttons are gone.
- config.ini editor in the page.
- Fixed: on missions that end at home, the next-waypoint card jumped to the wrong waypoint.

---

## December 1: first releases

### 0.3 (1 Dec 2026, PR #23 to #25)

- Map much faster on slow notebooks: drawing the city no longer blocks the rest of the page.
- Fixed: the USB port box jumped back to the saved port while typing.

### 0.2 (1 Dec 2026, PR #11 to #22)

- **Building data box:** import a building file from the page (.zip, .shp, .geojson), or remove it, without a restart.
- Line of sight 3 to 4 times faster on slow notebooks.
- One-line install from GitHub on Linux.
- Earth Engine: project ID in config.ini, a test at the start, errors in plain words.
- The route result box is hidden until there is a result.
- Fixed: importing the same building file again kept the old heights on the map and in saved checks.

### 0.1 (1 Dec 2026, PR #1 to #10)

First version on GitHub and first release, for Linux and Windows.

It already had:
- Route check against buildings and ground, line of sight and radio link estimate.
- Live telemetry from the radio over USB or WiFi.
- Waypoint editor with Save.
- Flight recording and replay.

Added that day, before the release:
- Windows version with installer.
- Real building outlines at every map zoom where the city is drawn, and faster map loading.
- Only one building source drawn per place, with the order in config.ini.
- PFD flight display as the default telemetry panel.
- New app icon.
- Guide for building data from other sources.

---

## Before GitHub (November 2026)

Delivered as zip files, with their own numbers. The app was at v33 when it moved to GitHub. Only these steps were written down:

- **v24, 28 Nov:** the map worked together with mwp, which passed on the live position.
- **Standalone v15, 29 Nov:** a separate app without mwp. Telemetry straight from the radio, flight recording and replay.
- **30 Nov:** waypoint editor, Save mission, config.ini by category, freeze tracing. Fixed: the page froze when a check finished while a waypoint was being dragged.
