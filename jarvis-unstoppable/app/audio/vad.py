"""VAD on 30ms frames; segment speech start/end; feed from ring buffer.

Speech detection is delegated to the pluggable backend layer
(``app.audio.vad_backends``): WebRTC by default, Silero when selected. Callers
may inject a backend for testing.
"""
import logging
import struct
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)
FRAME_MS = 30
SAMPLE_RATE = 16000
FRAME_SIZE = int(SAMPLE_RATE * FRAME_MS / 1000) * 2  # bytes


def frames_from_buffer(samples: list[float]) -> list[bytes]:
    out = []
    for i in range(0, len(samples), FRAME_SIZE // 2):
        chunk = samples[i : i + FRAME_SIZE // 2]
        if len(chunk) < FRAME_SIZE // 2:
            break
        buf = struct.pack(f"{len(chunk)}h", *[int(max(-32768, min(32767, s * 32768))) for s in chunk])
        out.append(buf)
    return out


class VADSegmenter:
    def __init__(
        self,
        on_speech_start: Callable[[], None],
        on_speech_end: Callable[[], None],
        aggressiveness: int = 3,
        backend: Any = None,
    ) -> None:
        self._backend: Any
        if backend is not None:
            self._backend = backend
        else:
            from app.audio.vad_backends import WebRtcVADBackend, get_vad_backend
            selected = get_vad_backend()
            # Preserve this segmenter's aggressiveness for the default WebRTC
            # backend; honor an explicitly selected (e.g. Silero) backend.
            self._backend = (
                WebRtcVADBackend(aggressiveness)
                if isinstance(selected, WebRtcVADBackend)
                else selected
            )
        self.on_speech_start = on_speech_start
        self.on_speech_end = on_speech_end
        self._speaking = False
        self._silence_frames = 0
        self._speech_frames = 0
        self.SILENCE_THRESHOLD = 15  # ~450ms silence before ending speech
        self.SPEECH_START_THRESHOLD = 3  # require 3 consecutive speech frames to trigger

    def process_frames(self, frames: list[bytes]) -> None:
        for frame in frames:
            if len(frame) != FRAME_SIZE:
                continue
            is_speech = self._backend.is_speech(frame, SAMPLE_RATE)
            if is_speech:
                self._silence_frames = 0
                if not self._speaking:
                    self._speech_frames += 1
                    if self._speech_frames >= self.SPEECH_START_THRESHOLD:
                        self._speaking = True
                        self._speech_frames = 0
                        self.on_speech_start()
            else:
                self._speech_frames = 0
                if self._speaking:
                    self._silence_frames += 1
                    if self._silence_frames >= self.SILENCE_THRESHOLD:
                        self._speaking = False
                        self._silence_frames = 0
                        self.on_speech_end()

    def reset(self) -> None:
        self._speaking = False
        self._silence_frames = 0
        self._speech_frames = 0
