"""Voice-profile registry: built-in + user profiles, active-profile selection.

Active profile resolution order:
    1. env ``TTS_PROFILE``
    2. config.json key ``active_voice``
    3. None  (=> legacy TTS chain in app.audio.tts is used unchanged)

User profiles live in config.json under ``voice_profiles`` (a list of dicts,
see VoiceProfile.to_dict). This is where licensed / cloned / designed voices
are added. A profile that imitates a real person (``cloned_identity`` set) is
refused by the engine unless ``consented`` is True.
"""
from __future__ import annotations

import logging
import os

from app.audio.voices.base import VoiceProfile
from app.config import CONFIG_PATH, _load_json, _save_json

logger = logging.getLogger(__name__)

# Legal, non-infringing defaults. No real-person clones ship here.
BUILTIN_PROFILES: list[VoiceProfile] = [
    VoiceProfile(name="british", backend="piper", voice="en_GB-alan-medium"),
    VoiceProfile(name="local-us", backend="piper", voice="en_US-lessac-medium"),
    VoiceProfile(name="system", backend="pyttsx3"),
]


def _user_profiles() -> list[VoiceProfile]:
    data = _load_json(CONFIG_PATH)
    out: list[VoiceProfile] = []
    for d in data.get("voice_profiles", []) or []:
        try:
            out.append(VoiceProfile.from_dict(d))
        except Exception:
            logger.warning("Skipping malformed voice profile: %r", d)
    return out


def list_profiles() -> list[VoiceProfile]:
    """Built-ins first, then user profiles (user overrides built-in by name)."""
    by_name: dict[str, VoiceProfile] = {p.name: p for p in BUILTIN_PROFILES}
    for p in _user_profiles():
        by_name[p.name] = p
    return list(by_name.values())


def get_profile(name: str | None) -> VoiceProfile | None:
    if not name:
        return None
    for p in list_profiles():
        if p.name == name:
            return p
    return None


def _config_active_name() -> str | None:
    return _load_json(CONFIG_PATH).get("active_voice")


def active_profile() -> VoiceProfile | None:
    """Currently selected profile, or None to use the legacy chain."""
    name = os.environ.get("TTS_PROFILE") or _config_active_name()
    return get_profile(name)


def set_active(name: str) -> bool:
    """Persist the active profile. Returns False if the name is unknown."""
    if get_profile(name) is None:
        return False
    data = _load_json(CONFIG_PATH)
    data["active_voice"] = name
    _save_json(CONFIG_PATH, data)
    return True


def clear_active() -> None:
    data = _load_json(CONFIG_PATH)
    data.pop("active_voice", None)
    _save_json(CONFIG_PATH, data)


def add_profile(profile: VoiceProfile) -> None:
    """Add or replace a user profile (persisted to config.json)."""
    data = _load_json(CONFIG_PATH)
    profiles = [p for p in (data.get("voice_profiles") or []) if p.get("name") != profile.name]
    profiles.append(profile.to_dict())
    data["voice_profiles"] = profiles
    _save_json(CONFIG_PATH, data)
