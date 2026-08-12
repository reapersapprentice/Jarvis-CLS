"""Device registry and lifecycle management."""
import logging
from typing import Any

from app.devices.adapters.base import DeviceAdapter

logger = logging.getLogger(__name__)

_devices: dict[str, DeviceAdapter] = {}


def register_device(adapter: DeviceAdapter) -> None:
    """Register a device adapter."""
    _devices[adapter.device_id] = adapter
    logger.info("Device registered: %s (%s)", adapter.device_id, adapter.device_type)


def unregister_device(device_id: str) -> None:
    """Unregister and disconnect a device."""
    adapter = _devices.pop(device_id, None)
    if adapter:
        try:
            adapter.disconnect()
        except Exception:
            pass


def get_device(device_id: str) -> DeviceAdapter | None:
    return _devices.get(device_id)


def list_devices() -> list[dict[str, Any]]:
    return [
        {
            "device_id": a.device_id,
            "device_type": a.device_type,
            "capabilities": a.capabilities,
        }
        for a in _devices.values()
    ]


def connect_device(device_id: str) -> bool:
    adapter = _devices.get(device_id)
    if not adapter:
        return False
    return adapter.connect()


def get_device_status(device_id: str) -> dict[str, Any] | None:
    """Return status dict for a device, or None if not found."""
    adapter = _devices.get(device_id)
    if not adapter:
        return None
    return adapter.get_status()


def execute_device_command(device_id: str, command: str, args: dict | None = None) -> dict:
    adapter = _devices.get(device_id)
    if not adapter:
        return {"error": f"Device not found: {device_id}"}
    return adapter.execute_command(command, args or {})
