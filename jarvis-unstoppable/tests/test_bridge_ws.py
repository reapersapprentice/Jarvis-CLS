from fastapi.testclient import TestClient

from app.bridge.api import create_app
from app.bridge.auth import validate_token
from app.config import get_config


def test_health():
    app = create_app()
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json().get("status") == "ok"


def test_validate_token():
    cfg = get_config()
    t = cfg.bridge_token
    assert validate_token(t) is True
    assert validate_token("wrong") is False
