"""uavmap installed as an app (Chrome or Edge, the page's "Install as app" button): uavmap.exe then opens that app
window instead of a browser tab, and the shortcuts the browser made for the app start uavmap.exe (the app's
window needs the program running; the browser's own shortcut would open it without it).

The page says when it is installed (POST /api/app_installed, from the browser's appinstalled event or when it
runs as the app) and when it is not (the browser offers to install it again). DATA/installed_app.json keeps it:
{"browser": "chrome" | "edge", "id": app id, "exe", "args": what the browser's shortcut ran}.

The app id is Chromium's: the manifest's id as a URL (static/manifest.webmanifest: "/", so the page's origin
and "/"), SHA-256, its first 16 bytes in hexadecimal with 0-f written as a-p (crx_file::id_util::GenerateId).
Windows only; elsewhere uavmap opens the browser as before.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import webbrowser
from pathlib import Path

from paths import DATA, WINDOWS

FILE = DATA / "installed_app.json"
BROWSERS = {"chrome": "chrome.exe", "edge": "msedge.exe"}


def app_id(origin):
    """Chromium's id of the installed app of this origin ("http://127.0.0.1:8766")."""
    digest = hashlib.sha256((origin.rstrip("/") + "/").encode()).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in digest)


def read():
    try:
        info = json.loads(FILE.read_text(encoding="utf-8"))
        return info if isinstance(info, dict) and info.get("id") else None
    except (OSError, ValueError):
        return None


def save(installed, browser, origin):
    """What the page said. Not installed (that browser offers to install it): forget it, uavmap.exe opens the
    browser again."""
    old = read() or {}
    if not installed:   # (another browser that does not have it says nothing about the one that does)
        if old.get("browser", browser) == browser:
            try:
                FILE.unlink()
            except OSError:
                pass
        return None
    info = {"browser": browser if browser in BROWSERS else "chrome", "id": app_id(origin)}
    if old.get("id") == info["id"] and old.get("browser") == info["browser"]:
        info.update({k: old[k] for k in ("exe", "args") if k in old})
    FILE.write_text(json.dumps(info), encoding="utf-8")
    return info


def browser_exe(browser):
    """Windows: where Chrome or Edge is (the App Paths of the registry), or None."""
    try:
        import winreg
    except ImportError:
        return None
    name = BROWSERS.get(browser, "chrome.exe")
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + name) as k:
                path = winreg.QueryValue(k, None)
            if path and Path(path.strip('"')).is_file():
                return path.strip('"')
        except OSError:
            pass
    return None


def command(info=None):
    """The command that opens the installed app's window, or None (not installed, no browser found)."""
    info = info or read()
    if not info or not WINDOWS:
        return None
    if info.get("exe") and Path(info["exe"]).is_file() and f"--app-id={info['id']}" in info.get("args", ""):
        # as Windows splits a command line: spaces part, quotes keep them ("Profile 1")
        return [info["exe"]] + [t.replace('"', '') for t in re.findall(r'(?:[^\s"]|"[^"]*")+', info["args"])]
    exe = browser_exe(info.get("browser"))
    return [exe, f"--app-id={info['id']}"] if exe else None


def show(url):
    """uavmap.exe: the installed app if there is one, else the browser, as before."""
    cmd = command()
    if cmd:
        try:
            subprocess.Popen(cmd, close_fds=True)
            return "app"
        except OSError:
            pass
    webbrowser.open(url)
    return "browser"


# The browser's shortcuts of the app (desktop, Start menu) run it without uavmap: they are turned to uavmap.exe.
# PowerShell, because Windows keeps shortcuts as .lnk files that only its shell (COM) writes. Prints, per shortcut
# changed, what it ran before: exe, then the arguments.
FIX = r"""
$sh = New-Object -ComObject WScript.Shell
foreach ($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
  if (-not $d) { continue }
  Get-ChildItem -LiteralPath $d -Filter *.lnk -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
    $l = $sh.CreateShortcut($_.FullName)
    if ($l.Arguments -like '*--app-id=APPID*') {
      [Console]::Out.WriteLine($l.TargetPath); [Console]::Out.WriteLine($l.Arguments)
      $l.TargetPath = 'EXE'; $l.Arguments = ''; $l.WorkingDirectory = 'DIR'; $l.IconLocation = 'EXE,0'
      $l.Save()
    }
  }
}
"""


def fix_shortcuts(origin, exe=None):
    """Windows, uavmap.exe only: the browser's shortcuts of the app of this origin start uavmap.exe instead (which
    then opens the app). Also finds an app installed from the browser's menu: from then on uavmap.exe opens it.
    What the shortcut ran is kept for command(). Returns how many were changed."""
    exe = exe or (sys.executable if getattr(sys, "frozen", False) and Path(sys.executable).stem.lower() == "uavmap" else None)
    if not (WINDOWS and exe):
        return 0
    aid = app_id(origin)
    script = FIX.replace("APPID", aid).replace("EXE", exe.replace("'", "''")) \
        .replace("DIR", str(Path(exe).parent).replace("'", "''"))
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=60,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    lines = [x.strip() for x in out.splitlines() if x.strip()]
    pairs = list(zip(lines[0::2], lines[1::2]))
    if pairs:
        info = read() or {}
        if info.get("id") != aid:
            info = {"id": aid}
        info["exe"], info["args"] = pairs[0]
        info["browser"] = "edge" if "msedge" in pairs[0][0].lower() else "chrome"
        FILE.write_text(json.dumps(info), encoding="utf-8")
    return len(pairs)


def browser_of(agent):
    """The browser from the page's own word, or from its user agent: edge or chrome."""
    return "edge" if "edg" in str(agent).lower() else "chrome"


if __name__ == "__main__":
    print(read() or "not installed as an app", os.linesep, command())
