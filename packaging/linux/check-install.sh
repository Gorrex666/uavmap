#!/bin/sh
# Run in a fresh extracted package in CI, with a disposable home and no interactive prompts.
set -eu
cd "$1"
test -f packaging/linux/1install.sh
test -s packaging/windows/kepyur/kepyur-windows.patch   # 2video_setup.sh builds kp_live with it
test ! -e .venv
test ! -e config.ini
export HOME="$(mktemp -d)"
export SKIP_APT=1 SKIP_DIALOUT=1 SKIP_CITY=1 SKIP_EE=1
sh packaging/linux/1install.sh </dev/null
test -x start_browser.sh
test -f "$HOME/.local/share/applications/uavmap.desktop"
if [ -d native/window ]; then   # the package with the standalone version
    test -x start_window.sh
    test -f "$HOME/.local/share/applications/uavmap-window.desktop"
    .venv/bin/python lib/window_app.py | grep -q "standalone version: OK"
fi
test -s config.ini
echo '# retained during upgrade' >> config.ini
mkdir -p missions
echo '{"sentinel":true}' > missions/fixture.json
UAVMAP_LEGACY_CPU=1 sh packaging/linux/1install.sh </dev/null
grep -q '^# retained during upgrade$' config.ini
grep -q 'sentinel' missions/fixture.json
.venv/bin/python -c 'import numpy; assert numpy.lib.NumpyVersion(numpy.__version__) < "2.4.0", numpy.__version__'
.venv/bin/python -m pip check
