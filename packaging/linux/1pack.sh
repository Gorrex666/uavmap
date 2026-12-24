#!/bin/sh
# Run on the PC where the app already works. Packs the app WITH its built data
# (city buildings, ground heights, drawn map tiles, analyzed missions, config.ini with
# your Earth Engine project ID) into
#   ~/uavmap_field.tar.gz
# Copy that file to the field notebook (USB stick) and follow manuals/FIELD_INSTALL.txt.
set -e
DIR="$(cd "$(dirname "$0")/../.." && pwd)"   # the app folder (this file is in packaging/linux)
NAME="$(basename "$DIR")"
OUT="$HOME/uavmap_field.tar.gz"
# uavmap writes its databases and missions while it runs: a copy made then can be half old, half new
if python3 -c "import socket; socket.create_connection(('127.0.0.1', 8766), 1).close()" 2>/dev/null; then
    echo "uavmap is running. Close it first (its window, or Ctrl+C in its terminal), then pack again."
    exit 1
fi
[ -f "$DIR/city_buildings.sqlite" ] || echo "Note: no building data here: the notebook uses Open Buildings (or Import file in the page)."
[ -f "$DIR/city_ground_fabdem.npz" ] || echo "Note: no ground heights yet: start the app once with internet before packing, or the notebook downloads them."
[ -d "$DIR/missions" ] || echo "Note: no analyzed missions yet: Analyze the ones you will fly before packing (they then work offline)."
if [ -f "$DIR/.venv/bin/python" ] && ! (cd "$DIR" && .venv/bin/python -c "import sys; sys.path.insert(0, 'lib'); import ee_setup; ee_setup.move_old_file(); sys.exit(0 if ee_setup.from_config() else 1)") 2>/dev/null; then
    echo "Note: no Earth Engine project ID in config.ini: the notebook can't analyze NEW missions until you set it there."
fi
echo "Packing $DIR -> $OUT (a few hundred MB, takes a minute)…"
# left out: the Python environment and the icons' scripts (1install.sh makes them on the notebook),
# uploads and downloads, Google's outline files (hundreds of MB, used once), backups, half-written files, logs
rm -f "$OUT.part"
tar -czf "$OUT.part" -C "$(dirname "$DIR")" \
    --exclude="$NAME/.venv" --exclude='__pycache__' --exclude='*.tmp' --exclude='*.part' \
    --exclude="$NAME/imports" --exclude="$NAME/downloads" --exclude="$NAME/areas/google" --exclude="$NAME/logs" \
    --exclude='*.bak' --exclude='*.before_*' \
    --exclude="$NAME/city_buildings.new.sqlite" --exclude="$NAME/city_buildings.old.sqlite" \
    --exclude="$NAME/start_browser.sh" --exclude="$NAME/start_window.sh" --exclude="$NAME/start_standalone.sh" \
    "$NAME"
mv -f "$OUT.part" "$OUT"   # only a whole file has the name: a stopped pack leaves no broken one behind
ls -lh "$OUT"
echo "Done. On the notebook: tar -xzf uavmap_field.tar.gz -C ~   then   sh ~/$NAME/packaging/linux/1install.sh"
