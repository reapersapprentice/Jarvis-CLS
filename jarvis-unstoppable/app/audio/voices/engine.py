"""Voice synthesis engine: resolve profile -> backend -> cached audio path.

Consent gate: a profile whose ``cloned_identity`` is set (it imitates a real,
identifiable person) is refused unless ``consented`` is True. This is the code
enforcing the legal constraint documented in OVERHAUL_PLAN.md section 0a.
"""
from __future__ import annotations

import logging
from pathlib import Path

from app.audio.voices import backends as _bk
from app.audio.voices.base import TTSBackend, VoiceProfile
from app.config import CACHE_DIR

logger = logging.getLogger(__name__)

# Module-level so tests can point synthesis at a temp dir.
VOICE_CACHE = CACHE_DIR / "voices"

# Backend instances are created lazily and reused. Tests may pre-seed this map.
_BACKENDS: dict[str, TTSBackend] = {}


def get_backend(name: str) -> TTSBackend | None:
    if name in _BACKENDS:
        return _BACKENDS[name]
    cls = _bk.BACKEND_CLASSES.get(name)
    if cls is None:
        return None
    _BACKENDS[name] = cls()
    return _BACKENDS[name]


def synthesize(text: str, profile: VoiceProfile | None) -> Path | None:
    """Synthesize ``text`` with ``profile``; return a cached audio path or None."""
    text = (text or "").strip()
    if not text or profile is None:
        return None

    if profile.cloned_identity and not profile.consented:
        logger.warning(
            "Refusing voice profile '%s': imitates '%s' without recorded consent.",
            profile.name, profile.cloned_identity,
        )
        return None

    backend = get_backend(profile.backend)
    if backend is None:
        logger.debug("Unknown voice backend: %s", profile.backend)
        return None
    if not backend.available():
        logger.debug("Voice backend '%s' not available", profile.backend)
        return None

    VOICE_CACHE.mkdir(parents=True, exist_ok=True)
    out = VOICE_CACHE / f"{profile.cache_key(text)}.{backend.ext}"
    if out.exists() and out.stat().st_size > 0:
        return out
    try:
        return backend.synthesize(text, out, profile)
    except Exception as e:
        logger.warning("Voice backend '%s' raised: %s", profile.backend, e)
        return None
