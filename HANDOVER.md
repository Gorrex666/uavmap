# Where the work on 0.600 stands (18 Dec 2026, 04:55). Delete this file before merging.

Branch `clearer-panel-0600`, from main at 0.599. Nothing is merged or released. All tests pass
(`python -m unittest discover -s test` from the top folder, `node --test test/test_*.js`).
The user saw the HUD preview and said OK: after the steps below, publish (pull request, checks, merge, tag `v0.600`).

## Done
- Left panel: seven foldable sections (index.html, app.js `SECTIONS`), open or folded is remembered, a folded one shows its main value.
- HUD: pulled on either axis or at an edge, always the same shape (the user's choice). Same in its own window (panel.html).
- "UAV GPS altitude error" removed (the user's choice: the margin covers it). Tell him: the margin is 10 m by default, and the GPS was 15 m wrong in a real flight.
- Video receiver errors: one short line in the terminal, the same one not again for 5 minutes, nothing in the HUD.
- Session log: `logs/uavmap.log`, written again at each start (lib/session_log.py).
- Linux: `packaging/linux/2video_setup.sh` (setup, check, undo), also offered by 1install.sh. Tried for real without a card; never with one.
- Faster: HUD and graph draw only what changed, less browser work; a waypoint edit on a 57 km route 490 -> 215 ms. Same results.
- Small fixes: page 1 px too high, replay bar over the HUD, "Target 10.81 km" on two lines, all three TP-Link cards found for USB 3, two uavmaps at once refused, aircraft asked less often while off.

## Left to do
1. Pictures: look at `manuals/img/new/` (made by `test/manual_pictures/`; its paths are those of the old workspace). panel-1.png and panel-2.png replace the
   ones in manuals/img. screen_try.png still needs badge 7 on the Telemetry section, then it becomes screen.png.
2. MANUAL.md: left panel table (1 file and saved, 2 result, 3 home, 4 Home m ASL, 5 WP heights, 6 margin, 7 buildings, 8 radio, 9 precision, re-check, line of sight,
   10 telemetry from, 11 home set at, mwp, 12 windows, video, demo, 13 map, 14 import, 15 areas, 16 config.ini, 17 save, 18 hide), HUD resize, the Linux card
   (2video_setup.sh), the log, new names of the boxes, GPS error -> margin. Also DETAILS.txt (2, 13, 16, 19), README.md, FIELD_INSTALL.txt, config_layout.py notes
   (then config.ini.example = render()), test/fake_flight.py and test/WIFI_TEST.txt texts, CLAUDE.md.
3. version.py 0.600, CHANGELOG.md, packaging/release-notes.md.
4. Last look at the page, pull request, checks on GitHub, merge, tag v0.600 (tag pushes from Claude were refused before: then the user pushes it).
5. Project doc: claude/version-history.md and a release note.
