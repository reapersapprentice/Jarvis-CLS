"""ToolCallPlan schema and JSON schema export for router."""
from typing import Any

from pydantic import BaseModel, Field


class ToolCall(BaseModel):
    name: str
    args: dict[str, Any] = Field(default_factory=dict)


class MemoryUpdate(BaseModel):
    key: str
    value: str
    kind: str = "fact"  # fact | preference


class ToolCallPlan(BaseModel):
    intent: str = ""
    should_speak: bool = True
    spoken_response: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    memory_updates: list[MemoryUpdate] = Field(default_factory=list)

    # Multi-step planning extensions
    plan_type: str = "single"  # "single" | "multi_step"
    step_summary: str = ""     # Description of this step in a multi-step plan
    sub_plans: list["ToolCallPlan"] = Field(default_factory=list)


# Resolve forward reference
ToolCallPlan.model_rebuild()


def tool_call_plan_json_schema() -> dict[str, Any]:
    return ToolCallPlan.model_json_schema()
