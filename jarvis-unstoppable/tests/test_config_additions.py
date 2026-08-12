"""Tests for the new config surface (STT, model tiers, voice, telemetry)."""
from app.config import Config


class TestSTTConfig:
    def test_stt_defaults(self, monkeypatch):
        for k in ("JARVIS_STT_MODEL", "JARVIS_STT_BEAM", "JARVIS_STT_LANGUAGE", "JARVIS_STT_COMPUTE"):
            monkeypatch.delenv(k, raising=False)
        assert Config.stt_model() == "base"
        assert Config.stt_beam_size() == 1
        assert Config.stt_language() == "en"
        assert Config.stt_compute_type() == "int8"

    def test_stt_language_auto(self, monkeypatch):
        monkeypatch.setenv("JARVIS_STT_LANGUAGE", "auto")
        assert Config.stt_language() is None

    def test_stt_beam_override(self, monkeypatch):
        monkeypatch.setenv("JARVIS_STT_BEAM", "5")
        assert Config.stt_beam_size() == 5


class TestModelTiers:
    def test_tiers(self, monkeypatch):
        for k in ("ANTHROPIC_MODEL", "ANTHROPIC_MODEL_STRONG", "ANTHROPIC_MODEL_FAST"):
            monkeypatch.delenv(k, raising=False)
        assert "haiku" in Config.anthropic_model_fast()
        assert Config.anthropic_model() == Config.anthropic_model_strong()

    def test_prompt_cache_default_true(self, monkeypatch):
        monkeypatch.delenv("ANTHROPIC_PROMPT_CACHE", raising=False)
        assert Config.prompt_cache_enabled() is True

    def test_telemetry_default_true(self, monkeypatch):
        monkeypatch.delenv("JARVIS_LLM_TELEMETRY", raising=False)
        assert Config.llm_telemetry_enabled() is True


class TestVoiceConfig:
    def test_elevenlabs_model_default(self, monkeypatch):
        monkeypatch.delenv("ELEVENLABS_MODEL", raising=False)
        assert Config.elevenlabs_model() == "eleven_turbo_v2_5"

    def test_openai_compat_model_default(self, monkeypatch):
        monkeypatch.delenv("OPENAI_COMPAT_MODEL", raising=False)
        assert Config.openai_compat_model() == "gpt-3.5-turbo"

    def test_tts_profile_none_default(self, monkeypatch):
        monkeypatch.delenv("TTS_PROFILE", raising=False)
        assert Config.tts_profile() is None
