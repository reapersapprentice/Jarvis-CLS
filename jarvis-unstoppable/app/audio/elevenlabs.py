"""ElevenLabs TTS adapter: high-quality cloud voices with local caching."""
import hashlib
import logging
from pathlib import Path

from app.config import CACHE_DIR

logger = logging.getLogger(__name__)

ELEVENLABS_CACHE = CACHE_DIR / "elevenlabs"


def _cache_path(text: str, voice_id: str) -> Path:
    key = hashlib.sha256((text.strip() + "\x1f" + voice_id).encode()).hexdigest()
    ELEVENLABS_CACHE.mkdir(parents=True, exist_ok=True)
    return ELEVENLABS_CACHE / f"{key}.mp3"


def speak_elevenlabs(
    text: str,
    voice_id: str,
    api_key: str,
    model: str = "eleven_monolingual_v1",
) -> Path | None:
    """Generate speech via ElevenLabs API and cache the result.

    Returns path to audio file or None on failure.
    """
    if not text.strip():
        return None

    cached = _cache_path(text, voice_id)
    if cached.exists():
        return cached

    try:
        from elevenlabs import ElevenLabs

        client = ElevenLabs(api_key=api_key)
        audio_gen = client.text_to_speech.convert(
            voice_id=voice_id,
            text=text,
            model_id=model,
        )
        # Write audio data
        with open(cached, "wb") as f:
            for chunk in audio_gen:
                f.write(chunk)

        if cached.exists() and cached.stat().st_size > 0:
            logger.debug("ElevenLabs TTS cached: %s", cached.name)
            return cached
        else:
            cached.unlink(missing_ok=True)
            return None

    except ImportError:
        logger.debug("elevenlabs package not installed")
        return None
    except Exception as e:
        logger.warning("ElevenLabs TTS failed: %s", e)
        cached.unlink(missing_ok=True)
        return None


def elevenlabs_available(api_key: str | None) -> bool:
    """Check if ElevenLabs is configured and the SDK is importable."""
    if not api_key:
        return False
    try:
        import elevenlabs  # noqa: F401
        return True
    except ImportError:
        return False
