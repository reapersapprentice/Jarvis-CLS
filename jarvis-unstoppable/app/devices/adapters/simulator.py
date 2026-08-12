"""Simulator device adapter for testing without real hardware."""
from typing import Any

from app.devices.adapters.base import DeviceAdapter


class SimulatorAdapter(DeviceAdapter):
    """Simulated device for development and testing."""

    def __init__(self, device_id: str = "sim-001", device_type: str = "sensor") -> None:
        self.device_id = device_id
        self.device_type = device_type
        self.capabilities = ["read_value", "set_state", "get_info"]
        self._connected = False
        self._state: dict[str, Any] = {"value": 0, "active": False}

    def connect(self) -> bool:
        self._connected = True
        return True

    def disconnect(self) -> None:
        self._connected = False

    def execute_command(self, command: str, args: dict[str, Any]) -> dict[str, Any]:
        if not self._connected:
            return {"error": "Not connected"}

        if command == "read_value":
            return {"value": self._state.get("value", 0)}
        elif command == "set_state":
            for k, v in args.items():
                self._state[k] = v
            return {"ok": True, "state": dict(self._state)}
        elif command == "get_info":
            return {
                "device_id": self.device_id,
                "device_type": self.device_type,
                "capabilities": self.capabilities,
                "simulated": True,
            }
        else:
            return {"error": f"Unknown command: {command}"}

    def get_status(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "connected": self._connected,
            "device_type": self.device_type,
            "state": dict(self._state),
        }
