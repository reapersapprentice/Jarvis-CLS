"""Regression tests for the audit-driven security/correctness fixes."""
import os
import sys

import pytest


def test_notes_read_rejects_traversal():
    from app.skills.builtin.notes import NotesReadSkill
    r = NotesReadSkill().execute({"action": "read", "title": "../../etc/passwd"})
    assert "error" in r and "content" not in r


def test_notes_write_rejects_traversal():
    from app.skills.builtin.notes import NotesWriteSkill
    r = NotesWriteSkill().execute({"title": "../../tmp/evil", "content": "x"})
    assert "error" in r and "ok" not in r


def test_calendar_rejects_path_outside_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("JARVIS_CALENDAR_DIR", str(tmp_path))
    from app.skills.builtin.calendar_ics import CalendarIcsSkill
    r = CalendarIcsSkill().execute({"action": "upcoming", "path": "/etc/hosts"})
    assert r.get("ok") is False
    assert "outside" in r.get("error", "")


def test_research_workspace_rejects_traversal():
    from app.skills.builtin.research_mode import _workspace_path
    with pytest.raises(ValueError):
        _workspace_path("../../etc/evil")
    with pytest.raises(ValueError):
        _workspace_path("a/b")


def test_app_control_prefix_bypass_rejected():
    from app.skills.builtin.app_control_safe import AppControlSafeSkill
    r = AppControlSafeSkill().execute({"path": "/ApplicationsHack/malware.app"})
    assert "error" in r and "ok" not in r
    if sys.platform == "darwin":
        assert "allowlist" in r["error"].lower()


def test_confirm_rejects_affirm_with_negation():
    from app.permissions import confirm_tool_call, request_confirmation
    cid, code = request_confirmation("tool", {})
    assert confirm_tool_call(cid, "yes, I disagree", code) is False


def test_confirm_accepts_plain_yes_with_code():
    from app.permissions import confirm_tool_call, request_confirmation
    cid, code = request_confirmation("tool", {})
    assert confirm_tool_call(cid, "yes", code) is True


def test_confirm_rejects_wrong_code():
    from app.permissions import confirm_tool_call, request_confirmation
    cid, code = request_confirmation("tool", {})
    assert confirm_tool_call(cid, "yes", "ZZZZ" if code != "ZZZZ" else "AAAA") is False


def test_math_zero_division_returns_error():
    from app.skills.builtin.math_eval_safe import MathEvalSafeSkill
    r = MathEvalSafeSkill().execute({"expression": "10/0"})
    assert "error" in r and "result" not in r


def test_math_rejects_non_numeric_constant():
    from app.skills.builtin.math_eval_safe import MathEvalSafeSkill
    assert "error" in MathEvalSafeSkill().execute({"expression": "None + 5"})


def test_math_rejects_bool_constant():
    from app.skills.builtin.math_eval_safe import MathEvalSafeSkill
    assert "error" in MathEvalSafeSkill().execute({"expression": "True + 1"})


def test_notes_write_rejects_symlink_escape(tmp_path, monkeypatch):
    import app.skills.builtin.notes as notes
    nd = tmp_path / "notes"
    nd.mkdir()
    outside = tmp_path / "outside.txt"
    os.symlink(outside, nd / "evil.md")  # pre-planted symlink escaping NOTES_DIR
    monkeypatch.setattr(notes, "NOTES_DIR", nd)
    r = notes.NotesWriteSkill().execute({"title": "evil", "content": "x"})
    assert "error" in r
    assert not outside.exists()  # write must not follow the symlink


def test_research_workspace_rejects_symlink(tmp_path, monkeypatch):
    import app.skills.builtin.research_mode as rm
    ws = tmp_path / "ws"
    ws.mkdir()
    os.symlink(tmp_path / "elsewhere", ws / "evil")
    monkeypatch.setattr(rm, "WORKSPACES_DIR", ws)
    with pytest.raises(ValueError):
        rm._workspace_path("evil")


def test_email_still_redacted():
    from app.privacy.redaction import redact_pii
    out = redact_pii("contact me at john.doe@example.com please")
    assert "john.doe@example.com" not in out


def test_imap_query_quotes_escaped():
    # The search query must be escaped so it cannot break out of the IMAP string.
    import app.skills.builtin.inbox_reader as ib

    captured = {}

    class FakeConn:
        def search(self, charset, query):
            captured["query"] = query
            return ("OK", [b""])

    ib.InboxReaderSkill()._search(FakeConn(), 'x" UNSEEN', 5)
    assert '\\"' in captured["query"]  # the injected quote was escaped


# --- emergency-triage round: AppleScript / SSRF / ICS injection ---

def test_capture_window_rejects_unsafe_app_name(monkeypatch):
    import app.vision.capture as cap
    ran = {"subprocess": False}
    monkeypatch.setattr(cap.subprocess, "run",
                        lambda *a, **k: ran.__setitem__("subprocess", True))
    monkeypatch.setattr(cap, "capture_screen", lambda: "FALLBACK")
    evil = 'Safari" \n do shell script "touch /tmp/pwn" \n tell app "'
    assert cap.capture_window(evil) == "FALLBACK"
    assert ran["subprocess"] is False  # osascript never invoked with the payload
    assert cap._SAFE_APP_NAME.match("Google Chrome")
    assert not cap._SAFE_APP_NAME.match('a"b')
    assert not cap._SAFE_APP_NAME.match("a\nb")


def test_web_readonly_blocks_internal_addresses():
    from app.skills.builtin.web_readonly import WebReadonlySkill, _safe_url
    for bad in (
        "http://127.0.0.1:8765/health",
        "http://localhost/",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.10/",
        "http://10.0.0.5/",
        "http://[::1]/",
        "file:///etc/passwd",
    ):
        assert _safe_url(bad) is False, bad
    r = WebReadonlySkill().execute({"url": "http://127.0.0.1:8765/"})
    assert "error" in r  # refused without a network call


def test_web_readonly_allows_public_blocks_rebind(monkeypatch):
    import app.skills.builtin.web_readonly as w
    monkeypatch.setattr(w.socket, "getaddrinfo",
                        lambda h, p: [(2, 1, 6, "", ("93.184.216.34", 0))])
    assert w._safe_url("https://example.com/") is True
    monkeypatch.setattr(w.socket, "getaddrinfo",
                        lambda h, p: [(2, 1, 6, "", ("127.0.0.1", 0))])
    assert w._safe_url("https://rebind.example/") is False


def test_calendar_ics_injection_escaped():
    from datetime import datetime

    from app.skills.builtin.calendar_write import CalendarWriteSkill
    ics = CalendarWriteSkill()._build_ics(
        "uid-1",
        "Meeting\r\nSUMMARY:INJECTED\r\nX-EVIL:1",
        datetime(2026, 1, 1, 9, 0, 0),
        datetime(2026, 1, 1, 10, 0, 0),
        "",
        "desc\nBEGIN:VALARM",
        "",
    )
    assert "\r\nX-EVIL:1" not in ics
    assert "\r\nSUMMARY:INJECTED" not in ics
    assert "\r\nBEGIN:VALARM" not in ics
    assert "SUMMARY:Meeting\\nSUMMARY:INJECTED\\nX-EVIL:1" in ics
