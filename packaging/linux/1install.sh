#!/bin/sh
# Installs everything uavmap needs on Linux Mint / Ubuntu, then adds the desktop and
# menu icons. From nothing, with internet, paste this in a terminal:
#
#   wget -qO- https://raw.githubusercontent.com/Gorrex666/uavmap/main/packaging/linux/1install.sh | sh
#
# It downloads the app into ~/uavmap (UAVMAP_DIR=... for another folder) and installs it.
# The same line again updates it. Inside an app folder (release .tar.gz, field notebook):
#   sh packaging/linux/1install.sh               (offers to download the Buenos Aires building data)
#   sh packaging/linux/1install.sh buildings.zip (building data from a file: .zip, .shp, .geojson)
# Building data can also be changed later in the page: Building data > Import file.
set -e
step() { echo; echo "== $*"; }
DIR="$(cd "$(dirname "$0")/../.." 2>/dev/null && pwd)"   # the app folder (this file is in packaging/linux)
if [ -n "$1" ]; then   # a building data file: by its full path, so it is still found after the cd below
    [ -f "$1" ] || { echo "$1: there is no such file (building data: .zip, .shp or .geojson)"; exit 1; }
    f="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
    shift
    set -- "$f" "$@"
fi

# ---- run from the internet (wget ... | sh): get the app first, then install it
if [ ! -f "$0" ] || [ ! -f "$DIR/app.py" ]; then   # piped: $0 is just "sh"
    DEST="${UAVMAP_DIR:-$HOME/uavmap}"
    REPO="${UAVMAP_REPO:-https://github.com/Gorrex666/uavmap.git}"
    BRANCH="${UAVMAP_BRANCH:-main}"
    if [ -z "$SKIP_APT" ]; then
        step "System packages (asks for your password)"
        sudo apt-get update
        sudo apt-get install -y git python3 python3-venv xdg-utils zenity
    fi
    if [ -d "$DEST/.git" ]; then
        step "Updating the app in $DEST"
        if [ -n "$(git -C "$DEST" status --porcelain --untracked-files=no)" ]; then
            git -C "$DEST" stash push -q -m "own changes, before the update of $(date +%F)"
            echo "Your own changes to the program files were put aside."
            echo "To get them back: cd $DEST && git stash pop"
        fi
        git -C "$DEST" fetch -q origin "$BRANCH" && git -C "$DEST" checkout -q "$BRANCH" \
            && git -C "$DEST" merge -q --ff-only "origin/$BRANCH" \
            || { echo "Could not update $DEST (see above). Nothing else was changed."; exit 1; }
    elif [ -e "$DEST" ]; then
        echo "$DEST already exists and is not a uavmap download from GitHub."
        echo "Rename it, or install somewhere else: ... | UAVMAP_DIR=~/uavmap2 sh"
        exit 1
    else
        step "Downloading the app into $DEST"
        git clone -q -b "$BRANCH" "$REPO" "$DEST"
    fi
    export SKIP_APT=1   # done above: one password question, not two
    if (exec </dev/tty) 2>/dev/null; then   # piped: let the questions read the keyboard
        exec sh "$DEST/packaging/linux/1install.sh" "$@" </dev/tty
    fi
    exec sh "$DEST/packaging/linux/1install.sh" "$@"
fi

cd "$DIR"
step "1/7 System packages (asks for your password)"
if [ -z "$SKIP_APT" ]; then
    sudo apt-get update
    sudo apt-get install -y python3 python3-venv xdg-utils zenity   # zenity: the standalone version's file window
else
    echo "Done."
fi
if [ -z "$SKIP_DIALOUT" ] && ! id -nG "$USER" | grep -qw dialout; then
    # the radio over USB is a serial port: only the dialout group may open it
    sudo usermod -aG dialout "$USER" && NEW_DIALOUT=1
fi

step "2/7 Python environment in $DIR/.venv"
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
# NumPy 2.4 and newer need SSE4.2 and POPCNT (processors from about 2009 on). Older ones
# (Core 2, Athlon 64 X2...) get NumPy 2.3,.
case "$(uname -m)" in x86_64|amd64|i?86)
    if [ "$UAVMAP_LEGACY_CPU" = 1 ] || { [ -r /proc/cpuinfo ] && ! { grep -qw sse4_2 /proc/cpuinfo && grep -qw popcnt /proc/cpuinfo; }; }; then
        echo "numpy<2.4" > .venv/old-cpu-constraints.txt
        export PIP_CONSTRAINT="$(pwd)/.venv/old-cpu-constraints.txt"
        echo "Older processor (no SSE4.2): NumPy 2.3 is used (newer NumPy needs a 2009+ processor)."
    fi ;;
esac
.venv/bin/python -m pip install earthengine-api shapely pyshp pillow numpy

step "3/7 Building data"
if [ -n "$1" ] && [ -f "$1" ]; then
    .venv/bin/python lib/build_city.py "$1"
elif [ -f city_buildings.sqlite ]; then
    echo "Already here."
elif [ -z "$SKIP_CITY" ] && [ -t 0 ]; then
    printf "Download the Buenos Aires building data now (a few minutes)? [Y/n] "
    read answer
    case "$answer" in
        n|N) echo "Skipped: Open Buildings is used."
             echo "Later: download tejido.zip (manuals/BUILDING_DATA.md), then Building data > Import file in the page." ;;
        *) .venv/bin/python lib/build_city.py --download-ba || { echo "Not downloaded. Try again: sh packaging/linux/1install.sh"
             echo "Later: download tejido.zip (manuals/BUILDING_DATA.md), then Building data > Import file in the page."; } ;;
    esac
else
    echo "None: Open Buildings is used."
    echo "Later: download tejido.zip (manuals/BUILDING_DATA.md), then Building data > Import file in the page."
fi

step "4/7 Checks"
.venv/bin/python -c "import ee, shapely, shapefile, PIL, numpy; print('Python libraries: OK')"
# the line of sight in C: ready for 64-bit PCs; on others it is compiled here if there is a compiler
.venv/bin/python lib/fast.py || { command -v cc >/dev/null && .venv/bin/python lib/fast.py build; } || echo "That is fine, only slower."
.venv/bin/python lib/window_app.py || true   # the standalone version: ready for 64-bit PCs
if [ -n "$NEW_DIALOUT" ]; then echo "Radio over USB: allowed now. Log out and in once (or restart the PC) before using it."
elif id -nG "$USER" | grep -qw dialout; then echo "Radio over USB (serial port access): OK"
else echo "For telemetry from the radio over USB run once: sudo usermod -aG dialout $USER   (then log out and in)"; fi
[ -f city_ground_fabdem.npz ] && echo "Ground heights: OK" || echo "Ground heights: downloaded at the first start with internet."
# a saved route check: <stem>.check (0.587), <stem>.json before (not .los.json, .meta.json: app.py check_files())
[ -d missions ] && echo "Saved missions: $(ls missions | grep -e '\.check$' -e '\.json$' | grep -v -e '\.los\.json$' -e '\.meta\.json$' | wc -l) (usable offline)" || echo "Saved missions: none yet"

step "5/7 Shortcuts"
sh packaging/linux/install_launcher.sh

step "6/7 FPV video (optional)"
# a Realtek USB Wi-Fi card as the receiver of the drone's analog video: 2video_setup.sh, also on its own
VIDEO=packaging/linux/2video_setup.sh
sh $VIDEO update || echo "kp_live could not be built again (the video at 5 MS/s needs it). Try: sh $VIDEO"
if sh $VIDEO ready; then echo "Ready. (Check it: sh $VIDEO check)"
elif [ -z "$SKIP_VIDEO" ] && [ -t 0 ]; then
    echo "A TP-Link Archer T4U v3, T3U or T3U Plus (or another card with the RTL8812BU chip) can receive the"
    echo "drone's analog 5.8 GHz video. The card then stops working for Wi-Fi. It takes 1 to 10 minutes."
    if sh $VIDEO plugged; then printf "Such a card is plugged in. Set it up for video now? [Y/n] "; default=y
    else printf "Set up this computer for such a card now? [y/N] "; default=n; fi
    read answer || answer=
    case "${answer:-$default}" in
        y|Y|s|S) sh $VIDEO || echo "Not finished. Try again at any time: sh $VIDEO" ;;
        *) echo "Skipped. Later: sh $VIDEO" ;;
    esac
else echo "Skipped. Later: sh $VIDEO"; fi

step "7/7 Earth Engine (needed only to analyze NEW missions)"
# config.ini now, not at the first start: the project ID goes there, also when skipped below
.venv/bin/python -c "import sys; sys.path.insert(0, 'lib'); import radio_feed; radio_feed.config()" || true
# Each user needs their own Google Cloud project registered for Earth Engine:
# see manuals/EARTH_ENGINE.md. The project ID is saved in config.ini ([earthengine] project).
if [ -n "$SKIP_EE" ]; then echo "Skipped."
else
    set +e   # a failed check must not stop the install
    .venv/bin/python lib/ee_setup.py --ask --no-check
    if .venv/bin/python -c "import sys; sys.path.insert(0, 'lib'); import ee_setup; sys.exit(0 if ee_setup.project()[0] else 1)"; then
        .venv/bin/python lib/ee_setup.py; rc=$?
        if [ $rc -eq 3 ]; then
            printf "Sign in to Earth Engine now in the browser? [Y/n] "
            read answer
            case "$answer" in
                n|N) ;;
                *) .venv/bin/earthengine authenticate && { .venv/bin/python lib/ee_setup.py; rc=$?; } ;;
            esac
        elif [ $rc -eq 4 ]; then
            printf "Sign in again, maybe with another Google account? [y/N] "
            read answer
            case "$answer" in
                y|Y|s|S) .venv/bin/earthengine authenticate --force && { .venv/bin/python lib/ee_setup.py; rc=$?; } ;;
            esac
        fi
        if [ $rc -ne 0 ]; then
            echo "Earth Engine is not ready yet (see above). Saved missions still work."
            echo "Fix it, then check again: cd $DIR && .venv/bin/python lib/ee_setup.py"
        fi
    else
        echo "No project ID: new missions can't be analyzed until you set one."
        echo "Later: put it in $DIR/config.ini, [earthengine] project = YOUR-PROJECT-ID"
    fi
    set -e
fi

echo
echo "Installed in $DIR. Start it with an icon on the desktop or in the menu:"
echo "  uavmap             in the browser: plan and check missions, and fly"
[ -f start_window.sh ] && echo "  uavmap standalone  its own window, lighter: for flying"
echo "Settings, and your Earth Engine project ID: $DIR/config.ini"
