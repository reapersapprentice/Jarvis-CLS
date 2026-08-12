"""Provider-agnostic TTS backend interface and voice-profile model.

A ``VoiceProfile`` names a concrete voice (backend + voice id + model +
settings). A ``TTSBackend`` turns text into an audio file for a given profile.

Backends MUST be import-safe (no heavy work / network at construction) and
MUST fail closed: return ``None`` instead of raising when synthesis fails.
"""
from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class VoiceProfile:
    """A named, switchable voice.

    Attributes:
        name: unique profile id used to select it ("british", "my-clone", ...).
        backend: backend key ("piper", "pyttsx3", "elevenlabs", "openai", "http").
        voice: backend-specific voice id / name / model file.
        model: backend model id (e.g. "eleven_turbo_v2_5", "gpt-4o-mini-tts").
        settings: backend-specific tuning (stability, similarity_boost, url, ...).
        cloned_identity: non-empty => this voice imitates a real, identifiable
            person. Such a profile is refused unless ``consented`` is True.
        consented: True only when the user has affirmed they hold the rights /
            consent to use ``cloned_identity``'s voice.
    """

    name: str
    backend: str
    voice: str = ""
    model: str = ""
    settings: dict[str, Any] = field(default_factory=dict)
    cloned_identity: str = ""
    consented: bool = False

    def cache_key(self, text: str) -> str:
        # settings affect synthesis (e.g. stability, url) so they must be part
        # of the key, or two profiles differing only in settings would collide.
        settings_repr = json.dumps(self.settings, sort_keys=True, default=str)
        raw = "|".join([text.strip(), self.name, self.backend, self.voice, self.model, settings_repr])
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "backend": self.backend,
            "voice": self.voice,
            "model": self.model,
            "settings": dict(self.settings),
            "cloned_identity": self.cloned_identity,
            "consented": self.consented,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> VoiceProfile:
        return cls(
            name=str(d["name"]),
            backend=str(d.get("backend", "piper")),
            voice=str(d.get("voice", "")),
            model=str(d.get("model", "")),
            settings=dict(d.get("settings", {})),
            cloned_identity=str(d.get("cloned_identity", "")),
            consented=bool(d.get("consented", False)),
        )


class TTSBackend(ABC):
    """A synthesis backend. Import-safe, fails closed."""

    name: str = ""
    ext: str = "wav"  # audio container this backend produces

    def available(self) -> bool:
        """Return True if this backend can synthesize right now."""
        return True

    @abstractmethod
    def synthesize(self, text: str, out_path: Path, profile: VoiceProfile) -> Path | None:
        """Write audio for ``text`` to ``out_path``; return it, or None on failure."""
        raise NotImplementedError
