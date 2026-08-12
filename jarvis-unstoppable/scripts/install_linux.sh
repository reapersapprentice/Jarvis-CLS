#!/usr/bin/env bash
# Install Jarvis's Linux system dependencies and a desktop launcher.
#   - audio backend for sounddevice (PortAudio) + volume control
#   - a screen-capture tool for the vision skills
#   - a menu entry that launches the app
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "==> System packages (audio, volume, screen capture)"
if command -v apt-get >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y \
    libportaudio2 \
    pulseaudio-utils \
    grim scrot gnome-screenshot imagemagick \
    xdotool wmctrl || true
elif command -v dnf >/dev/null 2>&1; then
  sudo dnf install -y portaudio pulseaudio-utils scrot gnome-screenshot ImageMagick xdotool wmctrl || true
elif command -v pacman >/dev/null 2>&1; then
  sudo pacman -S --needed --noconfirm portaudio libpulse grim scrot gnome-screenshot imagemagick xdotool wmctrl || true
else
  echo "   Unknown package manager. Please install manually:"
  echo "   - PortAudio (libportaudio2 / portaudio) for microphone audio"
  echo "   - pulseaudio-utils or alsa-utils for volume control"
  echo "   - one of: grim, scrot, gnome-screenshot, imagemagick for screen capture"
fi

echo "==> Desktop launcher"
DESKTOP_DIR="$HOME/.local/share/applications"
mkdir -p "$DESKTOP_DIR"
sed "s|@ROOT@|$ROOT|g" "$ROOT/packaging/jarvis.desktop" > "$DESKTOP_DIR/jarvis-cls.desktop"
echo "   Installed $DESKTOP_DIR/jarvis-cls.desktop"

echo
echo "Done. Launch 'Jarvis CLS' from your application menu, or run:"
echo "   scripts/dev_run.sh          # GUI"
echo "   python -m app.cli run       # headless"
