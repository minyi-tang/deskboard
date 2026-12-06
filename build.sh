#!/bin/bash
# Builds build/Deskboard.app, a self-contained bundle with the page and the collector inside.
set -euo pipefail
cd "$(dirname "$0")"

APP="build/Deskboard.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/web" "$APP/Contents/Resources/collector"

# An explicit deployment target: left to its default, swiftc can stamp a minimum OS newer than the one running.
swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos13.0" app/main.swift -o "$APP/Contents/MacOS/Deskboard" -framework Cocoa -framework WebKit

cp web/index.html "$APP/Contents/Resources/web/"
cp collector/collect.py "$APP/Contents/Resources/collector/"
mkdir -p "$APP/Contents/Resources/agent"
cp agent/run_triage.py agent/system-prompt.md "$APP/Contents/Resources/agent/"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Deskboard</string>
  <key>CFBundleIdentifier</key><string>local.deskboard</string>
  <key>CFBundleExecutable</key><string>Deskboard</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSUIElement</key><true/>
</dict>
</plist>
PLIST

codesign --force --sign - "$APP" >/dev/null 2>&1 || true
echo "Built $APP"
