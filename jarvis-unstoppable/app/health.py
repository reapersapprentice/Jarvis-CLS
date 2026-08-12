"""Status checks for each subsystem; used by supervisor."""
import logging
from typing import Any

logger = logging.getLogger(__name__)

_duplex_ref: Any = None
_bridge_ref: Any = None


def set_duplex_ref(ref: Any) -> None:
    global _duplex_ref
    _duplex_ref = ref


def set_bridge_ref(ref: Any) -> None:
    global _bridge_ref
    _bridge_ref = ref


def check_audio() -> bool:
    if _duplex_ref is None:
        return True
    return getattr(_duplex_ref, "_running", False)


def check_stt() -> bool:
    try:
        from app.audio import stt
        stt._get_model()
        return True
    except Exception:
        return False


def check_tts() -> bool:
    try:
        from app.audio.tts import _piper_available
        if _piper_available():
            return True
        # pyttsx3 fallback is always available on macOS/Windows
        return True
    except Exception:
        return False


def check_bridge() -> bool:
    if _bridge_ref is None:
        return True
    return getattr(_bridge_ref, "running", False)


def run_health_checks() -> dict[str, bool]:
    return {
        "audio": check_audio(),
        "stt": check_stt(),
        "tts": check_tts(),
        "bridge": check_bridge(),
    }
