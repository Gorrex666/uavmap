# PyInstaller spec for uavmap.exe (the browser version: a console window like the Linux terminal) and
# uavmap-standalone.exe (its own window, no console), in one folder: they share everything but the window's program.
# uavmap.iss makes one installer of them.
# Build from the repository root:  pyinstaller --noconfirm packaging/windows/uavmap.spec
import glob
import sys

from PyInstaller.utils.hooks import collect_submodules, collect_data_files

ROOT = SPECPATH + "/../.."
# The line of sight in C (lib/fast.py build, before this): without it the app would only be slower,
# so a missing one is an error here
FAST = glob.glob(ROOT + "/native/fast-windows-*bit.dll")
assert len(FAST) == 1, f"python lib/fast.py build first: {FAST}"
# The standalone version's window (native/window/build.py makes it, on Linux): the one for these bits
WINDOW = f"{ROOT}/native/uavmap-window-{64 if sys.maxsize > 1 << 32 else 32}bit.exe"
assert glob.glob(WINDOW), f"{WINDOW} is missing: native/window/build.py"
# kp_live for the FPV video (Kepyur, GPL-2.0: its source link, patches and licences go with it)
KP = SPECPATH + "/kepyur"
for f in ("kp_live-avx2.exe", "kp_live.exe", "README.txt", "COPYING.kepyur.txt", "COPYING.libusb.txt",
          "kepyur-windows.patch", "libusb-raw-io.patch"):
    assert glob.glob(KP + "/" + f), f"packaging/windows/kepyur/{f} is missing"

a = Analysis(
    [SPECPATH + "/uavmap_win.py"],
    pathex=[ROOT, ROOT + "/lib"],
    binaries=[(FAST[0], "native")],
    datas=[
        (ROOT + "/static", "static"),
        (ROOT + "/lib/airports.csv", "lib"),
        (ROOT + "/lib/icao_aircraft.json", "lib"),
        (ROOT + "/demo", "demo"),
        (KP, "kepyur"),   # video_feed.BUNDLED
        (WINDOW, "native"),   # window_app.program()
        (ROOT + "/native/window/README.txt", "licences/window"),   # the licences of what it is made with
        (ROOT + "/native/window/plutovg/LICENSE", "licences/window/plutovg"),
        (ROOT + "/native/window/plutovg/FTL.TXT", "licences/window/plutovg"),
        (ROOT + "/native/window/fonts/LICENSE.txt", "licences/window/fonts"),
        (ROOT + "/native/fast.c", "native"),   # lib/fast.py checks that the library was made from it
    ] + collect_data_files("ee"),
    hiddenimports=collect_submodules("ee") + ["serial", "serial.tools.list_ports"],
    excludes=["tkinter", "matplotlib", "IPython", "pytest"],
)
# Google's offline API descriptions (110 MB): Earth Engine downloads its own online
# (ee/_cloud_api_utils.py builds with static_discovery=False), so they are not needed.
a.datas = [d for d in a.datas if "discovery_cache" not in d[0].replace("\\", "/")]
pyz = PYZ(a.pure)
# UTF-8 mode, as on Linux: text files (config.ini written as UTF-8 by the page's editor, mission
# text) are read and written as UTF-8, not in the Windows code page (cp1252)
exe = EXE(pyz, a.scripts, [("X utf8=1", None, "OPTION")], exclude_binaries=True, name="uavmap", console=True,
          icon=SPECPATH + "/uavmap.ico")
window = EXE(pyz, a.scripts, [("X utf8=1", None, "OPTION")], exclude_binaries=True, name="uavmap-standalone", console=False,
             icon=SPECPATH + "/uavmap-window.ico")
coll = COLLECT(exe, window, a.binaries, a.datas, name="uavmap")
