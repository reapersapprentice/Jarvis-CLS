"""Convert internal skill specs into the Anthropic native tool-use schema.

Skill ``args_schema`` values are free-text hints (e.g. {"level": "0-100"}),
not JSON Schema, so each becomes a string property whose description is the
hint. This yields a valid ``input_schema`` the model can call. It is the
schema-generation foundation the planner will consume when native tool use
replaces the hand-rolled JSON path (OVERHAUL_PLAN.md sections 3 and 6).
"""
from __future__ import annotations

from typing import Any


def _properties_from_args(args_schema: dict[str, Any]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    for key, hint in (args_schema or {}).items():
        props[str(key)] = {"type": "string", "description": str(hint)}
    return props


def skill_spec_to_tool(spec: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": spec["name"],
        "description": (spec.get("description", "") or "")[:1024],
        "input_schema": {
            "type": "object",
            "properties": _properties_from_args(spec.get("args_schema", {})),
        },
    }


def skill_specs_to_anthropic(specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [skill_spec_to_tool(s) for s in specs]
