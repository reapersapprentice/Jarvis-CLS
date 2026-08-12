"""Protocol data models: steps, execution graphs, results."""
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ProtocolStep:
    id: str
    name: str
    skill: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    prerequisites: list[str] = field(default_factory=list)
    rollback_skill: str | None = None
    rollback_args: dict[str, Any] = field(default_factory=dict)
    timeout_sec: int = 300


@dataclass
class Protocol:
    id: str
    name: str
    description: str
    version: str = "1.0"
    steps: list[ProtocolStep] = field(default_factory=list)
    permissions_required: list[str] = field(default_factory=list)
    author: str = "system"


@dataclass
class StepResult:
    step_id: str
    success: bool
    result: Any = None
    error: str | None = None
    duration_ms: float = 0.0


@dataclass
class ProtocolResult:
    protocol_id: str
    success: bool
    steps_completed: int = 0
    steps_total: int = 0
    step_results: list[StepResult] = field(default_factory=list)
    error: str | None = None
