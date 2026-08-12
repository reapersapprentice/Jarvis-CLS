"""Base device adapter interface."""
from abc import ABC, abstractmethod
from typing import Any


class DeviceAdapter(ABC):
    """Abstract base for all device adapters (network, serial, BLE, etc.)."""

    device_id: str = ""
    device_type: str = ""  # "sensor", "actuator", "camera", "controller"
    capabilities: list[str] = []

    @abstractmethod
    def connect(self) -> bool:
        """Establish connection to device. Returns True on success."""
        ...

    @abstractmethod
    def disconnect(self) -> None:
        """Close connection to device."""
        ...

    @abstractmethod
    def execute_command(self, command: str, args: dict[str, Any]) -> dict[str, Any]:
        """Send a command to the device and return result."""
        ...

    @abstractmethod
    def get_status(self) -> dict[str, Any]:
        """Get current device status."""
        ...
