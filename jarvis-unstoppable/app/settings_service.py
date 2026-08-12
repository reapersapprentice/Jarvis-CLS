"""Non-UI settings API over ~/.jarvis/config.json.

A future PySide6 settings panel (or any headless caller) uses this module to
read and mutate the small set of user-facing toggles and the active voice
profile without importing GUI code. Everything here is import-safe and fails
closed: unknown keys, unknown profiles, and missing dependencies return
False / None / an ``{"error": ...}`` payload instead of raising.

Persistence goes through :func:`app.config._load_json` / ``_save_json`` against
:data:`app.config.CONFIG_PATH`, so it stays consistent with the rest of the app.
Tests monkeypatch ``CONFIG_PATH`` here and in ``app.audio.voices.registry`` to a
temp file.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from app.config import CONFIG_PATH, Config, _load_json, _save_json

# User-facing boolean toggles, mirroring Config.set_toggle's allow-list.
TOGGLE_KEYS: tuple[str, ...] = (
    "network_tools",
    "system_tools",
    "file_write_tools",
    "push_to_talk",
    "communications_enabled",
)

# Behavior flags persisted to config.json and read via Config._flag (env still
# wins). These apply at next launch. Maps key -> (config.json key, live getter, label).
BEHAVIOR_FLAGS: dict[str, tuple[str, Callable[[], bool], str]] = {
    "wake_word": ("wake_word", Config.wake_word_enabled, 'Wake word ("Hey Jarvis")'),
    "stream_tts": ("stream_tts", Config.stream_tts, "Streaming speech"),
    "proactive_mode": ("proactive_mode", Config.proactive_mode, "Proactive ambient agent"),
    "vision_enabled": ("vision_enabled", Config.vision_enabled, "Screen vision (opt-in)"),
    "native_tools": ("native_tools", Config.native_tool_use_enabled, "Native tool use"),
    "hybrid_retrieval": ("hybrid_retrieval", Config.hybrid_retrieval_enabled, "Hybrid retrieval"),
    "rerank": ("rerank", Config.rerank_enabled, "Rerank results"),
}


def get_flags() -> dict[str, bool]:
    """Current effective value of each behavior flag."""
    out: dict[str, bool] = {}
    for key, (_cfg, getter, _label) in BEHAVIOR_FLAGS.items():
        try:
            out[key] = bool(getter())
        except Exception:
            out[key] = False
    return out


def flag_labels() -> dict[str, str]:
    return {k: v[2] for k, v in BEHAVIOR_FLAGS.items()}


def set_flag(key: str, value: bool) -> bool:
    """Persist a behavior flag to config.json. Returns False for unknown keys."""
    if key not in BEHAVIOR_FLAGS:
        return False
    data = _load_json(CONFIG_PATH)
    data[BEHAVIOR_FLAGS[key][0]] = bool(value)
    try:
        _save_json(CONFIG_PATH, data)
    except OSError:
        return False
    return True


def get_toggles() -> dict[str, bool]:
    """Current value of every known toggle (defaulting to False when unset)."""
    data = _load_json(CONFIG_PATH)
    return {key: bool(data.get(key, False)) for key in TOGGLE_KEYS}


def set_toggle(key: str, value: bool) -> bool:
    """Persist a single toggle. Returns False for unknown keys (fail closed)."""
    if key not in TOGGLE_KEYS:
        return False
    data = _load_json(CONFIG_PATH)
    data[key] = bool(value)
    try:
        _save_json(CONFIG_PATH, data)
    except OSError:
        return False  # fail closed on unwritable config
    return True


def list_voice_profiles() -> list[dict[str, Any]]:
    """All available voice profiles as plain dicts. Empty on any failure."""
    try:
        from app.audio.voices import registry
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for profile in registry.list_profiles():
        try:
            out.append(profile.to_dict())
        except Exception:
            continue
    return out


def get_active_voice() -> str | None:
    """Name of the active voice profile, or None when using the legacy chain."""
    try:
        from app.audio.voices import registry
    except Exception:
        return None
    profile = registry.active_profile()
    return profile.name if profile is not None else None


def set_active_voice(name: str) -> bool:
    """Select a voice profile by name.

    Fails closed by returning False when the name is unknown or when the
    profile clones a real person (``cloned_identity`` set) without consent.
    """
    if not name:
        return False
    try:
        from app.audio.voices import registry
    except Exception:
        return False
    profile = registry.get_profile(name)
    if profile is None:
        return False
    if getattr(profile, "cloned_identity", None) and not getattr(profile, "consented", False):
        return False
    try:
        return registry.set_active(name)
    except Exception:
        return False  # fail closed on persistence error


def format_phone(digits: str) -> str:
    """Human-readable rendering of a stored digit string. Non-US shapes pass
    through as the raw digits."""
    d = re.sub(r"\D", "", digits or "")
    if len(d) == 10:
        return f"({d[0:3]}) {d[3:6]}-{d[6:]}"
    if len(d) == 11 and d[0] == "1":
        return f"+1 ({d[1:4]}) {d[4:7]}-{d[7:]}"
    return d


def get_owner_phone() -> str:
    """The owner's phone number as stored (digits only). Empty when unset."""
    return str(_load_json(CONFIG_PATH).get("owner_phone", "") or "")


def set_owner_phone(phone: str) -> str:
    """Persist the owner's phone number (digits only). Returns the stored digits.
    This is an identity/contact field only — the app has no telephony (it does
    not send SMS or place calls)."""
    digits = re.sub(r"\D", "", phone or "")
    data = _load_json(CONFIG_PATH)
    data["owner_phone"] = digits
    _save_json(CONFIG_PATH, data)
    return digits


def snapshot() -> dict[str, Any]:
    """A read-only view for a settings panel: toggles, active voice, tiers, flags."""
    phone = get_owner_phone()
    return {
        "toggles": get_toggles(),
        "active_voice": get_active_voice(),
        "owner_phone": phone,
        "owner_phone_display": format_phone(phone),
        "model_tiers": {
            "strong": Config.anthropic_model_strong(),
            "fast": Config.anthropic_model_fast(),
        },
        "retrieval": {
            "hybrid_retrieval": Config.hybrid_retrieval_enabled(),
            "rerank": Config.rerank_enabled(),
            "embeddings_model": Config.embeddings_model(),
        },
    }
