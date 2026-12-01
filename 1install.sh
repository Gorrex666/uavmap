#!/bin/sh
# Installs everything uavmap needs on a Linux Mint / Ubuntu notebook,
# then adds the desktop and menu shortcuts. Run once, with internet:
#   sh 1install.sh                   (offers to download the Buenos Aires building data)
#   sh 1install.sh buildings.zip     (building data from a file: .zip, .shp, .geojson)
# Building data can also be added or changed later in the page: Building data.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
step() { echo; echo "== $*"; }

step "1/6 System packages (asks for your password)"
if [ -z "$SKIP_APT" ]; then
    sudo apt-get update
    sudo apt-get install -y python3 python3-venv xdg-utils
fi

step "2/6 Python environment in $DIR/.venv"
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install earthengine-api shapely pyshp pillow numpy

step "3/6 Building data"
if [ -n "$1" ] && [ -f "$1" ]; then
    .venv/bin/python build_city.py "$1"
elif [ -f city_buildings.sqlite ]; then
    echo "Already here."
elif [ -z "$SKIP_CITY" ] && [ -t 0 ]; then
    printf "Download the Buenos Aires building data now (a few minutes)? [Y/n] "
    read answer
    case "$answer" in
        n|N) echo "Skipped: Open Buildings is used. Later: Building data in the page." ;;
        *) .venv/bin/python build_city.py --download-ba || echo "Not downloaded: try again later with Building data in the page." ;;
    esac
else
    echo "None: Open Buildings is used. Add it later with Building data in the page."
fi

step "4/6 Checks"
.venv/bin/python -c "import ee, shapely, shapefile, PIL, numpy; print('Python libraries: OK')"
if id -nG "$USER" | grep -qw dialout; then echo "Radio over USB (serial port access): OK"
else echo "For telemetry from the radio over USB run once: sudo usermod -aG dialout $USER   (then log out and in)"; fi
[ -f city_ground_fabdem.npz ] && echo "Ground heights: OK" || echo "Ground heights: downloaded at the first start with internet."
[ -d missions ] && echo "Saved missions: $(ls missions | grep -vc los) (usable offline)" || echo "Saved missions: none yet"

step "5/6 Shortcuts"
sh install_launcher.sh

step "6/6 Earth Engine sign-in (needed only to analyze NEW missions)"
if [ -n "$SKIP_EE" ]; then echo "Skipped."
else
    printf "Sign in to Earth Engine now in the browser? [y/N] "
    read answer
    case "$answer" in
        y|Y|s|S) .venv/bin/earthengine authenticate ;;
        *) echo "Skipped. Later: cd $DIR && .venv/bin/earthengine authenticate" ;;
    esac
fi

echo
echo "Installed. Start it with the 'uavmap' icon on the desktop or in the menu."
