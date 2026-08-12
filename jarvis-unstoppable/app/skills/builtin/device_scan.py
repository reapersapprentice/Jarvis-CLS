"""Device discovery and management skill."""
from typing import Any

from app.config import Config
from app.constants import RiskTier
from app.skills.base import BaseSkill


class DeviceScanSkill(BaseSkill):
    name = "device_scan"
    description = "Discover, list, and interact with connected devices"
    examples = [
        "Scan for devices on the network",
        "What devices are connected?",
        "List serial devices",
        "Check device status",
    ]
    risk_tier = RiskTier.NETWORK
    args_schema = {
        "action": "scan|list|status|command",
        "device_id": "device ID for status/command",
        "command": "command string for device execution",
        "scan_type": "optional: network|serial|all",
    }
    category = "device"
    async_capable = True

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        if not Config.device_bridge_enabled():
            return {"error": "Device bridge disabled. Set JARVIS_DEVICE_BRIDGE=true."}

        action = (args.get("action") or "list").lower()

        if action == "scan":
            return self._scan(args)
        elif action == "list":
            return self._list()
        elif action == "status":
            return self._status(args)
        elif action == "command":
            return self._command(args)
        return {"error": "action must be scan|list|status|command"}

    def _scan(self, args: dict[str, Any]) -> dict[str, Any]:
        scan_type = (args.get("scan_type") or "all").lower()
        results = []

        try:
            from app.devices.discovery import discover_network_devices, discover_serial_ports

            if scan_type in ("network", "all"):
                net = discover_network_devices()
                results.extend(net)

            if scan_type in ("serial", "all"):
                serial = discover_serial_ports()
                results.extend(serial)

            return {
                "ok": True,
                "devices_found": results,
                "count": len(results),
                "scan_type": scan_type,
            }
        except Exception as e:
            return {"error": f"Device scan failed: {e}"}

    def _list(self) -> dict[str, Any]:
        try:
            from app.devices.bridge import list_devices
            devices = list_devices()
            return {"ok": True, "devices": devices, "count": len(devices)}
        except Exception as e:
            return {"error": f"Failed to list devices: {e}"}

    def _status(self, args: dict[str, Any]) -> dict[str, Any]:
        device_id = (args.get("device_id") or "").strip()
        if not device_id:
            return {"error": "Missing 'device_id'"}
        try:
            from app.devices.bridge import get_device_status
            status = get_device_status(device_id)
            if status is None:
                return {"error": f"Device not found: {device_id}"}
            return {"ok": True, "device_id": device_id, "status": status}
        except Exception as e:
            return {"error": f"Failed to get device status: {e}"}

    def _command(self, args: dict[str, Any]) -> dict[str, Any]:
        device_id = (args.get("device_id") or "").strip()
        command = (args.get("command") or "").strip()
        if not device_id:
            return {"error": "Missing 'device_id'"}
        if not command:
            return {"error": "Missing 'command'"}
        try:
            from app.devices.bridge import execute_device_command
            result = execute_device_command(device_id, command, {})
            return {"ok": True, "device_id": device_id, "command": command, "result": result}
        except Exception as e:
            return {"error": f"Device command failed: {e}"}
