"""Pluggable VAD backend layer (alternative to vad.py); selectable via env."""
import logging
import os
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)

FRAME_MS = 30
SAMPLE_RATE = 16000
FRAME_SIZE = int(SAMPLE_RATE * FRAME_MS / 1000) * 2  # bytes (16-bit PCM)

_DEFAULT_AGGRESSIVENESS = 2
_SILERO_THRESHOLD = 0.5


def _env_aggressiveness() -> int:
    raw = os.environ.get("JARVIS_VAD_AGGRESSIVENESS", str(_DEFAULT_AGGRESSIVENESS))
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return _DEFAULT_AGGRESSIVENESS
    return max(0, min(3, value))


class VADBackend(ABC):
    """Abstract voice-activity-detection backend."""

    @abstractmethod
    def available(self) -> bool:
        """Return True if this backend's dependencies are importable/usable."""
        raise NotImplementedError

    @abstractmethod
    def is_speech(self, frame_bytes: bytes, sample_rate: int) -> bool:
        """Return True if the frame contains speech; fail closed to False."""
        raise NotImplementedError


class WebRtcVADBackend(VADBackend):
    """VAD backend wrapping webrtcvad (aggressiveness from env, default 2)."""

    def __init__(self, aggressiveness: int | None = None) -> None:
        self.aggressiveness = (
            _env_aggressiveness() if aggressiveness is None else max(0, min(3, aggressiveness))
        )
        self._vad: object | None = None

    def _get_vad(self) -> object | None:
        if self._vad is not None:
            return self._vad
        try:
            import webrtcvad
        except Exception as exc:  # pragma: no cover - depends on env
            logger.warning("webrtcvad unavailable: %s", exc)
            return None
        try:
            self._vad = webrtcvad.Vad(self.aggressiveness)
        except Exception as exc:
            logger.warning("webrtcvad init failed: %s", exc)
            return None
        return self._vad

    def available(self) -> bool:
        return self._get_vad() is not None

    def is_speech(self, frame_bytes: bytes, sample_rate: int) -> bool:
        vad = self._get_vad()
        if vad is None:
            return False
        if not isinstance(frame_bytes, bytes | bytearray):
            return False
        if sample_rate not in (8000, 16000, 32000, 48000):
            return False  # webrtcvad only accepts these rates
        try:
            return bool(vad.is_speech(bytes(frame_bytes), sample_rate))  # type: ignore[attr-defined]
        except Exception as exc:
            logger.debug("webrtcvad is_speech failed: %s", exc)
            return False


class SileroVADBackend(VADBackend):
    """VAD backend using the silero model (loaded lazily via torch)."""

    def __init__(self, threshold: float = _SILERO_THRESHOLD) -> None:
        self.threshold = threshold
        self._model: object | None = None
        self._torch: object | None = None
        self._load_failed = False

    def _load(self) -> bool:
        if self._model is not None and self._torch is not None:
            return True
        if self._load_failed:
            return False
        try:
            import torch
        except Exception as exc:  # pragma: no cover - depends on env
            logger.debug("torch unavailable for silero VAD: %s", exc)
            self._load_failed = True
            return False
        try:
            model, _ = torch.hub.load(
                repo_or_dir="snakers4/silero-vad",
                model="silero_vad",
                trust_repo=True,
            )
        except Exception as exc:  # pragma: no cover - requires network/model
            logger.warning("silero VAD model load failed: %s", exc)
            self._load_failed = True
            return False
        self._torch = torch
        self._model = model
        return True

    def available(self) -> bool:
        import sys

        # A prior load attempt that failed means the model is not usable, even
        # though torch is importable.
        if getattr(self, "_load_failed", False):
            return False
        if "torch" in sys.modules:
            return sys.modules["torch"] is not None
        try:
            import importlib.util

            return importlib.util.find_spec("torch") is not None
        except Exception:
            return False

    def is_speech(self, frame_bytes: bytes, sample_rate: int) -> bool:
        if not isinstance(frame_bytes, bytes | bytearray) or not frame_bytes:
            return False
        if not self._load():
            return False
        torch = self._torch
        model = self._model
        if torch is None or model is None:
            return False
        try:
            import struct

            count = len(frame_bytes) // 2
            if count == 0:
                return False
            ints = struct.unpack(f"{count}h", bytes(frame_bytes)[: count * 2])
            audio = torch.tensor(  # type: ignore[attr-defined]
                [s / 32768.0 for s in ints],
                dtype=torch.float32,  # type: ignore[attr-defined]
            )
            prob = float(model(audio, sample_rate).item())  # type: ignore[operator]
            return prob >= self.threshold
        except Exception as exc:
            logger.debug("silero VAD is_speech failed: %s", exc)
            return False


def get_vad_backend() -> VADBackend:
    """Select a VAD backend by env JARVIS_VAD_BACKEND (default 'webrtc').

    If 'silero' is requested but unavailable, fall back to webrtc. Any unknown
    value also falls back to webrtc.
    """
    choice = os.environ.get("JARVIS_VAD_BACKEND", "webrtc").strip().lower()
    if choice == "silero":
        silero = SileroVADBackend()
        if silero.available():
            return silero
        logger.info("silero VAD requested but unavailable; falling back to webrtc")
        return WebRtcVADBackend()
    if choice and choice != "webrtc":
        logger.info("unknown JARVIS_VAD_BACKEND=%r; falling back to webrtc", choice)
    return WebRtcVADBackend()
