"""Tests for LLM call telemetry."""
import pytest

from app.llm import telemetry


def _patch(tmp_path, monkeypatch, enabled=True):
    monkeypatch.setattr(telemetry, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(telemetry, "TELEMETRY_PATH", tmp_path / "t.jsonl")
    monkeypatch.setenv("JARVIS_LLM_TELEMETRY", "true" if enabled else "false")
    telemetry.reset()


class TestTelemetry:
    def test_record_and_summary(self, tmp_path, monkeypatch):
        _patch(tmp_path, monkeypatch)
        telemetry.record("m1", 100.0, True, "AnthropicAdapter",
                          prompt_tokens=10, completion_tokens=5)
        telemetry.record("m1", 300.0, True, "AnthropicAdapter")
        telemetry.record("m2", 50.0, False, "OllamaAdapter", fallback=True)
        s = telemetry.summary()
        assert s["calls"] == 3
        assert s["failures"] == 1
        assert s["fallbacks"] == 1
        assert s["prompt_tokens"] == 10
        assert s["completion_tokens"] == 5
        assert s["avg_ms"] == pytest.approx((100 + 300 + 50) / 3, rel=1e-3)
        assert s["by_model"]["m1"]["calls"] == 2
        assert (tmp_path / "t.jsonl").exists()

    def test_disabled_records_nothing(self, tmp_path, monkeypatch):
        _patch(tmp_path, monkeypatch, enabled=False)
        telemetry.record("m", 1.0, True, "X")
        assert telemetry.summary()["calls"] == 0
