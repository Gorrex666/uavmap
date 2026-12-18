#!/bin/sh
# Starts uavmap (the desktop icon runs this). Open http://127.0.0.1:8766 after starting.
# Precision: Automatic; Custom is chosen in the page (Route check > Precision), and the page keeps your choice.
# Only one copy can run at a time. Options: ./run.sh --help
# Earth Engine Cloud project: config.ini [earthengine] project (or $UAVMAP_PROJECT).
cd "$(dirname "$0")" || exit 1
exec .venv/bin/python app.py "$@"
