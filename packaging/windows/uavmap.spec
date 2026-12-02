# PyInstaller spec for uavmap.exe (one folder, console window like the Linux terminal).
# Build from the repository root:  pyinstaller --noconfirm packaging/windows/uavmap.spec
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

ROOT = SPECPATH + "/../.."

a = Analysis(
    [SPECPATH + "/uavmap_win.py"],
    pathex=[ROOT],
    datas=[(ROOT + "/static", "static"), (ROOT + "/airports_iata.csv", ".")] + collect_data_files("ee"),
    hiddenimports=collect_submodules("ee") + ["serial", "serial.tools.list_ports"],
    excludes=["tkinter", "matplotlib", "IPython", "pytest"],
)
# Google's offline API descriptions (110 MB): Earth Engine downloads its own online
# (ee/_cloud_api_utils.py builds with static_discovery=False), so they are not needed.
a.datas = [d for d in a.datas if "discovery_cache" not in d[0].replace("\\", "/")]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="uavmap", console=True,
          icon=SPECPATH + "/uavmap.ico")
coll = COLLECT(exe, a.binaries, a.datas, name="uavmap")
