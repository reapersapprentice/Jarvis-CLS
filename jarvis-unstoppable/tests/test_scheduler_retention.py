"""Tests for capture retention wiring in the scheduler (gating + config)."""
import app.bridge.ingest.store as store
import app.config as cfg
import app.scheduler as sched


def test_retention_disabled_by_default(monkeypatch):
    monkeypatch.setattr(cfg.Config, "capture_retention_days", staticmethod(lambda: 0))
    monkeypatch.setattr(cfg.Config, "capture_max_total_bytes", staticmethod(lambda: 0))
    monkeypatch.setattr(sched, "_last_capture_prune", 0.0)
    assert sched.maybe_prune_captures(now=10_000.0) is None


def test_retention_interval_gated_and_args(monkeypatch):
    calls = {"n": 0}
    captured: dict = {}

    def _stub(**kw):
        calls["n"] += 1
        captured.update(kw)
        return {"removed": 0, "freed_bytes": 0}

    monkeypatch.setattr(cfg.Config, "capture_retention_days", staticmethod(lambda: 7))
    monkeypatch.setattr(cfg.Config, "capture_max_total_bytes", staticmethod(lambda: 0))
    monkeypatch.setattr(store, "prune_captures", _stub)
    monkeypatch.setattr(sched, "_last_capture_prune", 0.0)

    # First call within the interval window runs and passes age (days->seconds).
    r1 = sched.maybe_prune_captures(now=10_000.0)
    assert r1 is not None and calls["n"] == 1
    assert captured["max_age_seconds"] == 7 * 86400 and captured["max_total_bytes"] is None

    # A tick shortly after is gated out (no second prune).
    assert sched.maybe_prune_captures(now=10_100.0) is None and calls["n"] == 1

    # Past the interval it runs again.
    r3 = sched.maybe_prune_captures(now=10_000.0 + sched._CAPTURE_PRUNE_INTERVAL + 1)
    assert r3 is not None and calls["n"] == 2


def test_retention_size_only(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(cfg.Config, "capture_retention_days", staticmethod(lambda: 0))
    monkeypatch.setattr(cfg.Config, "capture_max_total_bytes", staticmethod(lambda: 5_000_000))
    monkeypatch.setattr(store, "prune_captures",
                        lambda **kw: captured.update(kw) or {"removed": 0, "freed_bytes": 0})
    monkeypatch.setattr(sched, "_last_capture_prune", 0.0)
    assert sched.maybe_prune_captures(now=50_000.0) is not None
    assert captured["max_age_seconds"] is None and captured["max_total_bytes"] == 5_000_000
