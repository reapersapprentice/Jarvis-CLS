"""Tests for remote-control endpoints (phone -> running desktop assistant)."""
import threading

import pytest
from fastapi.testclient import TestClient

import app.memory.sqlite_store as ss
import app.pipeline as pipeline
from app.bridge.api import create_app
from app.bridge.auth import get_token


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(ss, "DB_PATH", tmp_path / "t.db")
    ss._local = threading.local()
    ss.ensure_schema()
    # Stub the brain: exercise the transport/contract without loading an LLM.
    monkeypatch.setattr(pipeline, "respond_sync", lambda text, confidence=1.0: f"echo: {text}")
    return TestClient(create_app())


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {get_token()}"}


def test_remote_ask_requires_auth(client):
    assert client.post("/v1/remote/ask", json={"text": "hi"}).status_code == 401


def test_remote_ask_returns_reply(client, auth):
    r = client.post("/v1/remote/ask", json={"text": "what time is it"}, headers=auth)
    assert r.status_code == 200 and r.json()["reply"] == "echo: what time is it"


def test_remote_ask_text_cap_422(client, auth):
    r = client.post("/v1/remote/ask", json={"text": "x" * 9000}, headers=auth)
    assert r.status_code == 422


def test_remote_state(client, auth):
    r = client.get("/v1/remote/state", headers=auth)
    assert r.status_code == 200 and r.json()["ok"] is True
    assert client.get("/v1/remote/state").status_code == 401  # auth required


def test_remote_ask_via_capture_client(client):
    from app.bridge.ingest.client import CaptureClient
    c = CaptureClient(base_url="", token=get_token(), session=client, retries=0)
    assert c.ask("ping")["reply"] == "echo: ping"
