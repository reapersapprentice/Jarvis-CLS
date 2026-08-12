"""sounddevice output stream; play WAV/AIFF/FLAC; support stop for barge-in."""
import logging
from collections.abc import Callable
from pathlib import Path

import sounddevice as sd

logger = logging.getLogger(__name__)
_stop_requested = False


def request_stop() -> None:
    global _stop_requested
    _stop_requested = True


def clear_stop() -> None:
    global _stop_requested
    _stop_requested = False


def play_wav(path: Path, device: int | None = None, on_done: Callable[[], None] | None = None) -> bool:
    try:
        import soundfile as sf
        data, samplerate = sf.read(str(path), dtype="float32")
        # Convert stereo to mono
        if data.ndim == 2:
            data = data.mean(axis=1)
        stream = sd.OutputStream(device=device, samplerate=samplerate, channels=1, dtype="float32")
        stream.start()
        pos = 0
        block = 4096
        while pos < len(data) and not _stop_requested:
            chunk = data[pos : pos + block]
            stream.write(chunk)
            pos += len(chunk)
        stream.stop()
        stream.close()
        if on_done:
            on_done()
        return True
    except Exception as e:
        logger.warning("Playback failed: %s", e)
        if on_done:
            on_done()
        return False
