"""Background task management skill — submit, monitor, cancel background jobs."""
from typing import Any

from app.constants import RiskTier
from app.skills.base import BaseSkill


class BackgroundTaskSkill(BaseSkill):
    name = "background_task"
    description = "Manage background tasks: submit, list, check status, cancel"
    examples = [
        "What background tasks are running?",
        "Cancel the analysis task",
        "Show task progress",
        "List all tasks",
    ]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {
        "action": "list|status|cancel",
        "task_id": "task ID for status/cancel",
    }
    category = "automation"

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        action = (args.get("action") or "list").lower()

        try:
            from app.tasks.orchestrator import get_orchestrator
            orch = get_orchestrator()
        except Exception as e:
            return {"error": f"Task orchestrator unavailable: {e}"}

        if action == "list":
            return self._list(orch)
        elif action == "status":
            return self._status(orch, args)
        elif action == "cancel":
            return self._cancel(orch, args)
        return {"error": "action must be list|status|cancel"}

    def _task_to_dict(self, task: Any) -> dict[str, Any]:
        return {
            "id": task.id,
            "name": task.name,
            "status": task.status.value if hasattr(task.status, "value") else str(task.status),
            "progress": task.progress,
            "priority": task.priority,
            "error": task.error,
        }

    def _list(self, orch: Any) -> dict[str, Any]:
        tasks = orch.list_tasks()
        return {"ok": True, "tasks": [self._task_to_dict(t) for t in tasks], "count": len(tasks)}

    def _status(self, orch: Any, args: dict[str, Any]) -> dict[str, Any]:
        task_id = (args.get("task_id") or "").strip()
        if not task_id:
            return {"error": "Missing 'task_id'"}
        info = orch.get_status(task_id)
        if info is None:
            return {"error": f"Task not found: {task_id}"}
        return {"ok": True, "task": self._task_to_dict(info)}

    def _cancel(self, orch: Any, args: dict[str, Any]) -> dict[str, Any]:
        task_id = (args.get("task_id") or "").strip()
        if not task_id:
            return {"error": "Missing 'task_id'"}
        cancelled = orch.cancel(task_id)
        if cancelled:
            return {"ok": True, "cancelled": task_id}
        return {"error": f"Could not cancel task: {task_id}"}
