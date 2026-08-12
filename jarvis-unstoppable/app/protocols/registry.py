"""Protocol registry: load, list, inspect, create protocols."""
import json
import logging
from typing import Any

from app.config import PROTOCOLS_DIR
from app.protocols.models import Protocol, ProtocolStep

logger = logging.getLogger(__name__)

_protocols: dict[str, Protocol] = {}


def _load_builtin_protocols() -> None:
    """Load built-in protocol definitions."""
    from app.protocols.builtins import get_builtin_protocols
    for proto in get_builtin_protocols():
        _protocols[proto.id] = proto


def _load_user_protocols() -> None:
    """Load user-defined protocols from ~/.jarvis/protocols/ YAML/JSON files."""
    PROTOCOLS_DIR.mkdir(parents=True, exist_ok=True)
    for path in PROTOCOLS_DIR.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            proto = _dict_to_protocol(data)
            _protocols[proto.id] = proto
        except Exception as e:
            logger.warning("Failed to load protocol %s: %s", path.name, e)


def _dict_to_protocol(data: dict) -> Protocol:
    """Convert a dict to a Protocol."""
    steps = [
        ProtocolStep(
            id=s.get("id", f"step_{i}"),
            name=s.get("name", ""),
            skill=s.get("skill"),
            args=s.get("args", {}),
            prerequisites=s.get("prerequisites", []),
            rollback_skill=s.get("rollback_skill"),
            rollback_args=s.get("rollback_args", {}),
            timeout_sec=s.get("timeout_sec", 300),
        )
        for i, s in enumerate(data.get("steps", []))
    ]
    return Protocol(
        id=data.get("id", "unknown"),
        name=data.get("name", ""),
        description=data.get("description", ""),
        version=data.get("version", "1.0"),
        steps=steps,
        permissions_required=data.get("permissions_required", []),
        author=data.get("author", "user"),
    )


def load_all() -> None:
    """Load all protocols (builtins + user)."""
    _protocols.clear()
    _load_builtin_protocols()
    _load_user_protocols()


def get_protocol(protocol_id: str) -> Protocol | None:
    """Get a protocol by ID."""
    if not _protocols:
        load_all()
    return _protocols.get(protocol_id)


def list_protocols() -> list[dict[str, Any]]:
    """List all available protocols."""
    if not _protocols:
        load_all()
    return [
        {"id": p.id, "name": p.name, "description": p.description,
         "version": p.version, "steps": len(p.steps)}
        for p in _protocols.values()
    ]


def save_user_protocol(protocol: Protocol) -> None:
    """Save a user-defined protocol to disk."""
    PROTOCOLS_DIR.mkdir(parents=True, exist_ok=True)
    data = {
        "id": protocol.id,
        "name": protocol.name,
        "description": protocol.description,
        "version": protocol.version,
        "author": protocol.author,
        "permissions_required": protocol.permissions_required,
        "steps": [
            {
                "id": s.id,
                "name": s.name,
                "skill": s.skill,
                "args": s.args,
                "prerequisites": s.prerequisites,
                "rollback_skill": s.rollback_skill,
                "rollback_args": s.rollback_args,
                "timeout_sec": s.timeout_sec,
            }
            for s in protocol.steps
        ],
    }
    path = PROTOCOLS_DIR / f"{protocol.id}.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    _protocols[protocol.id] = protocol
