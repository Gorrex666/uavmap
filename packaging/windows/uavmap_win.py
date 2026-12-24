"""uavmap.exe and uavmap-standalone.exe: the Windows programs the installers put in the Start menu.

  uavmap.exe                     start the app, open http://127.0.0.1:8766 in the browser (in uavmap's own
                                 window when it is installed as an app: app_window.py)
  uavmap.exe --sign-in           sign in to Earth Engine (once)
  uavmap.exe buildings.zip       install building data from a file (or drop it on the icon);
                                 the page does the same: Building data > Import file
  uavmap.exe --share-areas       copy downloaded areas to or from another computer (share_areas.py); a
                                 file made by it can also be dropped on the icon
  uavmap.exe --selftest          check the packaged libraries work (used by the build)
  any other options go to app.py (--demo, --fake-obstacles, --preset CUSTOM ...); --no-browser
  does not open the browser.

uavmap-standalone.exe is the same program for the standalone version: it opens uavmap's own window (app.py --window,
lib/window_app.py) instead of the browser and ends with it. It has no console: one is made for the options above that
talk to the user, and what goes wrong is shown in a message.

Settings and data live in %LOCALAPPDATA%\\uavmap (see paths.py).
"""
import multiprocessing
import os
import socket
import sys
import tempfile
import threading
import time
import traceback

PORT = 8766
DROPPED = (".shp", ".zip", ".geojson", ".json", ".geojsonl", ".geojsonseq")   # files uavmap takes on its icon (areas: .zip)
STANDALONE = getattr(sys, "frozen", False) and os.path.basename(sys.executable).lower().startswith("uavmap-standalone")


def console():
    """uavmap-standalone.exe: a console window, for what asks or tells something there."""
    if STANDALONE and sys.stdin is None:
        import ctypes
        if ctypes.windll.kernel32.AllocConsole():
            sys.stdin = open("CONIN$", encoding="utf-8", errors="replace")
            sys.stdout = sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)


def message(text):
    if STANDALONE:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(text), "uavmap", 0x10)   # MB_ICONERROR


def up(port):
    try:
        socket.create_connection(("127.0.0.1", port), 1).close()
        return True
    except OSError:
        return False


def pause():
    if sys.stdin and sys.stdin.isatty():
        input("\nPress Enter to close this window.")


def sign_in():
    try:
        import ee
        print("A browser window opens: sign in with the Google account of your Earth Engine project.")
        ee.Authenticate(auth_mode="localhost")
        print("Signed in.")
        import ee_setup
        ee_setup.ask()   # project ID, if not set yet
        p = ee_setup.project()[0]
        if p:
            print("\nChecking Earth Engine with your project...")
            ee_setup.check(p)
        print("Start uavmap again.")
    except Exception:   # readable before the window closes
        traceback.print_exc()
        print("\nNot signed in (above: why).")
    finally:
        pause()


def build_city(path):
    if up(PORT):   # it has the building data open, and Windows does not replace an open file
        print("uavmap is running: import the file in its page (Building data > Import file),")
        print("or close uavmap and drop the file on the icon again.")
        return pause()
    import build_city as bc
    print(f"Installing building data from {path} (takes a few minutes)...")
    try:
        bc.build(path)
    except bc.ImportError_ as e:
        print("Not imported:", e)
    except Exception:   # readable before the window closes
        traceback.print_exc()
        print("\nNot imported (above: why).")
    finally:
        pause()


def share(args):
    import share_areas
    code = 1
    try:
        code = share_areas.main(args)
    except Exception:   # readable before the window closes
        traceback.print_exc()
    finally:
        pause()
    sys.exit(code)


def project_id(args):
    """Earth Engine project ID: asked once at the first start and saved in config.ini
    ([earthengine] project) in the data folder, where the app reads it. An older
    project_id.txt there is moved into config.ini."""
    if "--project" in args or "--fake-obstacles" in args:
        return
    import ee_setup
    ee_setup.ask(first_time_only=True)


def selftest():
    """Every library the app needs, and the city drawing, inside the packaged program."""
    tmp = tempfile.mkdtemp(prefix="uavmap-selftest-")
    os.environ["UAVMAP_DATA"] = tmp
    import importlib
    if getattr(sys, "frozen", False) and not sys.flags.utf8_mode:
        raise SystemExit("selftest: not in UTF-8 mode (uavmap.spec: X utf8=1)")
    for name in ("ee", "googleapiclient.discovery", "shapely", "shapefile", "PIL.Image", "numpy", "serial",
                 "app", "analysis", "ee_setup", "radio_feed", "mission_io", "mission_edit", "feed", "trace_log",
                 "rays", "los_settings", "los_profiles", "areas", "outlines", "ob_files", "share_areas", "fast", "route_file",
                 "session_log", "video_feed", "window_app"):
        importlib.import_module(name)
        print("import", name, "OK")
    import shapefile
    w = shapefile.Writer(os.path.join(tmp, "t"), shapeType=5)
    w.field("altura", "N", decimal=2)
    for i in range(30):
        for j in range(30):
            x, y = -58.41 + i * 0.0005, -34.61 + j * 0.0005
            w.poly([[[x, y], [x + .0003, y], [x + .0003, y + .0003], [x, y + .0003], [x, y]]])
            w.record(20 + i)
    w.close()
    with open(os.path.join(tmp, "t.prj"), "w") as f:
        f.write('GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
                'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')
    import build_city
    build_city.build(os.path.join(tmp, "t.shp"))
    import city
    c = city.City()
    h, _ = c.strip_max([(-58.4101, -34.6099), (-58.3960, -34.6099)], 20)
    import math
    z, lat, lon = 16, -34.603, -58.403   # a tile over the test buildings
    s = math.sin(math.radians(lat))
    tx = int((lon + 180) / 360 * 2 ** z)
    ty = int((0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * 2 ** z)
    png = city.tile_png.__wrapped__(c, z, tx, ty)
    import io
    from PIL import Image
    import numpy as np
    drawn = int((np.asarray(Image.open(io.BytesIO(png)).convert("RGBA").getchannel("A")) > 0).sum())
    assert h > 0 and drawn > 1000, (h, drawn)
    print(f"city data OK: tallest {h} m, tile with {drawn} building pixels")
    # line of sight (0.5): the new ray engine gives the same buildings as shapely and numpy
    import fast
    import rays
    print("fast line of sight:", fast.note())
    if getattr(sys, "frozen", False):
        assert fast.lib(), "the fast library is missing or not for this computer"
    home = {"lat": -34.6125, "lon": -58.4120}
    targets = [(-58.3960 + k * 0.0003, -34.6000 - k * 0.0002) for k in range(20)]
    ref = [c.ray_profile(home, {"lon": x, "lat": y}, 15)[0] for x, y in targets]
    for choice, threads in (("cpu", 1), ("cpu", 4), ("auto", 1)):
        st = {}
        got = rays.profiles(c, home, targets, 15, choice, st, threads=threads)
        for (a, _), b in zip(got, ref):
            assert sorted(np.round(a[2], 2)) == sorted(np.round(b[2], 2)), (choice, "different buildings")
        print(f"rays OK on {st['device']}" + (f" ({st['note']})" if st.get("note") else ""))
    if fast.lib():   # the whole check, both ways: every height the same
        import analysis
        analysis.CITY = c
        c.ground = city.fake_ground(c)
        route = "<mission>" + "".join(
            f'<missionitem no="{n}" action="WAYPOINT" lat="{y}" lon="{x}" alt="60" parameter1="0" parameter2="0" '
            f'parameter3="0" flag="{165 if n == 3 else 0}"/>'
            for n, (x, y) in enumerate(((-58.4095, -34.6095), (-58.3965, -34.6), (-58.4095, -34.597)), 1)) + "</mission>"
        got = []
        for off in ("", "1"):
            os.environ["UAVMAP_NO_FAST"] = off
            analysis.LOS_MEMO.clear()
            # made-up heights where the city data ends: no Earth Engine here
            got.append(analysis.line_of_sight(route, fake=True, home={"lat": -34.6025, "lon": -58.4025}))
        os.environ["UAVMAP_NO_FAST"] = ""
        assert got[0]["prof"] == got[1]["prof"] and got[0]["info"]["local_rays"] > 100, "fast library: other heights"
        print("line of sight the same with the fast library and with numpy:", len(got[0]["rays"]), "rays")
    from paths import APP
    assert (APP / "static" / "index.html").is_file(), "static files missing"
    import adsb_feed
    assert adsb_feed.airport("SABE"), "airports.csv missing"
    print("airport list OK")
    # B350 uses the ICAO database because it has no manual icon override.
    assert adsb_feed.classify_aircraft("B350") == "twin_prop", "ICAO aircraft database missing or invalid"
    print("ICAO aircraft database OK")
    if STANDALONE:
        import subprocess
        import window_app
        found = window_app.program()
        assert found and subprocess.run([str(found), "--version"], timeout=60).returncode == 0, "the window's program"
        print("standalone window OK")
    print("selftest OK")


def standalone(args):
    """uavmap's own window. Already running (either version): app.py only opens a window for it."""
    import app
    sys.argv = ["uavmap", "--window"] + [a for a in args if a != "--window"]
    try:
        app.main()
    except KeyboardInterrupt:
        pass
    except SystemExit as e:
        if e.code:
            message(e.code if isinstance(e.code, str) else
                    "uavmap could not open its window. Is an older uavmap running? Close it and start again.\n"
                    "More: logs\\uavmap.log in the uavmap data folder.")
            sys.exit(1)


def main():
    multiprocessing.freeze_support()   # the map tile workers start this program again
    for stream in (sys.stdout, sys.stderr):   # a Windows console or log file may not print every character
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = sys.argv[1:]
    if args[:1] == ["--selftest"]:
        return selftest()
    if args and not args[0].startswith("-") and not args[0].lower().endswith(DROPPED):
        args = args[1:]   # another file dropped on the icon (a mission...): uavmap starts as if it was not there
    talks = args and (args[0] in ("--sign-in", "--share-areas") or not args[0].startswith("-"))
    if STANDALONE and not talks:   # (its own window: never the browser's, the user's choice)
        return standalone(args)
    console()
    if args[:1] == ["--sign-in"]:
        return sign_in()
    if args[:1] == ["--share-areas"]:
        return share(args[1:])
    if args and args[0].lower().endswith(".zip"):
        import share_areas
        if share_areas.is_export(args[0]):
            return share(["import", args[0]])
    if args and args[0].lower().endswith(DROPPED):
        return build_city(args[0])
    browser = "--no-browser" not in args
    args = [a for a in args if a != "--no-browser"]
    port = int(args[args.index("--port") + 1]) if "--port" in args else PORT
    url = f"http://127.0.0.1:{port}"
    if up(port):   # already running (second click): just show the page
        print("uavmap is already running: opening", url)
        if browser:
            import app_window
            app_window.show(url)
        time.sleep(2)
        return
    project_id(args)
    if browser:
        import app_window   # uavmap installed as an app (the page's button): its window, else the browser

        def open_when_up():
            for _ in range(600):
                if up(port):
                    app_window.fix_shortcuts(url)   # the browser's shortcuts of the app start uavmap.exe
                    app_window.show(url)   # the installed app, else the browser
                    return
                time.sleep(0.5)
        threading.Thread(target=open_when_up, daemon=True).start()
    import app
    sys.argv = ["uavmap"] + args
    try:
        app.main()
    except KeyboardInterrupt:
        pass
    except SystemExit as e:   # wrong options, or the port is taken: readable before the window closes
        if isinstance(e.code, str):
            print(e.code)
    print("\nuavmap has stopped.")
    pause()


if __name__ == "__main__":
    main()
