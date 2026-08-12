"""Tests for device bridge and simulator."""


def test_simulator_adapter():
    from app.devices.adapters.simulator import SimulatorAdapter
    sim = SimulatorAdapter(device_id="sim_01", device_type="sensor")
    assert sim.device_id == "sim_01"
    assert sim.device_type == "sensor"
    assert sim.connect() is True
    status = sim.get_status()
    assert status["connected"] is True
    result = sim.execute_command("get_info", {})
    assert result.get("simulated") is True
    sim.disconnect()


def test_simulator_read_set():
    from app.devices.adapters.simulator import SimulatorAdapter
    sim = SimulatorAdapter(device_id="sim_02")
    sim.connect()
    result = sim.execute_command("read_value", {})
    assert "value" in result
    result = sim.execute_command("set_state", {"value": 42})
    assert result["ok"] is True
    result = sim.execute_command("read_value", {})
    assert result["value"] == 42
    sim.disconnect()


def test_simulator_not_connected():
    from app.devices.adapters.simulator import SimulatorAdapter
    sim = SimulatorAdapter(device_id="sim_03")
    # Don't connect
    result = sim.execute_command("read_value", {})
    assert "error" in result


def test_bridge_register_and_list():
    from app.devices.adapters.simulator import SimulatorAdapter
    from app.devices.bridge import list_devices, register_device, unregister_device
    sim = SimulatorAdapter(device_id="test_bridge_01")
    register_device(sim)
    devices = list_devices()
    ids = [d["device_id"] for d in devices]
    assert "test_bridge_01" in ids
    unregister_device("test_bridge_01")


def test_bridge_get_device_status():
    from app.devices.adapters.simulator import SimulatorAdapter
    from app.devices.bridge import get_device_status, register_device, unregister_device
    sim = SimulatorAdapter(device_id="test_status_01")
    sim.connect()
    register_device(sim)
    status = get_device_status("test_status_01")
    assert status is not None
    assert status["connected"] is True
    unregister_device("test_status_01")


def test_bridge_get_missing_device():
    from app.devices.bridge import get_device_status
    assert get_device_status("nonexistent") is None


def test_bridge_command():
    from app.devices.adapters.simulator import SimulatorAdapter
    from app.devices.bridge import execute_device_command, register_device, unregister_device
    sim = SimulatorAdapter(device_id="test_cmd_01")
    sim.connect()
    register_device(sim)
    result = execute_device_command("test_cmd_01", "get_info", {})
    assert result.get("simulated") is True
    unregister_device("test_cmd_01")
