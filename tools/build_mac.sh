#!/usr/bin/env bash
# Builds "ZBM2 CW Tool.app" and a .dmg on a Mac. GitHub Actions runs this for every release.
#   tools/build_mac.sh            (needs Python 3 with Tk 8.6+ and Apple's command line tools)
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
export MACOSX_DEPLOYMENT_TARGET=14.0
ZBM2_VERSION="$(sed -n "s/^__version__ = '\(.*\)'/\1/p" config.py)"
export ZBM2_VERSION

"$PY" -m pip install -q -r requirements.txt pyinstaller pillow
"$PY" hamlibupd.py                                     # newest Hamlib, checksum-verified, built from source
ZBM2_HAMLIB_BIN="$("$PY" -c 'import sys; sys.argv[0] = "hamlibupd.py"; import hamlibupd; print(hamlibupd.managed_bins()[0])')"
export ZBM2_HAMLIB_BIN

rm -rf dist build
"$PY" -m PyInstaller --noconfirm installer/zbm2cw_mac.spec
APP="dist/ZBM2 CW Tool.app"
codesign --verify --deep --strict "$APP"

case "$(uname -m)" in arm64) CHIP=Apple-Silicon ;; *) CHIP=Intel ;; esac
STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
cp docs/mac-install-guide.pdf "$STAGE/START HERE - Install Guide.pdf"
DMG="dist/ZBM2-CW-Tool-Mac-$CHIP.dmg"
hdiutil create -quiet -volname "ZBM2 CW Tool" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
rm -rf "$STAGE"
cp docs/mac-install-guide.pdf dist/ZBM2-CW-Tool-Mac-Install-Guide.pdf       # also on the release page
echo "Built $DMG ($ZBM2_VERSION)"
