#!/usr/bin/env python3
"""Copy downloaded areas, with their building outlines, from one uavmap to another. Linux and Windows, any
direction: the file is the same.

  python3 share_areas.py                     the areas here, and a small menu
  python3 share_areas.py export              all of them, into one file in your Downloads folder
  python3 share_areas.py export FILE         ... into FILE (a folder is fine too)
  python3 share_areas.py export FILE --area "Buenos Aires"     only this one (name, number or id; can be repeated)
  python3 share_areas.py import FILE         add the areas of FILE to this computer
  python3 share_areas.py list [FILE]         what is here, or in FILE

Windows with the uavmap installer (no Python needed): Start menu > uavmap - Share areas, or drop the file on the
uavmap icon to import it. In a terminal: uavmap.exe --share-areas export

Nothing is replaced: an area that is already there stays as it is; it only gets its outlines when it had none.
uavmap can stay open. --data FOLDER: another uavmap data folder than the one found by itself.

This script needs nothing but Python 3.8 or newer: it can be copied to the other computer alone.
"""
import argparse
import ast
import json
import math
import os
import re
import shutil
import sqlite3
import struct
import sys
import time
import zipfile
import zlib
from pathlib import Path

LIST = "uavmap-areas.json"      # the first thing in the file: what is in it
FORMAT = 1
PARTS = (".npz", ".outlines.sqlite")     # an area's files next to its .json (areas.py, outlines.py)
SPARE = 200_000_000             # bytes to leave free on the disk
CHUNK = 1 << 20


class Problem(Exception):
    """Something to say to the person, in plain words."""


# ---------------------------------------------------------------- where uavmap keeps its data
def data_folder(given=None):
    """The uavmap data folder of this computer (as paths.py): the folder that holds areas/."""
    if given:
        folder = Path(given).expanduser()
        if not folder.is_dir():
            raise Problem(f"There is no folder {folder}")
        return folder
    if os.environ.get("UAVMAP_DATA"):
        return Path(os.environ["UAVMAP_DATA"]).expanduser()
    here = Path(__file__).resolve().parent
    installed = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "uavmap"
    if getattr(sys, "frozen", False):              # inside uavmap.exe
        return installed
    if (here / "areas.py").is_file():              # in the app's lib/ (or next to the app, before 0.599)
        return here.parent if here.name == "lib" and (here.parent / "app.py").is_file() else here
    for folder in ([installed] if os.name == "nt" else []) + [Path.home() / "uavmap", Path.home() / "Downloads" / "uavmap"]:
        if (folder / "config.ini").is_file() or (folder / "areas").is_dir():
            return folder
    raise Problem("uavmap was not found on this computer. Start it once, or say where its data is: --data FOLDER")


def areas_in(data):
    """The descriptions (.json) of the areas in a data folder, newest first, as the app lists them."""
    out = []
    for f in (data / "areas").glob("*.json"):
        try:
            m = checked(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError, Problem):
            continue
        if m["id"] == f.stem and f.with_suffix(".npz").is_file():
            out.append(m)
    return sorted(out, key=lambda m: (m["t"], m["created"]), reverse=True)


# ---------------------------------------------------------------- is it what it says
def checked(m):
    """An area's description with every value of the kind the app expects, or Problem: a file from somewhere else
    ends up in the app's page."""
    def number(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

    def numbers(v, n):
        return isinstance(v, list) and len(v) == n and all(map(number, v))
    if not isinstance(m, dict) or not re.fullmatch(r"[0-9a-f]{12}", str(m.get("id"))):
        raise Problem("a description without a proper id")
    box = m.get("bbox")
    if not (numbers(box, 4) and -180 <= box[0] < box[2] <= 180 and -90 <= box[1] < box[3] <= 90
            and numbers(m.get("ob_grid"), 4) and numbers(m.get("g_grid"), 3) and m["ob_grid"][2] > 0 and m["ob_grid"][3] > 0
            and m["g_grid"][2] > 0 and m.get("ground") in ("fabdem", "copernicus")):
        raise Problem("a description that is not complete")
    out = {k: v for k, v in m.items() if re.fullmatch(r"[a-z0-9_]{1,30}", k) and (v is None or isinstance(v, bool) or number(v))}
    name = re.sub(r"[\x00-\x1f\x7f]+", " ", str(m.get("name") or "")).strip()[:60]
    out.update(id=m["id"], name=name or "Area", bbox=box, ob_grid=m["ob_grid"], g_grid=m["g_grid"], ground=m["ground"],
               created=re.sub(r"[^0-9:. -]", "", str(m.get("created") or ""))[:20], t=m["t"] if number(m.get("t")) else 0,
               km2=m["km2"] if number(m.get("km2")) else 0, mb=m["mb"] if number(m.get("mb")) else 0)
    if not number(m.get("outlines")):       # no outlines yet: the app then offers them
        for k in ("outlines", "outlines_mb", "outlines_t"):
            out.pop(k, None)
    return out


def check_heights(file):
    """The .npz holds the two grids, of the kinds the app makes (numpy's format: a header, then plain numbers)."""
    try:
        with zipfile.ZipFile(file) as z:
            obstacles = [("high.npy", ("<i2",), 2), ("base.npy", ("<i4",), 1)] if "high.npy" in z.namelist() else [("ob.npy", ("<i2", "<i4"), 2)]
            for name, kinds, sides in obstacles + [("g.npy", ("<f4",), 2)]:
                with z.open(name) as f:
                    start = f.read(8)
                    if start[:6] != b"\x93NUMPY":
                        raise ValueError(name)
                    size = struct.unpack("<H", f.read(2))[0] if start[6] == 1 else struct.unpack("<I", f.read(4))[0]
                    if size > 10_000:
                        raise ValueError(name)
                    about = ast.literal_eval(f.read(size).decode("latin-1"))
                if about["descr"] not in kinds or about["fortran_order"] or len(about["shape"]) != sides or 0 in about["shape"]:
                    raise ValueError(name)
    except (zipfile.BadZipFile, KeyError, ValueError, SyntaxError, TypeError, IndexError, struct.error, OSError) as e:
        raise Problem("its heights are damaged") from e


def check_outlines(file):
    """The database holds the app's tables and nothing else. Returns how many outlines."""
    try:
        db = sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            for kind, name, sql in db.execute("SELECT type, name, sql FROM sqlite_master").fetchall():
                known = re.fullmatch(r"idx|idx_node|idx_rowid|idx_parent|b|cover|meta|low\w{0,20}", name)
                virtual = re.match(r"\s*create\s+virtual", sql or "", re.I)
                if not (kind == "table" and known and (not virtual or name == "idx" and re.search(r"using\s+rtree\s*\(", sql, re.I))
                        or kind == "index" and name.startswith("sqlite_autoindex_")):
                    raise ValueError(name)
            if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                raise ValueError("damaged")
            have = dict(db.execute("SELECT k, v FROM meta"))
            float(have["cell_deg"]), have["source"]
            db.execute("SELECT minx, maxx, miny, maxy FROM idx LIMIT 1").fetchone()
            db.execute("SELECT id, h, geom FROM b LIMIT 1").fetchone()
            return db.execute("SELECT count(*) FROM b").fetchone()[0]
        finally:
            db.close()
    except (sqlite3.Error, ValueError, KeyError, TypeError) as e:
        raise Problem("its building outlines are damaged") from e


# ---------------------------------------------------------------- export
def copy(src, dst, tell):
    while True:
        some = src.read(CHUNK)
        if not some:
            return
        dst.write(some)
        tell(len(some))


def put(z, file, name, tell):
    """One file of an area into the zip. The app may be drawing from the outlines just now and keep a new map square
    in them: a read transaction holds the file still meanwhile."""
    db = None
    if name.endswith(".sqlite"):
        db = sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True, timeout=30, isolation_level=None)
    try:
        if db:
            db.execute("BEGIN")
            db.execute("SELECT count(*) FROM meta").fetchone()
        info = zipfile.ZipInfo.from_file(file, name, strict_timestamps=False)
        # outlines, and the grids since 0.592: packed for the way
        info.compress_type = zipfile.ZIP_DEFLATED if db or not packed(file) else zipfile.ZIP_STORED
        with open(file, "rb") as src, z.open(info, "w", force_zip64=True) as dst:
            copy(src, dst, tell)
    finally:
        if db:
            db.close()


def packed(file):
    """Are the grids in this .npz packed already (areas downloaded before 0.592)?"""
    with zipfile.ZipFile(file) as z:
        return any(i.compress_type != zipfile.ZIP_STORED for i in z.infolist())


def export(data, target=None, only=()):
    """Write the areas (only: names, numbers in the list or ids; none = all) into one file. Returns its path."""
    have = areas_in(data)
    if not have:
        raise Problem(f"No downloaded areas in {data / 'areas'}")
    chosen = choose(have, only) if only else have
    target = place(target)
    files = {m["id"]: [f for f in (data / "areas" / (m["id"] + part) for part in PARTS) if f.is_file()] for m in chosen}
    total = sum(f.stat().st_size for fs in files.values() for f in fs)
    if shutil.disk_usage(target.parent).free < total + SPARE:
        raise Problem(f"Not enough space in {target.parent}: up to {size(total)} needed")
    half, bar = target.with_name(target.name + ".part"), Bar(total)
    try:
        with zipfile.ZipFile(half, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            about = [m if any(f.name.endswith(".sqlite") for f in files[m["id"]]) or m.get("outlines") == 0 else
                     {k: v for k, v in m.items() if not k.startswith("outlines")} for m in chosen]
            z.writestr(LIST, json.dumps({"format": FORMAT, "areas": about}, indent=1))
            for m in chosen:
                for f in files[m["id"]]:
                    put(z, f, f.name, bar.add)
        bar.end()
        os.replace(half, target)
    except sqlite3.Error as e:
        raise Problem(f"The building outlines could not be read: {e}") from e
    finally:
        if half.exists():
            half.unlink()
    print(f"{len(chosen)} area{'s' if len(chosen) > 1 else ''} in {target} ({size(target.stat().st_size)})")
    for m in about:
        print("  " + line(m))
    print("Copy that file to the other computer (USB stick, network...) and import it there.")
    return target


def place(target):
    """Where the file goes: what was given, a folder, or the Downloads folder."""
    name = time.strftime("uavmap-areas-%Y-%m-%d.zip")
    if target is None:
        down = Path.home() / "Downloads"
        return unused((down if down.is_dir() else Path.home()) / name)
    target = Path(target).expanduser().absolute()
    if target.is_dir():
        return unused(target / name)
    if not target.suffix:
        target = target.with_name(target.name + ".zip")
    if not target.parent.is_dir():
        raise Problem(f"There is no folder {target.parent}")
    return target


def unused(file):
    n, first = 2, file
    while file.exists():
        file = first.with_name(f"{first.stem}-{n}{first.suffix}")
        n += 1
    return file


def choose(have, only):
    """The areas somebody asked for by name, number in the list or id."""
    out = []
    for want in only:
        want = str(want).strip()
        got = [m for m in have if want == m["id"] or want.casefold() == m["name"].casefold()]
        if not got and want.isdigit() and 1 <= int(want) <= len(have):
            got = [have[int(want) - 1]]
        if not got:
            raise Problem(f"There is no area \"{want}\". Here are:\n" + table(have))
        out += [m for m in got if m not in out]
    return out


# ---------------------------------------------------------------- import
def is_export(file):
    """Was this file made by export()? (uavmap.exe: a .zip dropped on the icon can be building data too.)"""
    try:
        with zipfile.ZipFile(file) as z:
            return LIST in z.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


def contents(z):
    """The areas in an exported file."""
    try:
        if z.getinfo(LIST).file_size > 5_000_000:
            raise ValueError("too long")
        about = json.loads(z.read(LIST).decode("utf-8"))
        if about["format"] > FORMAT:
            raise Problem("This file was made by a newer uavmap. Update uavmap here first.")
        listed = list(about["areas"])
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        raise Problem("This is not a file with uavmap areas.") from e
    try:
        return [checked(m) for m in listed]
    except Problem as e:
        raise Problem(f"This is not a file with uavmap areas: {e}.") from e


def opened(file):
    file = Path(file).expanduser()
    if not file.is_file():
        raise Problem(f"There is no file {file}")
    try:
        return zipfile.ZipFile(file)
    except zipfile.BadZipFile as e:
        raise Problem(f"{file.name} is damaged or not complete: copy it again") from e


def bring(data, file):
    """Add the areas of an exported file. Returns how many areas are new or got their outlines."""
    folder, changed, bad = data / "areas", 0, 0
    with opened(file) as z:
        inside, here = set(z.namelist()), {m["id"]: m for m in areas_in(data)}
        todo = []
        for m in contents(z):
            old, shapes = here.get(m["id"]), m["id"] + PARTS[1] in inside
            if old and (old.get("outlines") is not None or not shapes):
                print(f"Already here: {m['name']}")
            elif not old and m["id"] + PARTS[0] not in inside:
                bad += 1
                print(f"Left out: {m['name']}, its heights are not in the file")
            else:
                todo.append((m, old, [PARTS[1]] if old else [p for p in PARTS if m["id"] + p in inside]))
        if todo:
            total = sum(z.getinfo(m["id"] + p).file_size for m, _, parts in todo for p in parts)
            folder.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(folder).free < total + SPARE:
                raise Problem(f"Not enough disk space: {size(total)} needed")
            bar = Bar(total)
            for m, old, parts in todo:
                try:
                    note = add(z, folder, m, old, parts, bar)
                except (Problem, zipfile.BadZipFile, zlib.error, EOFError) as e:
                    bar.end()
                    bad += 1
                    print(f"Left out: {m['name']}, {e if isinstance(e, Problem) else 'damaged in the file: copy the file again'}")
                    continue
                bar.end()
                changed += 1
                print(f"{'Outlines added' if old else 'Added'}: {line(note)}")
    if changed:
        print("Done. Reload the uavmap page if it is open.")
    if bad:
        raise Problem(f"{bad} area{'s were' if bad > 1 else ' was'} not imported, see above.")
    return changed


def add(z, folder, m, old, parts, bar):
    """One area: everything is unpacked and looked at first, the description goes in last (with it the app sees it)."""
    made, note = [], dict(old or m)
    try:
        for part in parts:
            tmp = folder / f"{m['id']}{part}.import.tmp"
            made.append((tmp, folder / (m["id"] + part)))
            with z.open(m["id"] + part) as src, open(tmp, "wb") as dst:
                copy(src, dst, bar.add)
                dst.flush()
                os.fsync(dst.fileno())       # before its description: a power cut must not leave an area of zeros
            if part == PARTS[0]:
                check_heights(tmp)
            else:
                note.update(outlines=check_outlines(tmp), outlines_mb=round(tmp.stat().st_size / 1e6, 1), outlines_t=time.time())
        if PARTS[1] not in parts and note.get("outlines"):   # said to have them, but they are not in the file
            for k in ("outlines", "outlines_mb", "outlines_t"):
                note.pop(k, None)
        about = folder / f"{m['id']}.json.import.tmp"
        made.append((about, folder / f"{m['id']}.json"))
        about.write_text(json.dumps(note), encoding="utf-8")
        for tmp, final in made:
            swap(tmp, final)
        return note
    finally:
        for tmp, _ in made:
            if tmp.exists():
                tmp.unlink()


def swap(tmp, final):
    """Windows refuses while the app is reading the old one: tried again for 3 s."""
    for attempt in range(30):
        try:
            os.replace(tmp, final)
            return
        except PermissionError:
            if attempt == 29:
                raise Problem(f"{final.name} is in use: close uavmap and import again") from None
            time.sleep(0.1)


# ---------------------------------------------------------------- on the screen
def size(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{max(n / 1e6, 0.1):.0f} MB" if n >= 1e6 else f"{max(n / 1e6, 0.1):.1f} MB"


def line(m):
    shapes = f"{m['outlines']:,} outlines" if m.get("outlines") else "no outlines"
    return f"{m['name']}: {m['km2']:g} km², {shapes}, {m['ground']} ground, downloaded {m['created']}"


def table(have):
    return "\n".join(f"  {i}. {line(m)}" for i, m in enumerate(have, 1)) or "  none"


class Bar:
    """How far it is, on one line of a terminal."""

    def __init__(self, total):
        self.total, self.done, self.last, self.shown = max(total, 1), 0, 0.0, False
        self.on = bool(sys.stdout and sys.stdout.isatty())

    def add(self, n):
        self.done += n
        if self.on and time.monotonic() - self.last > 0.2:
            self.last, self.shown = time.monotonic(), True
            print(f"\r  {min(100, 100 * self.done // self.total)} %  ", end="", flush=True)

    def end(self):
        if self.shown:
            print("\r         \r", end="", flush=True)
            self.shown = False


def menu(data):
    """Started without anything else (a double click, the Start menu)."""
    have = areas_in(data)
    print(f"Downloaded areas of uavmap in {data}:\n{table(have)}\n")
    print("  E = export: write them into one file, for another computer\n  I = import: add the areas of such a file here\n"
          "  Enter = close")
    what = input("> ").strip().lower()
    if what[:1] == "e":
        only = input("Which ones? Numbers, like 1,3 (Enter = all): ").replace(",", " ").split() if len(have) > 1 else []
        export(data, None, only)
    elif what[:1] == "i":
        file = input("Drag the file onto this window (or type where it is), then Enter: ").strip()
        bring(data, dropped(file))


def dropped(text):
    """A file dragged onto a terminal: in quotes, on Linux also with \\ before a space."""
    text = text.strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    return text if os.name == "nt" else re.sub(r"\\(.)", r"\1", text)


def main(args=None):
    for stream in (sys.stdout, sys.stderr):   # a Windows console may not know every character
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    p = argparse.ArgumentParser(prog="share_areas.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", nargs="?", choices=["export", "import", "list"])
    p.add_argument("file", nargs="?")
    p.add_argument("--area", action="append", default=[], help="export only this area (name, number in the list or id)")
    p.add_argument("--data", help="the uavmap data folder, when it is not found by itself")
    a = p.parse_args(args)
    try:
        if a.what == "list" and a.file:
            with opened(a.file) as z:
                print(table(contents(z)))
            return 0
        data = data_folder(a.data)
        if a.what == "export":
            export(data, a.file, a.area)
        elif a.what == "import":
            if not a.file:
                raise Problem("Which file? share_areas.py import FILE")
            bring(data, a.file)
        elif a.what == "list" or not (sys.stdin and sys.stdin.isatty()):
            print(f"{data / 'areas'}\n{table(areas_in(data))}")
        else:
            menu(data)
        return 0
    except Problem as e:
        print(e)
    except (EOFError, KeyboardInterrupt):
        print("\nStopped.")
    except OSError as e:
        print(f"Not done: {e}")
    return 1


if __name__ == "__main__":
    alone = os.name == "nt" and len(sys.argv) == 1   # a double click: the window would close with the last line
    code = main()
    if alone and sys.stdin and sys.stdin.isatty():
        input("\nPress Enter to close this window.")
    sys.exit(code)
