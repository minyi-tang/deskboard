#!/bin/bash
# Builds build/Deskboard.app, a self-contained bundle with the page and the deskboard package inside.
set -euo pipefail
cd "$(dirname "$0")"

OUT="build/Deskboard.app"
# Put together and signed in a temporary folder, then moved into place. In a folder that
# iCloud Drive syncs (Documents, Desktop) macOS marks the bundle the moment it exists and
# codesign refuses it; the app is then left with the linker's signature, which does not
# carry the bundle identifier that macOS grants notifications to.
APP="$(mktemp -d)/Deskboard.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/web"

# An explicit deployment target: left to its default, swiftc can stamp a minimum OS newer than the one running.
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos13.0" app/main.swift -o "$APP/Contents/MacOS/Deskboard" -framework Cocoa -framework WebKit -framework UserNotifications

cp web/index.html "$APP/Contents/Resources/web/"
# The shell runs `python3 -m deskboard` from Resources, so the package sits beside the page.
rsync -a --exclude "__pycache__" deskboard "$APP/Contents/Resources/"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Deskboard</string>
  <key>CFBundleIdentifier</key><string>local.deskboard</string>
  <key>CFBundleExecutable</key><string>Deskboard</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.2</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSUIElement</key><true/>
</dict>
</plist>
PLIST

codesign --force --sign - "$APP" >/dev/null 2>&1 || echo "Warning: the app could not be signed; notifications may not work" >&2
rm -rf "$OUT"
mkdir -p build
mv "$APP" "$OUT"
echo "Built $OUT"
