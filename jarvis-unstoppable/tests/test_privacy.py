"""Tests for privacy module (redaction + audit)."""



def test_redact_email():
    from app.privacy.redaction import redact_pii
    text = "Send to john@example.com and jane@test.org please."
    result = redact_pii(text)
    assert "john@example.com" not in result
    assert "jane@test.org" not in result
    assert "[REDACTED-EMAIL]" in result


def test_redact_ssn():
    from app.privacy.redaction import redact_pii
    text = "SSN is 123-45-6789"
    result = redact_pii(text)
    assert "123-45-6789" not in result
    assert "[REDACTED-SSN]" in result


def test_redact_api_key():
    from app.privacy.redaction import redact_pii
    text = "API key: sk-abc123def456ghi789jkl012mno"
    result = redact_pii(text)
    assert "sk-abc123def456ghi789jkl012mno" not in result
    assert "[REDACTED-API_KEY]" in result


def test_redact_for_cloud_deep():
    from app.privacy.redaction import redact_for_cloud
    data = {
        "user": "john@example.com",
        "nested": {"ssn": "123-45-6789"},
        "list": ["contact jane@test.org"],
        "number": 42,
    }
    result = redact_for_cloud(data)
    assert "[REDACTED-EMAIL]" in result["user"]
    assert "[REDACTED-SSN]" in result["nested"]["ssn"]
    assert "[REDACTED-EMAIL]" in result["list"][0]
    assert result["number"] == 42


def test_classify_pii():
    from app.privacy.redaction import classify_pii
    text = "Email john@example.com, SSN 123-45-6789"
    findings = classify_pii(text)
    types = [f["type"] for f in findings]
    assert "EMAIL" in types
    assert "SSN" in types


def test_contains_sensitive_path():
    from app.privacy.redaction import contains_sensitive_path
    assert contains_sensitive_path("/home/user/.env")
    assert contains_sensitive_path("/home/user/.ssh/id_rsa")
    assert not contains_sensitive_path("/home/user/project/main.py")


def test_audit_log_roundtrip(tmp_path, monkeypatch):
    from app.privacy import audit
    log_path = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_LOG_PATH", log_path)
    monkeypatch.setattr(audit, "LOGS_DIR", tmp_path)

    audit.log_audit_event("test_event", action="test", detail="hello")
    audit.log_audit_event("test_event", action="test2", detail="world")

    entries = audit.get_audit_log(limit=10)
    assert len(entries) == 2
    assert entries[0]["action"] == "test2"  # newest first
    assert entries[1]["action"] == "test"


def test_audit_log_filter(tmp_path, monkeypatch):
    from app.privacy import audit
    log_path = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_LOG_PATH", log_path)
    monkeypatch.setattr(audit, "LOGS_DIR", tmp_path)

    audit.log_audit_event("alpha", action="a1")
    audit.log_audit_event("beta", action="b1")
    audit.log_audit_event("alpha", action="a2")

    alpha_entries = audit.get_audit_log(event_type="alpha")
    assert len(alpha_entries) == 2
    assert all(e["event_type"] == "alpha" for e in alpha_entries)


def test_audit_clear(tmp_path, monkeypatch):
    from app.privacy import audit
    log_path = tmp_path / "audit.jsonl"
    monkeypatch.setattr(audit, "AUDIT_LOG_PATH", log_path)
    monkeypatch.setattr(audit, "LOGS_DIR", tmp_path)

    audit.log_audit_event("test", action="x")
    assert audit.audit_log_size() > 0
    assert audit.clear_audit_log() is True
    assert audit.audit_log_size() == 0
