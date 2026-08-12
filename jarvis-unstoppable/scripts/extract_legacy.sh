#!/usr/bin/env bash
# Unzip legacy repos into legacy/ for reference only. Do not import at runtime.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
mkdir -p legacy
if [[ -f JARVIS-ChatGPT-main.zip ]]; then
  unzip -o -q JARVIS-ChatGPT-main.zip -d legacy/chatgpt
  echo "Extracted JARVIS-ChatGPT-main.zip -> legacy/chatgpt"
fi
if [[ -f JARVIS-AGI-main.zip ]]; then
  unzip -o -q JARVIS-AGI-main.zip -d legacy/agi
  echo "Extracted JARVIS-AGI-main.zip -> legacy/agi"
fi
if [[ ! -f JARVIS-ChatGPT-main.zip && ! -f JARVIS-AGI-main.zip ]]; then
  echo "Place JARVIS-ChatGPT-main.zip and/or JARVIS-AGI-main.zip in $ROOT and re-run."
fi
