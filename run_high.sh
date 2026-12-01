#!/bin/sh
# uavmap, opens with the HIGH precision selected (changeable in the page).
# Open http://127.0.0.1:8766 after starting. Only one copy can run at a time.
# Earth Engine Cloud project: from $UAVMAP_PROJECT, or the first line of project_id.txt
# (that file is git-ignored, so your project ID stays off GitHub).
cd "$(dirname "$0")" || exit 1
PROJECT="${UAVMAP_PROJECT:-$(head -n 1 project_id.txt 2>/dev/null)}"
exec .venv/bin/python app.py ${PROJECT:+--project "$PROJECT"} --preset HIGH "$@"
