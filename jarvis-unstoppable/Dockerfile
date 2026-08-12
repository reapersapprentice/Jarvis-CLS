# Reproducible lint/test image for Jarvis CLS (CI + devcontainer).
#
# Scope: this image runs the HEADLESS test suite and linters only. It does NOT
# run the desktop app: a Linux container on macOS has no microphone, no audio
# output, no GUI/window server, no Metal/CoreML, and no macOS-native tools
# (screencapture / AppleScript / Apple Vision / Shortcuts). Those run natively
# on the host. See OVERHAUL_PLAN.md section 0b.
#
# Python is pinned to 3.11 because openwakeword pulls tflite-runtime on Linux,
# which only ships wheels through 3.11.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    QT_QPA_PLATFORM=offscreen \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# System libraries the wheels dlopen at runtime.
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential \
      ffmpeg \
      libportaudio2 \
      libsndfile1 \
      libcairo2 \
      libegl1 \
      libgl1 \
      libxkbcommon0 \
      libdbus-1-3 \
      libglib2.0-0 \
      espeak-ng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . /app

RUN python -m pip install --upgrade pip setuptools wheel \
    && pip install -e ".[dev]"

# Default: run the offscreen test suite.
CMD ["pytest", "tests", "-q"]
