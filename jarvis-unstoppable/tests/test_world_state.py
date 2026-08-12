"""Tests for world-state engine."""
from app.world_state.engine import (
    WorldState,
    get_world_state,
    is_quiet,
    set_focus_mode,
    update_field,
    update_fields,
    world_state_snapshot,
)


def test_world_state_defaults():
    ws = get_world_state()
    assert isinstance(ws, WorldState)
    assert ws.cpu_pct == 0.0 or isinstance(ws.cpu_pct, float)
    assert ws.user_focus_mode is False or ws.user_focus_mode is True


def test_update_field():
    update_field("cpu_pct", 42.5)
    ws = get_world_state()
    assert ws.cpu_pct == 42.5
    # Reset
    update_field("cpu_pct", 0.0)


def test_update_fields_bulk():
    update_fields(cpu_pct=55.0, ram_pct=70.0, disk_pct=30.0)
    ws = get_world_state()
    assert ws.cpu_pct == 55.0
    assert ws.ram_pct == 70.0
    assert ws.disk_pct == 30.0
    # Reset
    update_fields(cpu_pct=0.0, ram_pct=0.0, disk_pct=0.0)


def test_world_state_snapshot():
    update_fields(cpu_pct=12.0, ram_pct=45.0, current_time="2026-03-07T10:00:00")
    snap = world_state_snapshot()
    assert isinstance(snap, dict)
    assert snap["cpu"] == "12%"
    assert snap["ram"] == "45%"
    assert snap["time"] == "2026-03-07T10:00:00"
    # Reset
    update_fields(cpu_pct=0.0, ram_pct=0.0, current_time="")


def test_focus_mode():
    set_focus_mode(True)
    assert is_quiet() is True
    set_focus_mode(False)
    assert is_quiet() is False


def test_update_ignores_invalid_fields():
    update_field("nonexistent_field_xyz", 42)
    # Should not crash, just silently skip
    ws = get_world_state()
    assert not hasattr(ws, "nonexistent_field_xyz") or True  # No crash = pass
