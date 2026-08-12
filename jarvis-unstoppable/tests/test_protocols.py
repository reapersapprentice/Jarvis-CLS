"""Tests for protocol engine and registry."""


def test_protocol_registry_loads_builtins():
    from app.protocols.registry import list_protocols
    protocols = list_protocols()
    assert len(protocols) >= 3  # diagnostics, quiet_focus, workspace_startup
    names = [p["id"] for p in protocols]
    assert "diagnostics" in names
    assert "quiet_focus" in names
    assert "workspace_startup" in names


def test_protocol_registry_get():
    from app.protocols.registry import get_protocol
    p = get_protocol("diagnostics")
    assert p is not None
    assert p.name == "System Diagnostics"
    assert len(p.steps) > 0


def test_protocol_registry_get_missing():
    from app.protocols.registry import get_protocol
    p = get_protocol("nonexistent_protocol")
    assert p is None


def test_protocol_step_model():
    from app.protocols.models import ProtocolStep
    step = ProtocolStep(
        id="s1",
        name="Test step",
        skill="system_status",
        args={"action": "full"},
    )
    assert step.id == "s1"
    assert step.prerequisites == []
    assert step.rollback_skill is None


def test_protocol_model():
    from app.protocols.models import Protocol, ProtocolStep
    steps = [
        ProtocolStep(id="s1", name="Step 1", skill="system_status", args={}),
        ProtocolStep(id="s2", name="Step 2", skill="network_status", args={}, prerequisites=["s1"]),
    ]
    protocol = Protocol(id="test", name="Test Protocol", description="A test.", steps=steps)
    assert protocol.id == "test"
    assert len(protocol.steps) == 2
    assert protocol.steps[1].prerequisites == ["s1"]
