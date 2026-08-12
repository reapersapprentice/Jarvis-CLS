"""Tests for the live control dashboard endpoints."""
import threading

import pytest
from fastapi.testclient import TestClient

import app.memory.sqlite_store as ss
import app.pipeline as pipeline
from app.bridge.api import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(ss, "DB_PATH", tmp_path / "t.db")
    ss._local = threading.local()
    ss.ensure_schema()
    from app.skills import register_all
    register_all()  # populate the skill registry as the running app does
    return TestClient(create_app())


def test_dashboard_page_html(client):
    r = client.get("/dashboard")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "JARVIS" in r.text and "/dashboard/conversation" in r.text and "/dashboard/skills" in r.text


def test_dashboard_data_json_and_no_secrets(client):
    from app.bridge.auth import get_token
    r = client.get("/dashboard/data")
    assert r.status_code == 200
    body = r.json()
    for k in ("bridge_running", "skills", "world_state", "captures", "backends", "uptime_s"):
        assert k in body
    assert get_token() not in r.text  # open endpoint must not leak the token


def test_dashboard_skills_catalog(client):
    r = client.get("/dashboard/skills")
    assert r.status_code == 200
    skills = r.json()["skills"]
    assert len(skills) >= 40
    s = skills[0]
    for k in ("name", "description", "risk_tier", "args_schema", "category"):
        assert k in s


def test_dashboard_conversation_and_activity(client):
    ss.add_utterance("user", "hello")
    ss.add_utterance("assistant", "hi there")
    conv = client.get("/dashboard/conversation?limit=10").json()["messages"]
    assert any(m["role"] == "user" and m["text"] == "hello" for m in conv)
    act = client.get("/dashboard/activity?limit=10")
    assert act.status_code == 200 and "events" in act.json()


def test_dashboard_ask_runs_brain(client, monkeypatch):
    monkeypatch.setattr(pipeline, "respond_sync", lambda text, confidence=1.0: f"echo:{text}")
    r = client.post("/dashboard/ask", json={"text": "ping"})
    assert r.status_code == 200 and r.json()["reply"] == "echo:ping"


def test_dashboard_invoke_readonly_skill(client):
    r = client.post("/dashboard/invoke", json={"name": "time_date", "args": {}})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and isinstance(body["result"], dict)


def test_dashboard_invoke_unknown_skill_is_error_not_crash(client):
    r = client.post("/dashboard/invoke", json={"name": "does_not_exist", "args": {}})
    assert r.status_code == 200
    # dispatch returns a structured result (or the endpoint reports ok:false) — never a 500.
    assert "ok" in r.json()


def test_dashboard_options_get_and_toggle(client):
    o = client.get("/dashboard/options").json()
    assert "snapshot" in o and "toggles" in o["snapshot"] and "toggle_help" in o
    keys = list(o["snapshot"]["toggles"].keys())
    if keys:
        k = keys[0]
        cur = o["snapshot"]["toggles"][k]
        r = client.post("/dashboard/options", json={"toggle": k, "value": not cur})
        assert r.status_code == 200 and r.json()["snapshot"]["toggles"][k] == (not cur)


def test_dashboard_loopback_gate_blocks_remote_when_bound_public(client, monkeypatch):
    # When the bridge is bound to 0.0.0.0, a non-loopback client is refused.
    import app.config as cfg
    monkeypatch.setattr(cfg.Config, "bridge_host", staticmethod(lambda: "0.0.0.0"))
    r = client.get("/dashboard/skills", headers={}, )
    # TestClient reports client host "testclient", which is allow-listed; simulate a
    # foreign host via the dependency directly.
    from fastapi import HTTPException

    from app.bridge.dashboard import require_localhost

    class _Req:
        headers: dict = {}

        class client:  # noqa: N801
            host = "10.0.0.9"
    try:
        require_localhost(_Req())
        raised = False
    except HTTPException as e:
        raised = e.status_code == 403
    assert raised
    assert r.status_code == 200  # testclient host is loopback-equivalent


def test_dashboard_forbidden_origin_rejected(client):
    # A cross-origin caller (malicious web page or browser extension) is refused
    # on control/content endpoints, regardless of CORS.
    assert client.get("/dashboard/skills", headers={"origin": "https://evil.example"}).status_code == 403
    assert client.get("/dashboard/skills", headers={"origin": "chrome-extension://abcdef"}).status_code == 403
    # Same-origin dashboard fetches (loopback Origin) and no-Origin calls are allowed.
    assert client.get("/dashboard/skills", headers={"origin": "http://127.0.0.1:8765"}).status_code == 200
    assert client.get("/dashboard/skills").status_code == 200


def test_dashboard_ask_guarded_on_brain_error(client, monkeypatch):
    def _boom(text, confidence=1.0):
        raise RuntimeError("adapter down")
    monkeypatch.setattr(pipeline, "respond_sync", _boom)
    r = client.post("/dashboard/ask", json={"text": "hi"})
    assert r.status_code == 200 and "error" in r.json()["reply"]  # no 500
