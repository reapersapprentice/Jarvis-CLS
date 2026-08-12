#!/usr/bin/env bash
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python assets/icon_generate.py 2>/dev/null || true
pip install pyinstaller 2>/dev/null || true
pyinstaller --onefile --windowed --name JarvisUnstoppable \
  --add-data "$ROOT/assets/icons:assets/icons" \
  --hidden-import=app \
  -y \
  app/main.py 2>/dev/null || true
echo "Build output in dist/"
