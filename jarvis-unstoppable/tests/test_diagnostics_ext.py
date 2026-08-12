"""Tests for the extended run_diagnostics checks."""
from app.resilience.manager import run_diagnostics


def test_diagnostics_has_new_checks():
    r = run_diagnostics()
    checks = r["checks"]
    assert "retrieval" in checks
    assert "llm_telemetry" in checks
    assert checks["retrieval"]["ok"] is True
    assert "embeddings_model" in checks["retrieval"]
    # tts check now reports voice backends
    assert "backends" in checks["tts"]
    assert isinstance(checks["tts"]["backends"], dict)
