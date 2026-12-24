#!/usr/bin/env python3
"""Builds the standalone window: SDL2 (downloaded, checked) and the sources here, into one program without
libraries of its own.

  python3 native/window/build.py                                      # for this computer
  python3 native/window/build.py linux-x86_64 windows-64bit windows-32bit

- For another system than this one, and for the program in the repository (it must run on old Linux systems too):
  Zig, a C compiler that knows them all:  pip install ziglang==0.17.1
- Without Zig: the C compiler of this computer (cc). Linux needs cmake and the headers of X11:
  sudo apt install cmake gcc libx11-dev libxext-dev libxcursor-dev libxi-dev libxrandr-dev libxfixes-dev libxss-dev
- The program carries a sum of its sources (window_app.stamp()): uavmap does not start one made from others. After
  every change here: build linux-x86_64 again and commit native/uavmap-window-linux-x86_64. Windows: release.yml.
"""
import argparse
import concurrent.futures
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "lib"))
import window_app  # noqa: E402

SDL = "2.32.10"
SDL_URL = f"https://github.com/libsdl-org/SDL/releases/download/release-{SDL}/SDL2-{SDL}.tar.gz"
SDL_SHA = "5f5993c530f084535c65a6879e9b26ad441169b3e25d789d83287040a9ca5165"
# name: (Zig's name of the system, processor, program). The processors of 2006: SSE2, nothing newer
TARGETS = {
    "linux-x86_64": ("x86_64-linux-gnu.2.17", "x86_64", "uavmap-window-linux-x86_64"),
    "windows-64bit": ("x86_64-windows-gnu", "x86_64", "uavmap-window-64bit.exe"),
    "windows-32bit": ("x86-windows-gnu", "pentium4", "uavmap-window-32bit.exe"),
}
OFF = ("SHARED TEST STATIC_PIC AUDIO JOYSTICK HAPTIC HIDAPI SENSOR POWER RENDER LOCALE MISC FILE OPENGL OPENGLES VULKAN WAYLAND "
       "KMSDRM DBUS IBUS LIBUDEV OFFSCREEN DIRECTX RPATH XINPUT WASAPI DISKAUDIO DUMMYAUDIO LIBICONV SYSTEM_ICONV").split()
WINDOWS_LIBS = "gdi32 user32 imm32 ole32 oleaut32 setupapi version winmm shell32 advapi32 ws2_32 comdlg32".split()


def run(cmd, **more):
    r = subprocess.run([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", **more)
    if r.returncode:
        sys.exit(f"{' '.join(str(c) for c in cmd[:6])} ...\n{r.stdout[-6000:]}")
    return r.stdout


def zig():
    """How Zig is started, or None."""
    try:
        import ziglang
        return [str(Path(ziglang.__file__).parent / ("zig.exe" if os.name == "nt" else "zig"))]
    except ImportError:
        return [shutil.which("zig")] if shutil.which("zig") else None


def sources(work):
    folder = work / f"SDL2-{SDL}"
    if folder.is_dir():
        return folder
    pack = work / f"SDL2-{SDL}.tar.gz"
    if not pack.is_file() or hashlib.sha256(pack.read_bytes()).hexdigest() != SDL_SHA:
        print("Downloading", SDL_URL)
        with urllib.request.urlopen(SDL_URL, timeout=120) as r:
            pack.write_bytes(r.read())
    if hashlib.sha256(pack.read_bytes()).hexdigest() != SDL_SHA:
        pack.unlink()
        sys.exit("The SDL2 download is not the file it should be")
    new = work / "unpacking"
    shutil.rmtree(new, ignore_errors=True)
    with tarfile.open(pack) as t:
        t.extractall(new, filter="data") if hasattr(tarfile, "data_filter") else t.extractall(new)
    (new / f"SDL2-{SDL}").rename(folder)
    new.rmdir()
    return folder


def compiler(work, target):
    """The compiler as cmake wants it, one program without words behind it -> (cc, ar, ranlib, flags)."""
    z = zig()
    if target is None or z is None:
        return os.environ.get("CC", "cc"), None, None, []
    name, cpu, _ = TARGETS[target]
    tools = []
    for tool, words in (("cc", f"cc -target {name} -mcpu={cpu}"), ("ar", "ar"), ("ranlib", "ranlib")):
        f = work / f"{target}-{tool}"
        f.write_text(f'#!/bin/sh\nexec "{z[0]}" {words} "$@"\n')
        f.chmod(0o755)
        tools.append(f)
    flags = ["-fno-sanitize=undefined"]
    if target.startswith("linux"):   # X11's headers from this computer, nothing else of it
        x = work / "x11"
        x.mkdir(exist_ok=True)
        if not (x / "X11").exists():
            (x / "X11").symlink_to("/usr/include/X11")
        flags += ["-isystem", str(x)]
    return *tools, flags


def sdl(work, target, cc, ar, ranlib, flags):
    """SDL2 as a library to link in -> (library, its include folders)."""
    # a folder per version and way of building: one made with other settings is not taken for this one
    made = hashlib.sha1(repr((OFF, cc, ar, flags)).encode()).hexdigest()[:8]
    src, out = sources(work), work / f"sdl-{target or 'here'}-{SDL}-{made}"
    lib = out / "libSDL2.a"
    if not lib.is_file():
        print("Building SDL2")
        more = [f"-DCMAKE_C_COMPILER={cc}", f"-DCMAKE_C_FLAGS={' '.join(flags)}"]
        if ar:
            more += [f"-DCMAKE_AR={ar}", f"-DCMAKE_RANLIB={ranlib}"]
            more += ["-DCMAKE_SYSTEM_NAME=Windows"] if "windows" in target else ["-DCMAKE_LIBRARY_ARCHITECTURE=x86_64-linux-gnu"]
        run(["cmake", "-S", src, "-B", out, "-DCMAKE_BUILD_TYPE=Release", "-DSDL_STATIC=ON", *[f"-DSDL_{o}=OFF" for o in OFF], *more])
        config = (out / "include-config-release" / "SDL2" / "SDL_config.h").read_text()
        wanted = ["SDL_VIDEO_DRIVER_WINDOWS 1"] if target and "windows" in target else [
            "SDL_VIDEO_DRIVER_X11 1", "SDL_VIDEO_DRIVER_X11_DYNAMIC ", "SDL_VIDEO_DRIVER_X11_XCURSOR 1", "SDL_VIDEO_DRIVER_X11_XRANDR 1"]
        for w in wanted if (target or sys.platform.startswith("linux")) else []:
            if f"#define {w}" not in config:
                shutil.rmtree(out)
                sys.exit(f"SDL2 was set up without {w.strip()}: the X11 headers are missing (see the top of this file)")
        run(["cmake", "--build", out, "--parallel", os.cpu_count() or 2])
    return lib, [out / "include-config-release", out / "include-config-release" / "SDL2", src / "include"]


def build(target, work, to):
    mark = window_app.stamp()
    cc, ar, ranlib, flags = compiler(work, target)
    windows = "windows" in target if target else os.name == "nt"
    lib, include = sdl(work, target, cc, ar, ranlib, flags)
    objects = work / f"objects-{target or 'here'}"
    shutil.rmtree(objects, ignore_errors=True)
    objects.mkdir()
    options = ["-std=gnu11", "-O2", "-DNDEBUG", "-ffunction-sections", "-fdata-sections", "-DPLUTOVG_BUILD_STATIC", "-DPLUTOVG_BUILD", "-DSDL_MAIN_HANDLED",
               f'-DFONTS="{(HERE / "fonts").as_posix()}"', f'-DSTAMP="built-from-{mark}"', "-I", HERE / "plutovg", "-I", HERE,
               *[w for i in include for w in ("-I", i)], *flags]
    if target is None and platform.machine() in ("i686", "i386"):
        options.append("-msse2")
    files = [*sorted(HERE.glob("*.c")), *sorted((HERE / "plutovg").glob("*.c"))]
    print(f"Building {len(files)} files")
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 2) as pool:
        list(pool.map(lambda f: run([cc, *options, "-c", f, "-o", objects / (f.stem + ".o")]), files))
    libs = [f"-l{x}" for x in WINDOWS_LIBS] + ["-Wl,--subsystem,windows", "-static"] if windows else ["-lm", "-ldl", "-lpthread"]
    tmp = to.with_name(to.name + ".new")
    run([cc, "-o", tmp, *sorted(objects.glob("*.o")), lib, *libs, "-Wl,--gc-sections", "-s"])
    if windows:
        tmp.with_suffix(".pdb").unlink(missing_ok=True)
    tmp.chmod(0o755)
    tmp.replace(to)
    print(f"{to}: {to.stat().st_size / 1e6:.1f} MB")
    if mark.encode() not in to.read_bytes():
        sys.exit("the program does not carry the sum of its sources")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("target", nargs="*", choices=[*TARGETS, []], help="default: this computer")
    p.add_argument("--work", type=Path, default=Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "uavmap-window",
                   help="where SDL2 is kept between builds")
    a = p.parse_args()
    a.work.mkdir(parents=True, exist_ok=True)
    here = f"linux-{platform.machine()}" if sys.platform.startswith("linux") else None
    for target in a.target or [here if here in TARGETS and zig() else None]:
        if target and zig() is None:
            sys.exit(f"{target}: pip install ziglang==0.17.1 first (see the top of this file)")
        name = TARGETS[target][2] if target else f"uavmap-window-{platform.architecture()[0]}.exe" if os.name == "nt" else f"uavmap-window-{sys.platform}-{platform.machine()}"
        build(target, a.work, window_app.FOLDER / name)


if __name__ == "__main__":
    main()
