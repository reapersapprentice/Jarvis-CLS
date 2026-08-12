"""Tests for the new retrieval/embeddings/native-tools config surface."""
from app.config import Config
from app.skills.builtin.llm_stats import LLMStatsSkill


class TestRetrievalConfig:
    def test_embeddings_defaults(self, monkeypatch):
        monkeypatch.delenv("JARVIS_EMBEDDINGS_MODEL", raising=False)
        monkeypatch.delenv("JARVIS_EMBEDDINGS_DIM", raising=False)
        assert Config.embeddings_model() == "all-MiniLM-L6-v2"
        assert Config.embeddings_dim() == 384

    def test_hybrid_default_false(self, monkeypatch):
        monkeypatch.delenv("JARVIS_HYBRID_RETRIEVAL", raising=False)
        assert Config.hybrid_retrieval_enabled() is False

    def test_native_tools_default_false(self, monkeypatch):
        monkeypatch.delenv("JARVIS_NATIVE_TOOLS", raising=False)
        assert Config.native_tool_use_enabled() is False


class TestLLMStatsSkill:
    def test_returns_summary(self):
        r = LLMStatsSkill().execute({})
        assert r["ok"] is True
        assert "calls" in r["summary"]
