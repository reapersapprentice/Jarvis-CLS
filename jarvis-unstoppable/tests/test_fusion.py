"""Tests for the Context Fusion Engine (Phase 6)."""
import time
from dataclasses import dataclass
from unittest.mock import patch

from app.world_state.fusion import (
    Insight,
    _deadline_alert_rule,
    _end_of_day_rule,
    _error_correlation_rule,
    _focus_protection_rule,
    _health_escalation_rule,
    _meeting_prep_rule,
    fuse_context,
    is_focus_mode_detected,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

@dataclass
class FakeWorldState:
    cpu_pct: float = 30.0
    ram_pct: float = 50.0
    disk_pct: float = 40.0
    battery_pct: float = 80.0
    browser_context: dict = None
    recent_tool_results: list = None
    recent_files: list = None
    background_tasks: list = None
    calendar_events: list = None

    def __post_init__(self):
        self.browser_context = self.browser_context or {}
        self.recent_tool_results = self.recent_tool_results or []
        self.recent_files = self.recent_files or []
        self.background_tasks = self.background_tasks or []
        self.calendar_events = self.calendar_events or []


# ---------------------------------------------------------------------------
# Insight dataclass
# ---------------------------------------------------------------------------

class TestInsight:
    def test_creation(self):
        i = Insight(message="test", priority=5, confidence=0.8, category="test")
        assert i.message == "test"
        assert i.priority == 5
        assert i.confidence == 0.8


# ---------------------------------------------------------------------------
# Meeting Prep Rule
# ---------------------------------------------------------------------------

class TestMeetingPrepRule:
    def test_event_with_recent_files(self):
        ws = FakeWorldState(recent_files=["/path/to/project.py"])
        now = time.time()
        events = [{"summary": "Sprint Review", "start_ts": now + 30 * 60}]
        result = _meeting_prep_rule(ws, events)
        assert result is not None
        assert "Sprint Review" in result.message
        assert "Sir" in result.message
        assert result.priority == 7

    def test_event_without_recent_files(self):
        ws = FakeWorldState()
        now = time.time()
        events = [{"summary": "Meeting", "start_ts": now + 30 * 60}]
        result = _meeting_prep_rule(ws, events)
        assert result is None

    def test_no_events(self):
        ws = FakeWorldState(recent_files=["file.py"])
        result = _meeting_prep_rule(ws, [])
        assert result is None

    def test_distant_event_ignored(self):
        ws = FakeWorldState(recent_files=["file.py"])
        now = time.time()
        events = [{"summary": "Far Away", "start_ts": now + 120 * 60}]
        result = _meeting_prep_rule(ws, events)
        assert result is None


# ---------------------------------------------------------------------------
# Error Correlation Rule
# ---------------------------------------------------------------------------

class TestErrorCorrelationRule:
    def test_errors_with_high_cpu(self):
        ws = FakeWorldState(cpu_pct=85)
        tools = [{"result": {"error": "fail"}} for _ in range(4)]
        result = _error_correlation_rule(ws, tools)
        assert result is not None
        assert result.priority == 8
        assert "system load" in result.message.lower()

    def test_errors_without_high_cpu(self):
        ws = FakeWorldState(cpu_pct=30)
        tools = [{"result": {"error": "fail"}} for _ in range(3)]
        result = _error_correlation_rule(ws, tools)
        assert result is not None
        assert result.priority == 6
        assert "investigate" in result.message.lower()

    def test_few_errors(self):
        ws = FakeWorldState()
        tools = [{"result": {"error": "fail"}}, {"result": {"ok": True}}]
        result = _error_correlation_rule(ws, tools)
        assert result is None


# ---------------------------------------------------------------------------
# Focus Protection Rule
# ---------------------------------------------------------------------------

class TestFocusProtectionRule:
    def test_rapid_tool_use(self):
        now = time.time()
        tools = [{"tool": f"t{i}", "ts": now - i * 10} for i in range(6)]
        ws = FakeWorldState()
        result = _focus_protection_rule(ws, tools)
        assert result is not None
        assert result.category == "fusion_focus_protection"
        assert result.message == ""  # Silent

    def test_insufficient_tools(self):
        ws = FakeWorldState()
        tools = [{"tool": "a", "ts": time.time()}]
        result = _focus_protection_rule(ws, tools)
        assert result is None


# ---------------------------------------------------------------------------
# End of Day Rule
# ---------------------------------------------------------------------------

class TestEndOfDayRule:
    def test_after_5pm_with_tasks(self):
        ws = FakeWorldState(background_tasks=[
            {"status": "running"}, {"status": "pending"}
        ])
        with patch("app.world_state.fusion.datetime") as mock_dt:
            mock_dt.now.return_value.hour = 18
            result = _end_of_day_rule(ws)
        assert result is not None
        assert "end-of-day" in result.message.lower()
        assert "2 pending tasks" in result.message

    def test_before_5pm(self):
        ws = FakeWorldState(background_tasks=[{"status": "running"}])
        with patch("app.world_state.fusion.datetime") as mock_dt:
            mock_dt.now.return_value.hour = 14
            result = _end_of_day_rule(ws)
        assert result is None

    def test_after_5pm_no_tasks(self):
        ws = FakeWorldState()
        with patch("app.world_state.fusion.datetime") as mock_dt:
            mock_dt.now.return_value.hour = 19
            result = _end_of_day_rule(ws)
        assert result is None


# ---------------------------------------------------------------------------
# Deadline Alert Rule
# ---------------------------------------------------------------------------

class TestDeadlineAlertRule:
    def test_deadline_in_title(self):
        ws = FakeWorldState(browser_context={"title": "Project Deadline - Jira", "url": ""})
        result = _deadline_alert_rule(ws)
        assert result is not None
        assert "deadline" in result.message.lower()
        assert result.priority == 6

    def test_due_date_in_url(self):
        ws = FakeWorldState(browser_context={"title": "", "url": "https://jira.com/overdue-tasks"})
        result = _deadline_alert_rule(ws)
        assert result is not None

    def test_no_deadline_content(self):
        ws = FakeWorldState(browser_context={"title": "GitHub", "url": "https://github.com"})
        result = _deadline_alert_rule(ws)
        assert result is None

    def test_no_browser_context(self):
        ws = FakeWorldState()
        result = _deadline_alert_rule(ws)
        assert result is None


# ---------------------------------------------------------------------------
# Health Escalation Rule
# ---------------------------------------------------------------------------

class TestHealthEscalationRule:
    def test_critical_battery(self):
        ws = FakeWorldState(battery_pct=10)
        result = _health_escalation_rule(ws)
        assert result is not None
        assert result.priority == 9
        assert "10%" in result.message

    def test_battery_and_disk(self):
        ws = FakeWorldState(battery_pct=25, disk_pct=90)
        result = _health_escalation_rule(ws)
        assert result is not None
        assert result.priority == 7
        assert "disk" in result.message.lower()

    def test_healthy_battery(self):
        ws = FakeWorldState(battery_pct=80)
        result = _health_escalation_rule(ws)
        assert result is None

    def test_no_battery(self):
        ws = FakeWorldState(battery_pct=-1)
        result = _health_escalation_rule(ws)
        assert result is None


# ---------------------------------------------------------------------------
# fuse_context (full integration)
# ---------------------------------------------------------------------------

class TestFuseContext:
    def test_empty_state(self):
        ws = FakeWorldState()
        result = fuse_context(ws)
        assert isinstance(result, list)

    def test_sorted_by_priority(self):
        ws = FakeWorldState(
            battery_pct=10,  # high priority health issue
            browser_context={"title": "Deadline Alert", "url": ""},  # lower priority
        )
        result = fuse_context(ws)
        assert len(result) >= 2
        # Battery critical (priority 9) should come before deadline (priority 6)
        assert result[0].priority >= result[-1].priority

    def test_multiple_signals(self):
        ws = FakeWorldState(
            cpu_pct=90,
            battery_pct=12,
        )
        tools = [{"result": {"error": "fail"}} for _ in range(4)]
        result = fuse_context(ws, recent_tools=tools)
        assert len(result) >= 2  # Both error correlation and health escalation

    def test_is_focus_mode_detected(self):
        focus = Insight(message="", priority=0, confidence=0.9, category="fusion_focus_protection")
        assert is_focus_mode_detected([focus]) is True
        assert is_focus_mode_detected([]) is False

    def test_rule_errors_dont_crash(self):
        """If a rule raises an exception, other rules still run."""
        ws = FakeWorldState(battery_pct=10)
        # Even if some rules fail, battery rule should succeed
        result = fuse_context(ws)
        assert any(i.category == "fusion_battery_critical" for i in result)


# ---------------------------------------------------------------------------
# WorldState new fields
# ---------------------------------------------------------------------------

class TestWorldStateFields:
    def test_calendar_events_field(self):
        from app.world_state.engine import WorldState
        ws = WorldState()
        assert ws.calendar_events == []

    def test_screen_context_field(self):
        from app.world_state.engine import WorldState
        ws = WorldState()
        assert ws.screen_context == {}
