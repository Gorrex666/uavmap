#!/bin/sh
# Creates the icons on the desktop and in the menu:
#   uavmap             the browser version: a terminal running ./run.sh in this folder, and the page
#   uavmap standalone  its own window, without browser or terminal (./run.sh --window), where the program for it is there
# Run once, in the app folder:  sh packaging/linux/install_launcher.sh
set -e
DIR="$(cd "$(dirname "$0")/../.." && pwd)"   # the app folder (this file is in packaging/linux)

# what the icon runs: same as typing the commands, then waits so you can read any error
cat > "$DIR/start_browser.sh" <<'EOS'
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
chmod +x "$DIR/start_browser.sh" "$DIR/run.sh"

rm -f "$DIR/start_standalone.sh"   # its name until 0.601

# the standalone version: no terminal, so what goes wrong is shown in a message
WINDOW="$(ls "$DIR"/native/uavmap-window-linux-* 2>/dev/null | head -n 1)"
if [ -n "$WINDOW" ]; then
    cat > "$DIR/start_window.sh" <<'EOS'
#!/bin/sh
# Starts the standalone version: its own window. What it says: logs/uavmap.log, before that logs/window_start.txt
cd "$(dirname "$0")"
mkdir -p logs
./run.sh --window > logs/window_start.txt 2>&1 && exit 0
T="uavmap stopped with an error (logs/window_start.txt):
$(tail -n 4 logs/window_start.txt)"
zenity --error --no-markup --title=uavmap --text="$T" 2>/dev/null || xmessage "$T" 2>/dev/null || notify-send uavmap "$T"
EOS
    chmod +x "$DIR/start_window.sh"
fi

# the icon pictures ship with the app: static/icons
APPS="$HOME/.local/share/applications"
DESK="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
mkdir -p "$APPS"
rm -f "$APPS/uavmap_standalone.desktop" "$DESK/uavmap_standalone.desktop"   # old name
icon() {   # icon FILE NAME COMMENT SCRIPT PICTURE TERMINAL [CLASS]
    for to in "$APPS/$1" "$DESK/$1"; do
        [ -d "$(dirname "$to")" ] || continue
        cat > "$to" <<EOS
[Desktop Entry]
Type=Application
Name=$2
Comment=$3
Exec="$DIR/$4"
Path=$DIR
Icon=$DIR/static/icons/$5
Terminal=$6
Categories=Utility;${7:+
StartupWMClass=$7}
EOS
        chmod +x "$to"
    done
    [ -f "$DESK/$1" ] && gio set "$DESK/$1" metadata::trusted true 2>/dev/null || true   # lets it launch without asking
    echo "Icon added: $2"
}
icon uavmap.desktop uavmap "Mission check and live telemetry from the radio, in the browser (http://127.0.0.1:8766)" \
    start_browser.sh uavmap-256.png true
if [ -n "$WINDOW" ]; then
    icon uavmap-window.desktop "uavmap standalone" "Live telemetry, map and video in its own window, for flying" \
        start_window.sh uavmap-window-256.png false uavmap-window
fi
