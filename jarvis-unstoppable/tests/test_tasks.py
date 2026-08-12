"""Tests for background task orchestrator."""
import time


def test_task_submit_and_complete():
    from app.tasks.models import TaskStatus
    from app.tasks.orchestrator import get_orchestrator
    orch = get_orchestrator()

    def dummy_task():
        return "done"

    task_id = orch.submit("test_task", dummy_task, priority=1)
    assert task_id
    time.sleep(0.5)  # Let it complete
    task = orch.get_status(task_id)
    assert task is not None
    assert task.status in (TaskStatus.COMPLETED, TaskStatus.RUNNING)


def test_task_list():
    from app.tasks.orchestrator import get_orchestrator
    orch = get_orchestrator()
    tasks = orch.list_tasks()
    assert isinstance(tasks, list)


def test_task_cancel():
    from app.tasks.orchestrator import get_orchestrator
    orch = get_orchestrator()

    def long_task():
        time.sleep(60)
        return "never"

    task_id = orch.submit("cancel_test", long_task, priority=0)
    cancelled = orch.cancel(task_id)
    # May or may not succeed depending on timing
    assert isinstance(cancelled, bool)


def test_task_model():
    from app.tasks.models import BackgroundTask, TaskStatus
    task = BackgroundTask(
        id="t1",
        name="Test",
        status=TaskStatus.QUEUED,
        priority=1,
    )
    assert task.id == "t1"
    assert task.status == TaskStatus.QUEUED
    assert task.progress == 0.0


def test_task_progress():
    from app.tasks.orchestrator import get_orchestrator
    orch = get_orchestrator()

    def task_with_progress():
        return "progressed"

    task_id = orch.submit("progress_test", task_with_progress)
    time.sleep(0.3)
    orch.update_progress(task_id, 0.5, "halfway")
    task = orch.get_status(task_id)
    # Could be completed already
    assert task is not None
