#!/bin/bash
# Build a clickable macOS "Jarvis CLS.app" that launches the native desktop app
# (PySide6 window + bridge) with no browser. Unsigned — first launch: right-click
# the icon -> Open (Gatekeeper prompt for an unidentified developer).
#
# Usage: packaging/build_app.sh ["/path/to/Jarvis CLS.app"]   (default: ~/Desktop)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP_ROOT="$(cd "$HERE/.." && pwd)"           # jarvis-unstoppable
VENVPY="$APP_ROOT/.venv/bin/python"
TARGET="${1:-$HOME/Desktop/Jarvis CLS.app}"
BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT

[ -x "$VENVPY" ] || { echo "venv python not found at $VENVPY" >&2; exit 1; }

# 1. icon PNG -> .icns
"$VENVPY" "$HERE/icon.py" "$BUILD/icon_1024.png"
ICONSET="$BUILD/Jarvis.iconset"; mkdir -p "$ICONSET"
for sz in 16 32 128 256 512; do
  sips -z "$sz" "$sz" "$BUILD/icon_1024.png" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
  d2=$((sz * 2))
  sips -z "$d2" "$d2" "$BUILD/icon_1024.png" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$BUILD/AppIcon.icns"

# 2. bundle
rm -rf "$TARGET"
mkdir -p "$TARGET/Contents/MacOS" "$TARGET/Contents/Resources"
cp "$BUILD/AppIcon.icns" "$TARGET/Contents/Resources/AppIcon.icns"

cat > "$TARGET/Contents/MacOS/jarvis" <<SH
#!/bin/bash
LOG="\$HOME/.jarvis/logs/app_launch.log"
mkdir -p "\$HOME/.jarvis/logs"
cd "$APP_ROOT" || { echo "cd failed" >>"\$LOG"; exit 1; }
export JARVIS_OPEN_UI=1   # open the web console if the native Qt window can't start
# Force native arm64 on Apple Silicon. LaunchServices can otherwise start the
# universal python under x86_64 (Rosetta), which cannot load arm64-only native
# wheels (pydantic_core, faiss, tokenizers, ...) and the app crashes on import.
if [ "\$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then
  exec arch -arm64 "$VENVPY" -m app.main >>"\$LOG" 2>&1
else
  exec "$VENVPY" -m app.main >>"\$LOG" 2>&1
fi
SH
chmod +x "$TARGET/Contents/MacOS/jarvis"

cat > "$TARGET/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Jarvis CLS</string>
  <key>CFBundleDisplayName</key><string>Jarvis CLS</string>
  <key>CFBundleIdentifier</key><string>com.jarviscls.desktop</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>jarvis</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSMicrophoneUsageDescription</key><string>Jarvis listens for your voice commands.</string>
</dict></plist>
PLIST

touch "$TARGET"   # nudge Finder to refresh the icon
echo "Built: $TARGET"
