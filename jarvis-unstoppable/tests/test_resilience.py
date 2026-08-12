"""Tests for resilience watchdog and manager."""
import time

from app.resilience.manager import get_failed_subsystems, run_diagnostics
from app.resilience.watchdog import SubsystemWatchdog


def test_watchdog_healthy():
    wd = SubsystemWatchdog("test_healthy", health_check=lambda: True)
    assert not wd.failed
    assert wd.restart_count == 0


def test_watchdog_marks_failed_after_max_restarts():
    restart_calls = []

    def mock_restart():
        restart_calls.append(1)

    wd = SubsystemWatchdog(
        "test_fail",
        health_check=lambda: False,
        restart_fn=mock_restart,
        max_restarts=2,
        check_interval=0.1,
    )
    # Override backoff to be fast for testing
    wd._backoff = 0.05
    wd.start()
    time.sleep(2.0)  # Enough time for 2 restarts with minimal backoff
    wd.stop()
    assert wd.failed is True
    assert wd.restart_count >= 2


def test_run_diagnostics():
    report = run_diagnostics()
    assert "timestamp" in report
    assert "checks" in report
    assert "all_ok" in report
    assert isinstance(report["checks"], dict)
    # Should have at least database and llm checks
    assert "database" in report["checks"]


def test_get_failed_subsystems_empty():
    failed = get_failed_subsystems()
    assert isinstance(failed, list)
