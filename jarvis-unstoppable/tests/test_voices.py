"""Tests for the provider-agnostic voice engine, registry, and consent gate."""
import pytest

from app.audio.voices import engine, registry
from app.audio.voices.base import TTSBackend, VoiceProfile


class FakeBackend(TTSBackend):
    name = "fake"
    ext = "wav"

    def __init__(self):
        self.calls = 0

    def available(self):
        return True

    def synthesize(self, text, out_path, profile):
        self.calls += 1
        out_path.write_bytes(b"RIFFfake")
        return out_path


@pytest.fixture
def fake_engine(tmp_path, monkeypatch):
    fb = FakeBackend()
    monkeypatch.setattr(engine, "VOICE_CACHE", tmp_path)
    monkeypatch.setitem(engine._BACKENDS, "fake", fb)
    return fb


class TestVoiceProfile:
    def test_cache_key_deterministic(self):
        p = VoiceProfile(name="x", backend="fake", voice="v")
        assert p.cache_key("hello") == p.cache_key("hello")
        assert p.cache_key("hello") != p.cache_key("world")

    def test_cache_key_includes_settings(self):
        a = VoiceProfile(name="x", backend="elevenlabs", voice="v", model="m", settings={"stability": 0.5})
        b = VoiceProfile(name="x", backend="elevenlabs", voice="v", model="m", settings={"stability": 0.9})
        assert a.cache_key("hello") != b.cache_key("hello")

    def test_roundtrip_dict(self):
        p = VoiceProfile(
            name="x", backend="http", voice="v", model="m",
            settings={"url": "http://h"}, cloned_identity="", consented=False,
        )
        assert VoiceProfile.from_dict(p.to_dict()) == p


class TestEngine:
    def test_synthesize_and_cache(self, fake_engine):
        prof = VoiceProfile(name="t", backend="fake")
        p1 = engine.synthesize("hello there", prof)
        assert p1 is not None and p1.exists()
        assert fake_engine.calls == 1
        p2 = engine.synthesize("hello there", prof)  # cache hit, no re-synth
        assert p2 == p1
        assert fake_engine.calls == 1

    def test_empty_text_returns_none(self, fake_engine):
        assert engine.synthesize("", VoiceProfile(name="t", backend="fake")) is None

    def test_none_profile_returns_none(self, fake_engine):
        assert engine.synthesize("hi", None) is None

    def test_unknown_backend_returns_none(self, tmp_path, monkeypatch):
        monkeypatch.setattr(engine, "VOICE_CACHE", tmp_path)
        assert engine.synthesize("hi", VoiceProfile(name="t", backend="nope")) is None

    def test_consent_gate_blocks_unconsented_clone(self, fake_engine):
        prof = VoiceProfile(name="clone", backend="fake", cloned_identity="Some Person")
        assert engine.synthesize("hi", prof) is None
        assert fake_engine.calls == 0

    def test_consent_gate_allows_consented_clone(self, fake_engine):
        prof = VoiceProfile(
            name="clone", backend="fake", cloned_identity="Some Person", consented=True
        )
        assert engine.synthesize("hi", prof) is not None
        assert fake_engine.calls == 1


class TestRegistry:
    @pytest.fixture(autouse=True)
    def isolate_config(self, tmp_path, monkeypatch):
        monkeypatch.setattr(registry, "CONFIG_PATH", tmp_path / "config.json")
        monkeypatch.delenv("TTS_PROFILE", raising=False)

    def test_builtins_present(self):
        names = {p.name for p in registry.list_profiles()}
        assert {"british", "local-us", "system"} <= names

    def test_active_none_by_default(self):
        assert registry.active_profile() is None

    def test_set_and_get_active(self):
        assert registry.set_active("british") is True
        ap = registry.active_profile()
        assert ap is not None and ap.name == "british"

    def test_set_unknown_returns_false(self):
        assert registry.set_active("nope") is False

    def test_env_override_wins(self, monkeypatch):
        monkeypatch.setenv("TTS_PROFILE", "system")
        ap = registry.active_profile()
        assert ap is not None and ap.name == "system"

    def test_add_user_profile(self):
        registry.add_profile(
            VoiceProfile(name="myclone", backend="http", settings={"url": "http://x"})
        )
        assert registry.get_profile("myclone") is not None
