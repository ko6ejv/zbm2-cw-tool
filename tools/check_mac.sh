#!/usr/bin/env bash
# Checks the built Mac app the way a user gets it: out of the .dmg, with no Homebrew or Python in reach.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="${1:-dist/check}"
mkdir -p "$OUT"
DMG="$(ls dist/*.dmg)"
MNT="$(mktemp -d)"
hdiutil attach -quiet -nobrowse -mountpoint "$MNT" "$DMG"
WORK="$(mktemp -d)"
test -s "$MNT/START HERE - Install Guide.pdf"
cp -R "$MNT/ZBM2 CW Tool.app" "$WORK/"
hdiutil detach -quiet "$MNT"
APP="$WORK/ZBM2 CW Tool.app"
BIN="$APP/Contents/MacOS/ZBM2 CW Tool"
/usr/libexec/PlistBuddy -c 'Print :NSMicrophoneUsageDescription' "$APP/Contents/Info.plist"

mv hamlib hamlib.hidden                                # the bundled copy must not lean on the build folder
trap 'mv hamlib.hidden hamlib' EXIT
RIG="$(find "$APP" -name rigctld -type f | head -1)"
env -i "$RIG" --version
env -i "$(dirname "$RIG")/rigctl" -l | grep -i 'truSDX'

DATA="$HOME/Library/Application Support/ZBM2 CW Tool"
mkdir -p "$DATA"
echo '{"setup_done": true, "call": "N0CALL", "seen_version": "99", "tour_done": true, "rbn_enable": false, "mic_offered": true}' > "$DATA/config.json"

echo "== decoder, simulator, rig control"
(sleep 40) | env -i HOME="$HOME" PATH=/usr/bin:/bin PYTHONUNBUFFERED=1 "$BIN" --headless --sim > "$OUT/headless.txt" 2>&1 || true
cat "$OUT/headless.txt"
grep -q ' DE ' "$OUT/headless.txt"                     # it copied a simulated station

echo "== screens"
env -i HOME="$HOME" PATH=/usr/bin:/bin "$BIN" & PID=$!
sleep 20
screencapture -x "$OUT/main.png"
kill -0 "$PID"                                         # still running
osascript -e 'tell application id "com.zbm2industries.cwtool" to quit' || kill "$PID"
for _ in $(seq 15); do kill -0 "$PID" 2>/dev/null || break; sleep 1; done
if kill -0 "$PID" 2>/dev/null; then echo "did not quit"; kill -9 "$PID"; exit 1; fi
cp "$DATA/zbm2cw_debug.log" "$OUT/" && cat "$OUT/zbm2cw_debug.log"
! grep -qE 'uncaught|tk callback|^\[.*\] thread ' "$OUT/zbm2cw_debug.log"
echo "Mac app OK"
