#!/usr/bin/env bash
# Build a standalone Linux binary with PyInstaller (output in dist/).
# For a simple menu launcher instead, use scripts/install_linux.sh.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python assets/icon_generate.py 2>/dev/null || true
pip install pyinstaller 2>/dev/null || true
pyinstaller --onefile --windowed --name JarvisUnstoppable \
  --add-data "$ROOT/assets/icons:assets/icons" \
  --hidden-import=app \
  -y \
  app/main.py
echo "Build output in dist/JarvisUnstoppable"
