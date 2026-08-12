"""Provider-agnostic voice engine: switchable voice profiles + TTS backends.

Public surface:
    from app.audio.voices import registry, engine
    from app.audio.voices.base import VoiceProfile, TTSBackend
"""
from app.audio.voices.base import TTSBackend, VoiceProfile

__all__ = ["TTSBackend", "VoiceProfile"]
