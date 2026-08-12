"""Tests for owner-phone storage + dashboard wiring."""
import threading

from fastapi.testclient import TestClient

import app.memory.sqlite_store as ss
import app.settings_service as s
from app.bridge.api import create_app


def test_phone_roundtrip_and_format(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "CONFIG_PATH", tmp_path / "config.json")
    assert s.get_owner_phone() == ""
    assert s.set_owner_phone("(848) 283-9245") == "8482839245"  # normalized to digits
    assert s.get_owner_phone() == "8482839245"
    assert s.format_phone("8482839245") == "(848) 283-9245"
    assert s.format_phone("18482839245") == "+1 (848) 283-9245"
    snap = s.snapshot()
    assert snap["owner_phone"] == "8482839245"
    assert snap["owner_phone_display"] == "(848) 283-9245"


def test_dashboard_options_sets_phone(tmp_path, monkeypatch):
    monkeypatch.setattr(ss, "DB_PATH", tmp_path / "t.db")
    ss._local = threading.local()
    ss.ensure_schema()
    monkeypatch.setattr(s, "CONFIG_PATH", tmp_path / "config.json")
    c = TestClient(create_app())
    r = c.post("/dashboard/options", json={"owner_phone": "848.283.9245"})
    assert r.status_code == 200
    snap = r.json()["snapshot"]
    assert snap["owner_phone"] == "8482839245"
    assert snap["owner_phone_display"] == "(848) 283-9245"
    # GET reflects the stored value too.
    got = c.get("/dashboard/options").json()["snapshot"]
    assert got["owner_phone_display"] == "(848) 283-9245"
