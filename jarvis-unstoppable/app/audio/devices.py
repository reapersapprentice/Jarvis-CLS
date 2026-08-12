"""List input/output devices; default from config."""
import logging

import sounddevice as sd

logger = logging.getLogger(__name__)


def list_input_devices() -> list[dict]:
    devices = sd.query_devices()
    out = []
    for i, d in enumerate(devices):
        if d["max_input_channels"] > 0:
            out.append({"index": i, "name": d["name"], "sample_rate": d["default_samplerate"], "channels": d["max_input_channels"]})
    return out


def list_output_devices() -> list[dict]:
    devices = sd.query_devices()
    out = []
    for i, d in enumerate(devices):
        if d["max_output_channels"] > 0:
            out.append({"index": i, "name": d["name"], "sample_rate": d["default_samplerate"], "channels": d["max_output_channels"]})
    return out


def get_default_input_device() -> int | None:
    try:
        return sd.default.device[0]
    except (TypeError, IndexError):
        return None


def get_default_output_device() -> int | None:
    try:
        return sd.default.device[1]
    except (TypeError, IndexError):
        return None
