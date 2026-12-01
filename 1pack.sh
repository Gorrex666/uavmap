#!/bin/sh
# Run on the PC where the app already works. Packs the app WITH its built data
# (city buildings, ground heights, drawn map tiles, analyzed missions) into
#   ~/uavmap_field.tar.gz
# Copy that file to the field notebook (USB stick) and follow FIELD_INSTALL.txt.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
OUT="$HOME/uavmap_field.tar.gz"
[ -f "$DIR/city_buildings.sqlite" ] || echo "Note: no city_buildings.sqlite here: the notebook can download it (Building data in the page)."
[ -f "$DIR/city_ground_fabdem.npz" ] || echo "Note: no ground heights yet: start the app once with internet before packing, or the notebook downloads them."
echo "Packing $DIR -> $OUT (a few hundred MB, takes a minute)…"
tar -czf "$OUT" -C "$(dirname "$DIR")" \
    --exclude="$(basename "$DIR")/.venv" --exclude='__pycache__' --exclude='*.tmp' \
    --exclude="$(basename "$DIR")/imports" --exclude="$(basename "$DIR")/downloads" --exclude='*.bak' --exclude='*.part' \
    --exclude="$(basename "$DIR")/start_standalone.sh" --exclude="$(basename "$DIR")/standalone_icon.png" \
    "$(basename "$DIR")"
ls -lh "$OUT"
echo "Done. On the notebook: tar -xzf uavmap_field.tar.gz -C ~   then   sh ~/$(basename "$DIR")/1install.sh"
