#!/bin/sh
# Old name, kept so desktop icons made before Automatic still work: the same as run_auto.sh.
cd "$(dirname "$0")" || exit 1
exec ./run_auto.sh "$@"
