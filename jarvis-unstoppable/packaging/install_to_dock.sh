#!/bin/bash
# Install "Jarvis CLS.app" into the Applications folder (so it lives with your
# other apps) and pin it to the macOS Dock. When you launch it, its icon shows
# in the Dock like any other app.
#
# Usage: packaging/install_to_dock.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"

# 1. Prefer /Applications; fall back to ~/Applications if not writable.
DEST="/Applications"
if [ ! -w "$DEST" ]; then
  DEST="$HOME/Applications"
  mkdir -p "$DEST"
fi
APP="$DEST/Jarvis CLS.app"

# 2. Build the bundle straight into the destination.
bash "$HERE/build_app.sh" "$APP" >/dev/null
echo "Installed: $APP"

# 3. Register with LaunchServices so Finder/Dock pick up the icon immediately.
LSREG="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
[ -x "$LSREG" ] && "$LSREG" -f "$APP" 2>/dev/null || true

# 4. Pin to the Dock (skip if already there).
if defaults read com.apple.dock persistent-apps 2>/dev/null | grep -q "Jarvis CLS.app"; then
  echo "Already pinned to the Dock."
else
  defaults write com.apple.dock persistent-apps -array-add \
    "<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>$APP</string><key>_CFURLStringType</key><integer>0</integer></dict></dict></dict>"
  killall Dock
  echo "Pinned to the Dock."
fi
