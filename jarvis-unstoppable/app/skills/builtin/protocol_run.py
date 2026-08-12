"""Protocol execution skill — list, inspect, and run named protocols."""
import logging
from typing import Any

from app.constants import RiskTier
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)


class ProtocolRunSkill(BaseSkill):
    name = "protocol_run"
    description = "List, inspect, and execute named automation protocols"
    examples = [
        "Run the diagnostics protocol",
        "Show available protocols",
        "Execute workspace startup",
        "Run the focus protocol",
    ]
    risk_tier = RiskTier.SYSTEM_CONTROL
    args_schema = {
        "action": "list|inspect|run",
        "protocol_id": "protocol ID for inspect/run",
    }
    category = "automation"

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        action = (args.get("action") or "list").lower()

        if action == "list":
            return self._list()
        elif action == "inspect":
            return self._inspect(args)
        elif action == "run":
            return self._run(args)
        return {"error": "action must be list|inspect|run"}

    def _list(self) -> dict[str, Any]:
        try:
            from app.protocols.registry import list_protocols
            protocols = list_protocols()
            return {
                "ok": True,
                "protocols": protocols,
                "count": len(protocols),
            }
        except Exception as e:
            return {"error": f"Protocol registry unavailable: {e}"}

    def _inspect(self, args: dict[str, Any]) -> dict[str, Any]:
        protocol_id = (args.get("protocol_id") or "").strip()
        if not protocol_id:
            return {"error": "Missing 'protocol_id'"}
        try:
            from app.protocols.registry import get_protocol
            protocol = get_protocol(protocol_id)
            if protocol is None:
                return {"error": f"Protocol not found: {protocol_id}"}
            steps = [
                {
                    "id": s.id,
                    "name": s.name,
                    "skill": s.skill,
                    "prerequisites": s.prerequisites,
                }
                for s in protocol.steps
            ]
            return {
                "ok": True,
                "id": protocol.id,
                "name": protocol.name,
                "description": protocol.description,
                "steps": steps,
            }
        except Exception as e:
            return {"error": f"Failed to inspect protocol: {e}"}

    def _run(self, args: dict[str, Any]) -> dict[str, Any]:
        protocol_id = (args.get("protocol_id") or "").strip()
        if not protocol_id:
            return {"error": "Missing 'protocol_id'"}

        try:
            from app.protocols.engine import execute_protocol
            from app.protocols.registry import get_protocol

            protocol = get_protocol(protocol_id)
            if protocol is None:
                return {"error": f"Protocol not found: {protocol_id}"}

            logger.info("Executing protocol: %s", protocol_id)
            result = execute_protocol(protocol)
            return {
                "ok": result.success,
                "protocol_id": protocol_id,
                "steps_completed": result.steps_completed,
                "steps_total": result.steps_total,
                "step_results": [
                    {"step_id": sr.step_id, "success": sr.success, "result": sr.result}
                    for sr in result.step_results
                ],
            }
        except Exception as e:
            logger.exception("Protocol execution failed: %s", protocol_id)
            return {"error": f"Protocol execution failed: {e}"}
