#!/bin/sh
# Run the window tests inside an invisible (headless) Wayland session, so no
# windows appear on your desktop. Needs `mutter`.
set -e
cd "$(dirname "$0")/.."
log=$(mktemp)
mutter --headless --wayland --no-x11 --virtual-monitor 1400x900 --wayland-display slate-ui-tests >"$log" 2>&1 &
compositor=$!
trap 'kill "$compositor" 2>/dev/null; rm -f "$log"' EXIT
sleep 3
SLATE_UI_TESTS=1 WAYLAND_DISPLAY=slate-ui-tests GDK_BACKEND=wayland \
    python3 -m unittest -v tests.test_ui "$@"
