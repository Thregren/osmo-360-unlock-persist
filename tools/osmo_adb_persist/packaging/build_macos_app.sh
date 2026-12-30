#!/bin/bash
# Rebuild the standalone macOS (arm64) app for Osmo ADB Persist.
# Requires: Python 3.12 venv with pyinstaller==6.22.3 (set PYI_VENV),
#           libusb-1.0.dylib in packaging/vendor/macos (included in this repo).
#           adb is taken from packaging/vendor/macos/adb, or downloaded from
#           Google platform-tools if missing.
# Windows packaging is intentionally not built; Windows uses the CLI only.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
VENV="${PYI_VENV:-$ROOT/work/build/packaging/venv}"
PYI="$VENV/bin/pyinstaller"
if [ -d "$ROOT/tools/osmo_adb_persist/packaging/vendor/macos" ]; then
  VENDOR="$ROOT/tools/osmo_adb_persist/packaging/vendor/macos"
else
  VENDOR="$ROOT/work/build/packaging/vendor/macos"
fi
BUILD="${BUILD_DIR:-/tmp/osmo-pyi-mac}"
VERSION="$(cat "$ROOT/tools/osmo_adb_persist/VERSION")"

for f in "$PYI" "$VENDOR/libusb-1.0.dylib"; do
  [ -e "$f" ] || { echo "missing build prerequisite: $f" >&2; exit 1; }
done
if [ ! -e "$VENDOR/adb" ]; then
  echo "vendor adb missing; downloading Android platform-tools for macOS..."
  TMPDL="$(mktemp -d /tmp/osmo-platform-tools.XXXXXX)"
  curl -fsSL --max-time 180 -o "$TMPDL/platform-tools.zip" https://dl.google.com/android/repository/platform-tools-latest-darwin.zip
  unzip -q -o "$TMPDL/platform-tools.zip" platform-tools/adb -d "$TMPDL"
  cp -f "$TMPDL/platform-tools/adb" "$VENDOR/adb"
  chmod 755 "$VENDOR/adb"
  rm -rf "$TMPDL"
fi

rm -rf "$BUILD"
mkdir -p "$BUILD/cli-dist" "$BUILD/gui-dist" "$BUILD/cli-work" "$BUILD/gui-work"
cd "$ROOT"

# 1. CLI helper: standalone onefile console executable with the SDK, resource
#    script and libusb dylib bundled. It becomes Contents/MacOS/osmo-adb-cli.
"$PYI" --noconfirm --clean --onefile --console \
  --name osmo-adb-cli \
  --distpath "$BUILD/cli-dist" --workpath "$BUILD/cli-work" --specpath "$BUILD" \
  --paths "$ROOT/tools" --paths "$ROOT/third_party/osmo360_driver" \
  --collect-submodules osmo360_camera \
  --add-data "$ROOT/tools/osmo_adb_persist/VERSION:." \
  --add-data "$ROOT/tools/osmo_adb_persist/device/osmo_adb_enable.sh:device" \
  --add-binary "$VENDOR/libusb-1.0.dylib:." \
  "$ROOT/tools/osmo_adb_persist/osmo_adb_persist.py" > "$BUILD/cli-build.log" 2>&1

# 2. GUI onefile .app (Tkinter is collected by PyInstaller hooks).
"$PYI" --noconfirm --clean --onefile --windowed \
  --name OsmoADBPersist \
  --distpath "$BUILD/gui-dist" --workpath "$BUILD/gui-work" --specpath "$BUILD" \
  --paths "$ROOT/tools/osmo_adb_persist" \
  --add-data "$ROOT/tools/osmo_adb_persist/VERSION:." \
  "$ROOT/tools/osmo_adb_persist/osmo_adb_persist_gui.py" > "$BUILD/gui-build.log" 2>&1

APP="$BUILD/gui-dist/OsmoADBPersist.app"
cp -f "$BUILD/cli-dist/osmo-adb-cli" "$APP/Contents/MacOS/osmo-adb-cli"
# The app is arm64-only; thin the universal adb binary to its arm64 slice.
lipo -thin arm64 "$VENDOR/adb" -output "$APP/Contents/MacOS/adb"
chmod 755 "$APP/Contents/MacOS/osmo-adb-cli" "$APP/Contents/MacOS/adb"
mkdir -p "$APP/Contents/Resources/licenses"
cp -f "$VENDOR/platform-tools-NOTICE.txt" "$APP/Contents/Resources/licenses/android-platform-tools-NOTICE.txt"
cp -f "$VENDOR/libusb-COPYING" "$APP/Contents/Resources/licenses/libusb-COPYING.txt" 2>/dev/null || true

APPLE_PLIST="$APP/Contents/Info.plist"
/usr/bin/plutil -replace CFBundleDisplayName -string "Osmo ADB Persist" "$APPLE_PLIST"
/usr/bin/plutil -replace CFBundleName -string "OsmoADBPersist" "$APPLE_PLIST"
/usr/bin/plutil -replace CFBundleIdentifier -string "local.osmo.adb-persist.gui" "$APPLE_PLIST"
/usr/bin/plutil -replace CFBundleShortVersionString -string "$VERSION" "$APPLE_PLIST"
/usr/bin/plutil -replace CFBundleVersion -string "$VERSION" "$APPLE_PLIST"
/usr/bin/plutil -replace LSMinimumSystemVersion -string "12.0" "$APPLE_PLIST" 2>/dev/null || true

# Avoid iCloud/Finder xattrs breaking codesign: sign a clean copy in /tmp.
CLEAN="$BUILD/clean-dist"
rm -rf "$CLEAN"; mkdir -p "$CLEAN"
ditto "$APP" "$CLEAN/OsmoADBPersist.app"
xattr -cr "$CLEAN/OsmoADBPersist.app"
codesign --force --deep --sign - "$CLEAN/OsmoADBPersist.app"
codesign --verify --deep --strict "$CLEAN/OsmoADBPersist.app"

OUT="$ROOT/dist"
mkdir -p "$OUT"
rm -rf "$OUT/OsmoADBPersist.app"
ditto "$CLEAN/OsmoADBPersist.app" "$OUT/OsmoADBPersist.app"
rm -f "$OUT/OsmoADBPersist-macos-arm64-${VERSION}.zip"
(cd "$CLEAN" && zip -qry "$OUT/OsmoADBPersist-macos-arm64-${VERSION}.zip" OsmoADBPersist.app)
echo "[ok] built $OUT/OsmoADBPersist.app"
echo "[ok] built $OUT/OsmoADBPersist-macos-arm64-${VERSION}.zip"
