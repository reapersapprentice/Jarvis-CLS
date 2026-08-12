"""Background task orchestrator with ThreadPoolExecutor, progress, cancel."""
import logging
import secrets
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from app.event_bus import emit_task_complete, emit_task_progress
from app.tasks.models import BackgroundTask, TaskStatus

logger = logging.getLogger(__name__)


class TaskOrchestrator:
    """Manages background tasks with concurrency, progress, and notification."""

    def __init__(self, max_workers: int = 4) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="bg-task")
        self._tasks: dict[str, BackgroundTask] = {}
        self._futures: dict[str, Future] = {}
        self._lock = threading.Lock()

    def submit(
        self,
        name: str,
        fn: Callable[..., Any],
        args: dict | None = None,
        priority: int = 5,
        description: str = "",
    ) -> str:
        """Submit a background task. Returns task_id."""
        task_id = secrets.token_hex(8)
        task = BackgroundTask(
            id=task_id,
            name=name,
            description=description,
            priority=priority,
            created_at=time.time(),
        )

        with self._lock:
            self._tasks[task_id] = task

        def _wrapper():
            with self._lock:
                task.status = TaskStatus.RUNNING
                task.started_at = time.time()
            try:
                result = fn(**(args or {}))
                with self._lock:
                    task.status = TaskStatus.COMPLETED
                    task.result = result
                    task.completed_at = time.time()
                    task.progress = 1.0
                emit_task_complete(task_id, True, f"Task '{name}' completed.")
                logger.info("Background task '%s' completed", name)
            except Exception as e:
                with self._lock:
                    task.status = TaskStatus.FAILED
                    task.error = str(e)
                    task.completed_at = time.time()
                emit_task_complete(task_id, False, f"Task '{name}' failed: {e}")
                logger.warning("Background task '%s' failed: %s", name, e)

        future = self._executor.submit(_wrapper)
        self._futures[task_id] = future
        # Drop the future once it finishes so _futures does not grow unbounded.
        def _drop(_f: object, _tid: str = task_id) -> None:
            self._forget(_tid)

        future.add_done_callback(_drop)
        logger.info("Submitted background task '%s' (id: %s)", name, task_id)
        return task_id

    def _forget(self, task_id: str) -> None:
        with self._lock:
            self._futures.pop(task_id, None)

    def cancel(self, task_id: str) -> bool:
        """Cancel a task if it hasn't started yet."""
        future = self._futures.get(task_id)
        if future and future.cancel():
            with self._lock:
                if task_id in self._tasks:
                    self._tasks[task_id].status = TaskStatus.CANCELLED
            return True
        return False

    def get_status(self, task_id: str) -> BackgroundTask | None:
        """Get task status."""
        with self._lock:
            return self._tasks.get(task_id)

    def list_tasks(self, status_filter: TaskStatus | None = None) -> list[BackgroundTask]:
        """List all tasks, optionally filtered by status."""
        with self._lock:
            tasks = list(self._tasks.values())
        if status_filter:
            tasks = [t for t in tasks if t.status == status_filter]
        tasks.sort(key=lambda t: t.created_at, reverse=True)
        return tasks

    def update_progress(self, task_id: str, progress: float, message: str = "") -> None:
        """Update task progress (0.0 - 1.0). Called from within task functions."""
        with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].progress = min(1.0, max(0.0, progress))
        emit_task_progress(task_id, progress, message)

    def shutdown(self) -> None:
        """Shutdown the executor."""
        self._executor.shutdown(wait=False)


# Module-level singleton
_orchestrator: TaskOrchestrator | None = None


def get_orchestrator() -> TaskOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = TaskOrchestrator()
    return _orchestrator
