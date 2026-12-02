#!/bin/sh
# uavmap, opens with the EXTREME precision selected (changeable in the page).
# Open http://127.0.0.1:8766 after starting. Only one copy can run at a time.
# Earth Engine Cloud project: config.ini [earthengine] project (or $UAVMAP_PROJECT).
# config.ini is git-ignored, so your project ID stays off GitHub.
cd "$(dirname "$0")" || exit 1
exec .venv/bin/python app.py --preset EXTREME "$@"
