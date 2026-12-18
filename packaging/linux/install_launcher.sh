#!/bin/sh
# Creates a "uavmap" icon on the desktop and in the menu.
# Clicking it opens a terminal running ./run.sh in this folder.
# Run once, in the app folder:  sh packaging/linux/install_launcher.sh
set -e
DIR="$(cd "$(dirname "$0")/../.." && pwd)"   # the app folder (this file is in packaging/linux)

# what the icon runs: same as typing the commands, then waits so you can read any error
cat > "$DIR/start_standalone.sh" <<'EOS'
#!/bin/sh
# Starts the app in this terminal and opens http://127.0.0.1:8766 once it answers.
cd "$(dirname "$0")"
URL=http://127.0.0.1:8766
up() { python3 -c "import socket; socket.create_connection(('127.0.0.1', 8766), 1).close()" 2>/dev/null; }
if up; then   # already running (e.g. second click): just show the page
    echo "The app is already running: opening $URL"
    xdg-open "$URL" >/dev/null 2>&1 &
    sleep 2
    exit 0
fi
( i=0; while [ $i -lt 600 ] && ! up; do sleep 0.5; i=$((i+1)); done
  up && xdg-open "$URL" >/dev/null 2>&1 ) &
./run.sh
echo
echo "The app has stopped. Press Enter to close this window."
read dummy
EOS
chmod +x "$DIR/start_standalone.sh" "$DIR/run.sh"

# the icon picture ships with the app: static/icons/uavmap-256.png

DESKTOP_FILE="[Desktop Entry]
Type=Application
Name=uavmap
Comment=Mission check and live telemetry from the radio, no mwp (opens http://127.0.0.1:8766 by itself)
Exec=\"$DIR/start_standalone.sh\"
Path=$DIR
Icon=$DIR/static/icons/uavmap-256.png
Terminal=true
Categories=Utility;"

mkdir -p "$HOME/.local/share/applications"
rm -f "$HOME/.local/share/applications/uavmap_standalone.desktop"   # old name
printf '%s\n' "$DESKTOP_FILE" > "$HOME/.local/share/applications/uavmap.desktop"
chmod +x "$HOME/.local/share/applications/uavmap.desktop"

DESK="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
if [ -d "$DESK" ]; then
  rm -f "$DESK/uavmap_standalone.desktop"   # old name
  printf '%s\n' "$DESKTOP_FILE" > "$DESK/uavmap.desktop"
  chmod +x "$DESK/uavmap.desktop"
  gio set "$DESK/uavmap.desktop" metadata::trusted true 2>/dev/null || true   # lets it launch without asking
  echo "Icon added to $DESK"
fi
echo "Menu entry added: uavmap"
