"""Protocol execution engine: topological sort, dispatch, rollback, audit."""
import json
import logging
import time

from app.config import LOGS_DIR
from app.event_bus import emit_protocol_step
from app.protocols.models import Protocol, ProtocolResult, ProtocolStep, StepResult
from app.skills import dispatch

logger = logging.getLogger(__name__)
PROTOCOL_LOG = LOGS_DIR / "protocols.jsonl"


def _topological_sort(steps: list[ProtocolStep]) -> list[ProtocolStep]:
    """Sort steps by prerequisites (simple topological sort)."""
    step_map = {s.id: s for s in steps}
    visited: set[str] = set()
    result: list[ProtocolStep] = []

    def visit(step_id: str) -> None:
        if step_id in visited:
            return
        step = step_map.get(step_id)
        if not step:
            return
        for prereq in step.prerequisites:
            visit(prereq)
        visited.add(step_id)
        result.append(step)

    for s in steps:
        visit(s.id)
    return result


def execute_protocol(protocol: Protocol) -> ProtocolResult:
    """Execute a protocol by running steps in dependency order."""
    sorted_steps = _topological_sort(protocol.steps)
    total = len(sorted_steps)
    step_results: list[StepResult] = []
    completed = 0

    for step in sorted_steps:
        emit_protocol_step(protocol.id, step.id, "running")
        start = time.perf_counter()

        try:
            if step.skill:
                result = dispatch(step.skill, step.args, approved_by_user=True)
                success = "error" not in result
                sr = StepResult(
                    step_id=step.id,
                    success=success,
                    result=result,
                    duration_ms=(time.perf_counter() - start) * 1000,
                )
            else:
                # No skill = informational step
                sr = StepResult(
                    step_id=step.id,
                    success=True,
                    result={"info": step.name},
                    duration_ms=(time.perf_counter() - start) * 1000,
                )
        except Exception as e:
            sr = StepResult(
                step_id=step.id,
                success=False,
                error=str(e),
                duration_ms=(time.perf_counter() - start) * 1000,
            )

        step_results.append(sr)

        if sr.success:
            completed += 1
            emit_protocol_step(protocol.id, step.id, "completed")
        else:
            emit_protocol_step(protocol.id, step.id, "failed")
            # Attempt rollback
            if step.rollback_skill:
                try:
                    dispatch(step.rollback_skill, step.rollback_args, approved_by_user=True)
                except Exception:
                    pass
            # Stop execution on failure
            _log_run(protocol, step_results, completed, total, success=False)
            return ProtocolResult(
                protocol_id=protocol.id,
                success=False,
                steps_completed=completed,
                steps_total=total,
                step_results=step_results,
                error=f"Step '{step.name}' failed: {sr.error or 'unknown'}",
            )

    _log_run(protocol, step_results, completed, total, success=True)
    return ProtocolResult(
        protocol_id=protocol.id,
        success=True,
        steps_completed=completed,
        steps_total=total,
        step_results=step_results,
    )


def _log_run(
    protocol: Protocol,
    step_results: list[StepResult],
    completed: int,
    total: int,
    success: bool,
) -> None:
    """Write protocol run to audit log."""
    PROTOCOL_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = json.dumps({
        "ts": time.time(),
        "protocol_id": protocol.id,
        "protocol_name": protocol.name,
        "success": success,
        "steps_completed": completed,
        "steps_total": total,
    })
    try:
        with open(PROTOCOL_LOG, "a") as f:
            f.write(entry + "\n")
    except OSError:
        pass
