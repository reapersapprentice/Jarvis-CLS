"""Tests for new JARVIS platform skills."""
import json
from pathlib import Path

# ---- Email Draft ----

def test_email_draft_creates_file(tmp_path, monkeypatch):
    import app.skills.builtin.email_draft as mod
    monkeypatch.setattr(mod, "DRAFTS_DIR", tmp_path)

    skill = mod.EmailDraftSkill()
    result = skill.execute({
        "to": "test@example.com",
        "subject": "Test Subject",
        "body": "Hello world",
    })
    assert result["ok"] is True
    assert result["draft_id"].endswith(".json")
    draft_path = tmp_path / result["draft_id"]
    assert draft_path.exists()
    with open(draft_path) as f:
        data = json.load(f)
    assert data["to"] == "test@example.com"
    assert data["status"] == "draft"


def test_email_draft_missing_fields():
    from app.skills.builtin.email_draft import EmailDraftSkill
    skill = EmailDraftSkill()
    assert "error" in skill.execute({"subject": "x", "body": "y"})  # missing to
    assert "error" in skill.execute({"to": "a@b.c", "body": "y"})  # missing subject
    assert "error" in skill.execute({"to": "a@b.c", "subject": "x"})  # missing body


def test_email_draft_list(tmp_path, monkeypatch):
    import app.skills.builtin.email_draft as mod
    monkeypatch.setattr(mod, "DRAFTS_DIR", tmp_path)

    skill = mod.EmailDraftSkill()
    skill.execute({"to": "a@b.c", "subject": "S1", "body": "B1"})
    skill.execute({"to": "x@y.z", "subject": "S2", "body": "B2"})
    result = skill.execute({"action": "list"})
    assert result["ok"] is True
    assert result["count"] == 2


def test_email_draft_delete(tmp_path, monkeypatch):
    import app.skills.builtin.email_draft as mod
    monkeypatch.setattr(mod, "DRAFTS_DIR", tmp_path)

    skill = mod.EmailDraftSkill()
    r = skill.execute({"to": "a@b.c", "subject": "S", "body": "B"})
    draft_id = r["draft_id"]
    del_result = skill.execute({"action": "delete", "draft_id": draft_id})
    assert del_result["ok"] is True
    assert not (tmp_path / draft_id).exists()


# ---- Email Send ----

def test_email_send_requires_smtp():
    from app.skills.builtin.email_send import EmailSendSkill
    skill = EmailSendSkill()
    result = skill.execute({"to": "a@b.c", "subject": "S", "body": "B"})
    # Should fail without SMTP config
    assert "error" in result
    assert "SMTP" in result["error"]


# ---- Calendar Write ----

def test_calendar_write_creates_ics(tmp_path, monkeypatch):
    import app.skills.builtin.calendar_write as mod
    monkeypatch.setattr(mod, "DRAFTS_DIR", tmp_path)

    skill = mod.CalendarWriteSkill()
    result = skill.execute({
        "title": "Team Meeting",
        "start": "2026-03-10T14:00",
        "duration_minutes": 30,
    })
    assert result["ok"] is True
    path = Path(result["path"])
    assert path.exists()
    content = path.read_text()
    assert "BEGIN:VCALENDAR" in content
    assert "Team Meeting" in content


def test_calendar_write_missing_fields():
    from app.skills.builtin.calendar_write import CalendarWriteSkill
    skill = CalendarWriteSkill()
    assert "error" in skill.execute({"start": "2026-03-10T14:00"})  # no title
    assert "error" in skill.execute({"title": "Test"})  # no start


# ---- Comms Draft ----

def test_comms_draft(tmp_path, monkeypatch):
    import app.skills.builtin.comms_draft as mod
    monkeypatch.setattr(mod, "DRAFTS_DIR", tmp_path)

    skill = mod.CommsDraftSkill()
    result = skill.execute({
        "type": "memo",
        "subject": "Q1 Review",
        "body": "Quarterly summary...",
        "to": "engineering team",
    })
    assert result["ok"] is True
    assert result["type"] == "memo"


def test_comms_draft_invalid_type():
    from app.skills.builtin.comms_draft import CommsDraftSkill
    skill = CommsDraftSkill()
    result = skill.execute({"type": "invalid", "subject": "S", "body": "B"})
    assert "error" in result


# ---- Briefing ----

def test_briefing_generates():
    from app.skills.builtin.briefing import BriefingSkill
    skill = BriefingSkill()
    result = skill.execute({"type": "system"})
    assert result["ok"] is True
    assert "Briefing" in result["briefing"]
    assert "System Status" in result["briefing"]


def test_briefing_morning():
    from app.skills.builtin.briefing import BriefingSkill
    skill = BriefingSkill()
    result = skill.execute({"type": "morning"})
    assert result["ok"] is True
    assert "Sir" in result["briefing"]


# ---- Background Task ----

def test_background_task_list():
    from app.skills.builtin.background_task import BackgroundTaskSkill
    skill = BackgroundTaskSkill()
    result = skill.execute({"action": "list"})
    assert result["ok"] is True
    assert "tasks" in result


# ---- Expert Consult ----

def test_expert_consult_list_domains():
    from app.skills.builtin.expert_consult import ExpertConsultSkill
    skill = ExpertConsultSkill()
    result = skill.execute({"action": "list_domains"})
    assert result["ok"] is True
    assert result["count"] == 14


def test_expert_consult_detect():
    from app.skills.builtin.expert_consult import ExpertConsultSkill
    skill = ExpertConsultSkill()
    result = skill.execute({"action": "detect", "query": "debug the server crash"})
    assert result["ok"] is True
    assert len(result["detected_domains"]) > 0


def test_expert_consult_explicit_domain():
    from app.skills.builtin.expert_consult import ExpertConsultSkill
    skill = ExpertConsultSkill()
    result = skill.execute({
        "action": "consult",
        "query": "how to harden the server",
        "domain": "cybersecurity",
    })
    assert result["ok"] is True
    assert "Cybersecurity" in str(result["domains"])


# ---- Protocol Run ----

def test_protocol_run_list():
    from app.skills.builtin.protocol_run import ProtocolRunSkill
    skill = ProtocolRunSkill()
    result = skill.execute({"action": "list"})
    assert result["ok"] is True
    assert "protocols" in result


# ---- Device Scan ----

def test_device_scan_disabled():
    from app.skills.builtin.device_scan import DeviceScanSkill
    skill = DeviceScanSkill()
    result = skill.execute({"action": "list"})
    # Should fail since device bridge is disabled by default
    assert "error" in result
    assert "Device bridge disabled" in result["error"]
