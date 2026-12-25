UAVMAP'S OWN WINDOW (the standalone version)

A small program in C that does what the page does, without a browser. uavmap itself
(app.py) runs behind it: the window asks it for everything, as the page does (127.0.0.1
only). lib/window_app.py is uavmap's side of it.

The window draws into ordinary memory (no graphics card needed) and puts only what changed
on the screen. It must run on processors of 2006: SSE2, nothing newer.

Build, after every change here (what it needs: at the top of build.py)
  python3 native/window/build.py linux-x86_64     then commit the program
  python3 native/window/build.py                  for this computer
  The Windows programs are built on GitHub (release.yml, checks.yml).

Test
  python3 -m unittest discover -s test -p "test_window.py"
  --steps FILE plays a list of clicks and keys and saves pictures: see steps() in main.c.

The rules, the numbers and the left panel are the page's (static/index.html, app.js,
panel.js, adsb.js): change both. test_window.py compares them.

What each file does
  win.h, ui.h     what the parts share
  main.c          start, mouse and keys, puts the parts of the picture together
  app.c           what is open: missions, checks, lines of sight, settings
  side.c          the left panel
  form.c          what it is made of: fields, choices, ticks, buttons, questions
  edit.c          making and changing missions, Save mission
  data.c          Building data and Downloaded areas
  vidset.c        the Video receiver box
  ui.c            menus, layers, round buttons, radio obstacle list, legend, labels
  live.c          the drone from the telemetry, its place on the route
  panel.c         the flight panel, also in its own window
  card.c          next waypoint card and zoomed view
  video.c         FPV video, its own window
  own.c           what the two extra windows (video, flight panel) share
  map.c           map squares and dragging
  route.c         the route on the map
  graph.c         the height graph
  aircraft.c      aircraft (ADS-B)
  radio.c         radio and clearances
  obstacles.c     worst for radio
  mission.c       reads saved checks
  numbers.c       --numbers, for the test
  gfx.c           pictures, text, shapes
  net.c, json.c, png.c, geo.c, theme.c, screen.c, util.c    small helpers

What others made (their licences are here, or in the source)
  SDL2 (zlib licence): windows, mouse, keyboard. build.py downloads it.
  PlutoVG (MIT) with parts of FreeType (FreeType licence) and stb (public domain):
  shapes, text outlines and PNG reading, in plutovg/.
  Portions of this software are copyright (c) 2006-2024 The FreeType Project
  (www.freetype.org). All rights reserved.
  DejaVu fonts (their own free licence), in fonts/.
