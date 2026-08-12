"""Home automation skill — controls smart home devices via Home Assistant or direct REST.

Movie JARVIS controls: lights, HVAC/climate, locks, blinds/curtains, music/media,
and monitors environmental sensors (temp, humidity, motion, doors).

Env vars:
  HOMEASSISTANT_URL   — e.g. http://homeassistant.local:8123
  HOMEASSISTANT_TOKEN — long-lived access token

Falls back to direct device commands via the JARVIS device bridge.
"""
import logging
import os
from typing import Any

from app.constants import RiskTier
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)


class HomeAutomationSkill(BaseSkill):
    name = "home_automation"
    description = (
        "Control smart home: lights, thermostat, locks, blinds, media. "
        "Supports Home Assistant integration and direct device control."
    )
    examples = [
        "Turn on the living room lights",
        "Set thermostat to 72",
        "Lock the front door",
        "Close the blinds",
        "Dim the bedroom lights to 30%",
        "What's the temperature inside?",
        "Turn off all lights",
        "Play music in the kitchen",
    ]
    risk_tier = RiskTier.SYSTEM_CONTROL
    args_schema = {
        "action": "on|off|set|status|scene|list",
        "device": "device name or entity_id (e.g. 'living room lights')",
        "value": "brightness 0-100, temperature, or scene name",
        "domain": "optional: light|climate|lock|cover|media_player|switch|sensor",
    }
    category = "device"
    output_schema = {"required_keys": ["ok"]}

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        ha_url = os.environ.get("HOMEASSISTANT_URL", "")
        ha_token = os.environ.get("HOMEASSISTANT_TOKEN", "")

        action = (args.get("action") or "status").lower()
        device = (args.get("device") or "").strip()
        value = args.get("value")
        domain = (args.get("domain") or "").lower()

        # Try Home Assistant first
        if ha_url and ha_token:
            try:
                return self._ha_execute(ha_url, ha_token, action, device, value, domain)
            except Exception as e:
                logger.warning("Home Assistant failed: %s — trying device bridge", e)

        # Fallback to JARVIS device bridge
        return self._bridge_execute(action, device, value, domain)

    def _ha_execute(self, url: str, token: str, action: str, device: str,
                    value: Any, domain: str) -> dict:
        import httpx
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        base = url.rstrip("/")

        if action == "list":
            return self._ha_list_entities(base, headers, domain)
        if action == "status":
            return self._ha_status(base, headers, device)

        # Map action to Home Assistant service
        entity_id = self._resolve_entity(base, headers, device, domain)
        if not entity_id:
            return {"error": f"Device not found: {device}"}

        # Determine HA domain from entity_id
        ha_domain = entity_id.split(".")[0] if "." in entity_id else domain or "switch"

        service, service_data = self._map_action(ha_domain, action, entity_id, value)

        with httpx.Client(timeout=10.0) as client:
            r = client.post(
                f"{base}/api/services/{ha_domain}/{service}",
                headers=headers,
                json=service_data,
            )
            r.raise_for_status()

        return {
            "ok": True,
            "action": action,
            "device": device,
            "entity_id": entity_id,
            "service": f"{ha_domain}.{service}",
            "value": value,
        }

    def _ha_list_entities(self, base: str, headers: dict, domain: str) -> dict:
        import httpx
        with httpx.Client(timeout=10.0) as client:
            r = client.get(f"{base}/api/states", headers=headers)
            r.raise_for_status()
            states = r.json()

        entities = []
        for s in states:
            eid = s.get("entity_id", "")
            if domain and not eid.startswith(domain + "."):
                continue
            entities.append({
                "entity_id": eid,
                "name": s.get("attributes", {}).get("friendly_name", eid),
                "state": s.get("state", "unknown"),
            })
        return {"ok": True, "entities": entities[:50], "total": len(entities)}

    def _ha_status(self, base: str, headers: dict, device: str) -> dict:
        import httpx
        entity_id = self._resolve_entity(base, headers, device, "")
        if not entity_id:
            return {"error": f"Device not found: {device}"}
        with httpx.Client(timeout=10.0) as client:
            r = client.get(f"{base}/api/states/{entity_id}", headers=headers)
            r.raise_for_status()
            data = r.json()
        return {
            "ok": True,
            "entity_id": entity_id,
            "state": data.get("state"),
            "attributes": data.get("attributes", {}),
        }

    def _resolve_entity(self, base: str, headers: dict, device: str, domain: str) -> str | None:
        """Resolve a friendly device name to an entity_id."""
        if "." in device:
            return device  # Already an entity_id

        import httpx
        with httpx.Client(timeout=10.0) as client:
            r = client.get(f"{base}/api/states", headers=headers)
            r.raise_for_status()
            states = r.json()

        device_lower = device.lower()
        for s in states:
            eid = s.get("entity_id", "")
            fname = s.get("attributes", {}).get("friendly_name", "").lower()
            if device_lower in fname or device_lower in eid:
                if domain and not eid.startswith(domain + "."):
                    continue
                return eid
        return None

    def _map_action(self, domain: str, action: str, entity_id: str,
                    value: Any) -> tuple[str, dict]:
        """Map a high-level action to a Home Assistant service call."""
        data: dict[str, Any] = {"entity_id": entity_id}

        if action == "on":
            if domain == "light" and value is not None:
                data["brightness_pct"] = int(value)
            return "turn_on", data
        elif action == "off":
            return "turn_off", data
        elif action == "set":
            if domain == "climate":
                data["temperature"] = float(value) if value else 72
                return "set_temperature", data
            elif domain == "light":
                data["brightness_pct"] = int(value) if value else 100
                return "turn_on", data
            elif domain == "cover":
                data["position"] = int(value) if value else 0
                return "set_cover_position", data
            elif domain == "lock":
                return ("lock" if str(value).lower() in ("lock", "true", "1") else "unlock"), data
            return "turn_on", data
        elif action == "scene":
            return "turn_on", {"entity_id": f"scene.{value}"}
        return "turn_on", data

    def _bridge_execute(self, action: str, device: str, value: Any,
                        domain: str) -> dict:
        """Fallback: use JARVIS device bridge for smart device control."""
        try:
            from app.config import Config
            if not Config.device_bridge_enabled():
                return {
                    "error": (
                        "Home automation requires either Home Assistant "
                        "(HOMEASSISTANT_URL + HOMEASSISTANT_TOKEN) or "
                        "JARVIS_DEVICE_BRIDGE=true."
                    ),
                    "ok": False,
                }

            from app.devices.bridge import execute_device_command, list_devices

            if action == "list":
                devices = list_devices()
                return {"ok": True, "devices": devices, "source": "bridge"}
            if action == "status":
                from app.devices.bridge import get_device_status
                status = get_device_status(device)
                return {"ok": True, "device": device, "status": status, "source": "bridge"}

            # Send command through bridge
            cmd = f"{action}"
            cmd_args = {}
            if value is not None:
                cmd_args["value"] = value
            result = execute_device_command(device, cmd, cmd_args)
            return {"ok": True, "device": device, "action": action, "result": result, "source": "bridge"}
        except Exception as e:
            return {"error": f"Device bridge command failed: {e}", "ok": False}
