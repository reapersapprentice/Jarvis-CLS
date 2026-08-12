"""Tests for app.settings_service (headless, no network / models)."""
from __future__ import annotations

from pathlib import Path

import pytest

from app import settings_service
from app.audio.voices import registry
from app.audio.voices.base import VoiceProfile


@pytest.fixture
def cfg_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point both settings_service and the voice registry at a temp config."""
    path = tmp_path / "config.json"
    monkeypatch.setattr(settings_service, "CONFIG_PATH", path)
    monkeypatch.setattr(registry, "CONFIG_PATH", path)
    return path


def test_get_toggles_defaults_false(cfg_path: Path) -> None:
    toggles = settings_service.get_toggles()
    assert set(toggles) == set(settings_service.TOGGLE_KEYS)
    assert all(value is False for value in toggles.values())


def test_set_toggle_roundtrip_persists(cfg_path: Path) -> None:
    assert settings_service.set_toggle("network_tools", True) is True
    assert settings_service.get_toggles()["network_tools"] is True
    # Persisted to the temp CONFIG_PATH.
    assert cfg_path.exists()
    # A fresh read still reflects the change.
    assert settings_service.set_toggle("network_tools", False) is True
    assert settings_service.get_toggles()["network_tools"] is False


def test_set_toggle_fails_closed_on_write_error(
    cfg_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom(*a, **k):
        raise OSError("read-only")

    monkeypatch.setattr(settings_service, "_save_json", _boom)
    assert settings_service.set_toggle("network_tools", True) is False


def test_set_active_voice_fails_closed_on_persist_error(
    cfg_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom(name):
        raise OSError("read-only")

    monkeypatch.setattr(registry, "set_active", _boom)
    assert settings_service.set_active_voice("british") is False


def test_set_toggle_rejects_unknown_key(cfg_path: Path) -> None:
    assert settings_service.set_toggle("bridge_token", True) is False
    assert settings_service.set_toggle("does_not_exist", True) is False
    assert not cfg_path.exists()  # nothing persisted for a rejected key


def test_list_voice_profiles_includes_builtins(cfg_path: Path) -> None:
    profiles = settings_service.list_voice_profiles()
    names = {p["name"] for p in profiles}
    assert {"british", "local-us", "system"} <= names
    assert all(isinstance(p, dict) for p in profiles)


def test_get_active_voice_none_by_default(
    cfg_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TTS_PROFILE", raising=False)
    assert settings_service.get_active_voice() is None


def test_set_active_voice_valid(cfg_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TTS_PROFILE", raising=False)
    assert settings_service.set_active_voice("british") is True
    assert settings_service.get_active_voice() == "british"


def test_set_active_voice_invalid(cfg_path: Path) -> None:
    assert settings_service.set_active_voice("nonexistent") is False
    assert settings_service.set_active_voice("") is False


def test_set_active_voice_refuses_uncomsented_clone(
    cfg_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TTS_PROFILE", raising=False)
    registry.add_profile(
        VoiceProfile(
            name="famous-clone",
            backend="elevenlabs",
            voice="xyz",
            cloned_identity="Real Person",
            consented=False,
        )
    )
    # Refused without consent, and nothing is selected.
    assert settings_service.set_active_voice("famous-clone") is False
    assert settings_service.get_active_voice() is None
    # Consent flips the decision.
    registry.add_profile(
        VoiceProfile(
            name="famous-clone",
            backend="elevenlabs",
            voice="xyz",
            cloned_identity="Real Person",
            consented=True,
        )
    )
    assert settings_service.set_active_voice("famous-clone") is True
    assert settings_service.get_active_voice() == "famous-clone"


def test_snapshot_keys(cfg_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TTS_PROFILE", raising=False)
    settings_service.set_toggle("system_tools", True)
    snap = settings_service.snapshot()
    assert set(snap) == {"toggles", "active_voice", "owner_phone", "owner_phone_display",
                         "model_tiers", "retrieval"}
    assert snap["toggles"]["system_tools"] is True
    assert set(snap["model_tiers"]) == {"strong", "fast"}
    assert set(snap["retrieval"]) == {"hybrid_retrieval", "rerank", "embeddings_model"}
    assert isinstance(snap["retrieval"]["hybrid_retrieval"], bool)
    assert snap["active_voice"] is None


def test_behavior_flags_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.config as cfg
    path = tmp_path / "config.json"
    monkeypatch.setattr(settings_service, "CONFIG_PATH", path)
    monkeypatch.setattr(cfg, "CONFIG_PATH", path)
    for env in ("JARVIS_WAKE_WORD", "JARVIS_HYBRID_RETRIEVAL", "JARVIS_VISION_ENABLED",
                "JARVIS_RERANK", "JARVIS_NATIVE_TOOLS", "JARVIS_PROACTIVE", "JARVIS_STREAM_TTS"):
        monkeypatch.delenv(env, raising=False)
    flags = settings_service.get_flags()
    assert set(flags) == set(settings_service.BEHAVIOR_FLAGS)
    assert flags["wake_word"] is True and flags["rerank"] is False  # defaults
    assert settings_service.set_flag("rerank", True) is True
    assert settings_service.get_flags()["rerank"] is True  # persisted + read back
    assert settings_service.set_flag("wake_word", False) is True
    assert settings_service.get_flags()["wake_word"] is False
    assert settings_service.set_flag("bogus", True) is False  # fail-closed
    assert set(settings_service.flag_labels()) == set(settings_service.BEHAVIOR_FLAGS)
