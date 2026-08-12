"""Tests for the guarded runtime-init hook."""
import app.runtime_init as ri


def test_initialize_default_is_noop(monkeypatch):
    # Reranking off, no MCP servers -> nothing activated, VAD backend recorded.
    monkeypatch.setenv("JARVIS_RERANK", "false")
    monkeypatch.setattr(ri.Config, "mcp_servers", staticmethod(lambda: []))
    s = ri.initialize_runtime()
    assert s["cross_encoder"] is False
    assert s["mcp_servers"] == 0
    assert s["mcp_tools"] == 0
    # get_vad_backend returns a backend class name (webrtc by default)
    assert isinstance(s["vad_backend"], str) and s["vad_backend"]


def test_initialize_installs_cross_encoder_when_enabled(monkeypatch):
    monkeypatch.setenv("JARVIS_RERANK", "true")
    monkeypatch.setattr(ri.Config, "mcp_servers", staticmethod(lambda: []))
    from app.memory import cross_encoder
    monkeypatch.setattr(cross_encoder, "available", lambda: True)
    monkeypatch.setattr(cross_encoder, "install_cross_encoder", lambda *a, **k: True)
    s = ri.initialize_runtime()
    assert s["cross_encoder"] is True


def test_initialize_populates_mcp_registry(monkeypatch):
    monkeypatch.setenv("JARVIS_RERANK", "false")
    monkeypatch.setattr(ri.Config, "mcp_servers", staticmethod(lambda: [{"name": "srv", "command": "x"}]))
    import app.mcp.client as client
    tool = {"name": "t", "description": "d", "inputSchema": {"type": "object", "properties": {}}}
    monkeypatch.setattr(client, "connect_and_list", lambda conf: [tool])
    s = ri.initialize_runtime()
    assert s["mcp_servers"] == 1
    assert s["mcp_tools"] == 1
    reg = ri.get_mcp_registry()
    assert reg is not None
    assert reg.find("t") is not None


def test_initialize_survives_failures(monkeypatch):
    # Every optional step raising must not propagate.
    monkeypatch.setattr(ri.Config, "rerank_enabled", staticmethod(lambda: (_ for _ in ()).throw(RuntimeError("boom"))))
    monkeypatch.setattr(ri.Config, "mcp_servers", staticmethod(lambda: (_ for _ in ()).throw(RuntimeError("boom"))))
    s = ri.initialize_runtime()
    assert isinstance(s, dict)
    assert s["cross_encoder"] is False
