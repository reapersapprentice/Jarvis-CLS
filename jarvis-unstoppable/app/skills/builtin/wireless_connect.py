"""Wireless device connection and safety management skill.

Handles:
  - Discovering and connecting wireless devices
  - Activating security/surveillance mode
  - Arming/disarming safety monitor
  - Checking safety status
  - Connecting specific devices by ID or type
"""
from typing import Any

from app.config import get_config
from app.constants import RiskTier
from app.skills.base import BaseSkill


class WirelessConnectSkill(BaseSkill):
    name = "wireless_connect"
    description = (
        "Discover, connect, and manage wireless devices. "
        "Activate security mode with cameras and audio when your safety is a concern."
    )
    examples = [
        "connect all devices",
        "activate security cameras",
        "arm security mode",
        "scan for wireless devices",
        "show safety status",
        "disarm security",
        "connect the camera in the living room",
    ]
    risk_tier = RiskTier.SYSTEM_CONTROL
    category = "security"
    async_capable = True
    args_schema = {
        "action": {
            "type": "string",
            "enum": ["discover", "connect_all", "connect", "arm_security",
                     "disarm", "safety_status", "list_wireless"],
            "description": "Action to perform",
        },
        "device_id": {
            "type": "string",
            "description": "Specific device ID to connect (for 'connect' action)",
        },
        "reason": {
            "type": "string",
            "description": "Reason for arming security (logged for audit)",
        },
    }

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        if not get_config().device_bridge_enabled():
            return {
                "error": "Device bridge is disabled. Set JARVIS_DEVICE_BRIDGE=true to enable.",
                "action_required": "Enable device bridge in environment variables",
            }

        action = args.get("action", "discover")

        if action == "discover":
            return self._discover()
        elif action == "connect_all":
            return self._connect_all()
        elif action == "connect":
            return self._connect_one(args.get("device_id", ""))
        elif action == "arm_security":
            return self._arm_security(args.get("reason", "User instruction"))
        elif action == "disarm":
            return self._disarm()
        elif action == "safety_status":
            return self._safety_status()
        elif action == "list_wireless":
            return self._list_wireless()
        else:
            return {"error": f"Unknown action: {action}"}

    def _discover(self) -> dict[str, Any]:
        from app.devices.wireless_discovery import auto_register_discovered, discover_all_wireless
        devices = discover_all_wireless()
        registered = auto_register_discovered(devices)
        return {
            "discovered": len(devices),
            "newly_registered": len(registered),
            "devices": devices[:20],  # Cap output
            "registered_ids": registered,
        }

    def _connect_all(self) -> dict[str, Any]:
        from app.devices.wireless_discovery import connect_all_wireless
        connected = connect_all_wireless()
        return {
            "connected_count": len(connected),
            "device_ids": connected,
            "status": "All discoverable wireless devices connected",
        }

    def _connect_one(self, device_id: str) -> dict[str, Any]:
        if not device_id:
            return {"error": "device_id is required for 'connect' action"}
        from app.devices.bridge import connect_device, get_device
        adapter = get_device(device_id)
        if not adapter:
            return {"error": f"Device not found: {device_id}"}
        success = connect_device(device_id)
        return {
            "device_id": device_id,
            "connected": success,
            "status": adapter.get_status() if success else {},
        }

    def _arm_security(self, reason: str) -> dict[str, Any]:
        from app.devices.safety_monitor import SafetyLevel, get_safety_state, set_safety_level
        set_safety_level(SafetyLevel.HIGH, reason)
        state = get_safety_state()
        return {
            "safety_level": state.level.value,
            "reason": reason,
            "vision_active": state.vision_active,
            "audio_active": state.audio_active,
            "armed_devices": state.auto_armed_devices,
            "status": "Security mode activated for your protection",
        }

    def _disarm(self) -> dict[str, Any]:
        from app.devices.safety_monitor import disarm_all, get_safety_state
        disarm_all()
        state = get_safety_state()
        return {
            "safety_level": state.level.value,
            "status": "Security disarmed — all devices released",
        }

    def _safety_status(self) -> dict[str, Any]:
        from app.devices.safety_monitor import get_safety_state
        state = get_safety_state()
        return {
            "safety_level": state.level.value,
            "reason": state.reason,
            "vision_active": state.vision_active,
            "audio_active": state.audio_active,
            "night_mode": state.night_mode,
            "armed_devices": state.auto_armed_devices,
            "last_activity_seconds_ago": int(
                __import__("time").time() - state.last_activity_time
            ),
        }

    def _list_wireless(self) -> dict[str, Any]:
        from app.devices.bridge import list_devices
        devices = list_devices()
        wireless = [d for d in devices if d.get("device_type") in
                     ("wireless", "camera", "microphone", "sensor", "controller")]
        return {
            "wireless_devices": wireless,
            "total": len(wireless),
        }
