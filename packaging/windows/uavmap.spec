# PyInstaller spec for uavmap.exe (one folder, console window like the Linux terminal).
# Build from the repository root:  pyinstaller --noconfirm packaging/windows/uavmap.spec
import glob

from PyInstaller.utils.hooks import collect_submodules, collect_data_files

ROOT = SPECPATH + "/../.."
# PyOpenCL (line of sight on a graphics card, optional): packaged when it is installed
try:
    import pyopencl  # noqa: F401
    OPENCL = collect_submodules("pyopencl")
    OPENCL_DATA = collect_data_files("pyopencl")
except ImportError:
    OPENCL, OPENCL_DATA = [], []

# The line of sight in C (fast.py build, before this): without it the app would only be slower,
# so a missing one is an error here
FAST = glob.glob(ROOT + "/native/fast-windows-*bit.dll")
assert len(FAST) == 1, f"python fast.py build first: {FAST}"

a = Analysis(
    [SPECPATH + "/uavmap_win.py"],
    pathex=[ROOT],
    binaries=[(FAST[0], "native")],
    datas=[
        (ROOT + "/static", "static"),
        (ROOT + "/airports.csv", "."),
        (ROOT + "/icao_aircraft.json", "."),
        (ROOT + "/demo", "demo"),
        (ROOT + "/native/fast.c", "native"),   # fast.py checks that the library was made from it
    ] + collect_data_files("ee") + OPENCL_DATA,
    hiddenimports=collect_submodules("ee") + ["serial", "serial.tools.list_ports"] + OPENCL,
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
coll = COLLECT(exe, a.binaries, a.datas, name="uavmap")
