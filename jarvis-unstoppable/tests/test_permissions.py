from app.constants import RiskTier
from app.permissions import audit_log, requires_confirmation, tier_allowed


def test_read_only_allowed():
    assert tier_allowed(RiskTier.READ_ONLY) is True


def test_requires_confirmation():
    assert requires_confirmation(RiskTier.READ_ONLY) is False
    assert requires_confirmation(RiskTier.SYSTEM_CONTROL) is True
    assert requires_confirmation(RiskTier.WRITES_FILES) is True


def test_audit_log_no_raise(monkeypatch, tmp_path):
    import app.permissions as perm
    monkeypatch.setattr(perm, "AUDIT_LOG_PATH", tmp_path / "audit.jsonl")
    audit_log("time_date", {}, {"result": "ok"}, 10.0, False)
    assert (tmp_path / "audit.jsonl").exists()
