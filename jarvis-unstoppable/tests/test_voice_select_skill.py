"""Tests for the voice_select skill."""
import pytest

from app.audio.voices import registry
from app.skills.builtin.voice_select import VoiceSelectSkill


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.delenv("TTS_PROFILE", raising=False)


def test_list():
    r = VoiceSelectSkill().execute({"action": "list"})
    assert r["ok"] is True
    names = [p["name"] for p in r["profiles"]]
    assert "british" in names


def test_set_valid():
    r = VoiceSelectSkill().execute({"action": "set", "name": "system"})
    assert r["ok"] is True
    assert r["active"] == "system"
    assert registry.active_profile().name == "system"


def test_set_unknown():
    r = VoiceSelectSkill().execute({"action": "set", "name": "nope"})
    assert r["ok"] is False
    assert "available" in r


def test_set_requires_name():
    r = VoiceSelectSkill().execute({"action": "set"})
    assert r["ok"] is False
