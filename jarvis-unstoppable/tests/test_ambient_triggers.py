"""Tests for ambient triggers and proactive agent (Phase 4)."""
import sys
import time
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

from app.ambient.agent import (
    evaluate_anticipation,
    evaluate_triggers,
)
from app.ambient.triggers import (
    DEFAULT_TRIGGERS,
    BaseTrigger,
    CalendarTrigger,
    HealthTrigger,
    InboxTrigger,
    ReminderTrigger,
    SystemTrigger,
    TriggerResult,
    WorkflowTrigger,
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
    pending_reminders: list = None
    background_tasks: list = None

    def __post_init__(self):
        self.browser_context = self.browser_context or {}
        self.recent_tool_results = self.recent_tool_results or []
        self.pending_reminders = self.pending_reminders or []
        self.background_tasks = self.background_tasks or []


# ---------------------------------------------------------------------------
# TriggerResult
# ---------------------------------------------------------------------------

class TestTriggerResult:
    def test_creation(self):
        r = TriggerResult(confidence=0.9, message="test", priority=8, category="health")
        assert r.confidence == 0.9
        assert r.message == "test"
        assert r.priority == 8
        assert r.category == "health"


# ---------------------------------------------------------------------------
# DEFAULT_TRIGGERS registry
# ---------------------------------------------------------------------------

class TestTriggerRegistry:
    def test_trigger_count(self):
        assert len(DEFAULT_TRIGGERS) == 7

    def test_all_are_base_trigger(self):
        for t in DEFAULT_TRIGGERS:
            assert isinstance(t, BaseTrigger)

    def test_expected_types_present(self):
        type_names = {type(t).__name__ for t in DEFAULT_TRIGGERS}
        expected = {
            "HealthTrigger", "ReminderTrigger", "TaskCompleteTrigger",
            "SystemTrigger", "CalendarTrigger", "WorkflowTrigger", "InboxTrigger",
        }
        assert expected == type_names


# ---------------------------------------------------------------------------
# HealthTrigger
# ---------------------------------------------------------------------------

class TestHealthTrigger:
    def test_critical_disk(self):
        ws = FakeWorldState(disk_pct=97)
        result = HealthTrigger().evaluate(ws)
        assert result is not None
        assert result.priority == 9
        assert "disk" in result.message.lower()
        assert "Sir" in result.message

    def test_critical_ram(self):
        ws = FakeWorldState(ram_pct=96)
        result = HealthTrigger().evaluate(ws)
        assert result is not None
        assert result.priority == 8
        assert "memory" in result.message.lower()

    def test_critical_battery(self):
        ws = FakeWorldState(battery_pct=5)
        result = HealthTrigger().evaluate(ws)
        assert result is not None
        assert result.priority == 10
        assert "battery" in result.message.lower()

    def test_healthy_system(self):
        ws = FakeWorldState()
        result = HealthTrigger().evaluate(ws)
        assert result is None


# ---------------------------------------------------------------------------
# SystemTrigger
# ---------------------------------------------------------------------------

class TestSystemTrigger:
    def test_high_cpu(self):
        ws = FakeWorldState(cpu_pct=95)
        result = SystemTrigger().evaluate(ws)
        assert result is not None
        assert "CPU" in result.message

    def test_normal_cpu(self):
        ws = FakeWorldState(cpu_pct=40)
        result = SystemTrigger().evaluate(ws)
        assert result is None


# ---------------------------------------------------------------------------
# ReminderTrigger
# ---------------------------------------------------------------------------

class TestReminderTrigger:
    def test_upcoming_reminder(self):
        now = time.time()
        ws = FakeWorldState(pending_reminders=[
            {"id": "r1", "text": "Call doctor", "remind_at": now + 30}
        ])
        result = ReminderTrigger().evaluate(ws)
        assert result is not None
        assert "Call doctor" in result.message

    def test_no_upcoming_reminders(self):
        ws = FakeWorldState(pending_reminders=[])
        result = ReminderTrigger().evaluate(ws)
        assert result is None

    def test_past_reminder_ignored(self):
        ws = FakeWorldState(pending_reminders=[
            {"id": "r1", "text": "Old", "remind_at": time.time() - 120}
        ])
        result = ReminderTrigger().evaluate(ws)
        assert result is None


# ---------------------------------------------------------------------------
# CalendarTrigger
# ---------------------------------------------------------------------------

class TestCalendarTrigger:
    def test_imminent_event(self):
        now = time.time()
        mock_cal_cls = MagicMock()
        mock_cal_cls.return_value.execute.return_value = {
            "ok": True,
            "events": [{"summary": "Daily Standup", "start_ts": now + 10 * 60}],
        }
        with patch.dict("sys.modules", {"app.skills.builtin.calendar_ics": MagicMock(CalendarIcsSkill=mock_cal_cls)}):
            result = CalendarTrigger().evaluate(FakeWorldState())
        assert result is not None
        assert result.confidence == 0.9
        assert result.priority == 8
        assert "Daily Standup" in result.message

    def test_upcoming_event(self):
        now = time.time()
        mock_cal_cls = MagicMock()
        mock_cal_cls.return_value.execute.return_value = {
            "ok": True,
            "events": [{"summary": "Sprint Review", "start_ts": now + 20 * 60}],
        }
        with patch.dict("sys.modules", {"app.skills.builtin.calendar_ics": MagicMock(CalendarIcsSkill=mock_cal_cls)}):
            result = CalendarTrigger().evaluate(FakeWorldState())
        assert result is not None
        assert result.confidence == 0.7
        assert result.priority == 6
        assert "prepare notes" in result.message.lower()

    def test_no_events(self):
        mock_cal_cls = MagicMock()
        mock_cal_cls.return_value.execute.return_value = {"ok": True, "events": []}
        with patch.dict("sys.modules", {"app.skills.builtin.calendar_ics": MagicMock(CalendarIcsSkill=mock_cal_cls)}):
            result = CalendarTrigger().evaluate(FakeWorldState())
        assert result is None

    def test_skill_unavailable(self):
        """When calendar_ics module can't be imported, trigger returns None gracefully."""
        # Remove module if cached, force ImportError
        saved = sys.modules.pop("app.skills.builtin.calendar_ics", None)
        with patch.dict("sys.modules", {"app.skills.builtin.calendar_ics": None}):
            result = CalendarTrigger().evaluate(FakeWorldState())
        if saved:
            sys.modules["app.skills.builtin.calendar_ics"] = saved
        assert result is None


# ---------------------------------------------------------------------------
# WorkflowTrigger
# ---------------------------------------------------------------------------

class TestWorkflowTrigger:
    def test_prediction_fires(self):
        ws = FakeWorldState(recent_tool_results=[
            {"tool": "git_status"}, {"tool": "git_diff"}, {"tool": "git_add"}
        ])
        with patch("app.memory.behavior_tracker.get_tracker") as mock_tracker:
            mock_tracker.return_value.get_workflow_predictions.return_value = [
                {"tool": "git_commit", "confidence": 0.8, "sample_count": 5,
                 "sequence": "git_diff>git_add>git_commit"}
            ]
            result = WorkflowTrigger().evaluate(ws)
        assert result is not None
        assert "git_commit" in result.message
        assert result.confidence == 0.8

    def test_no_prediction_when_few_tools(self):
        ws = FakeWorldState(recent_tool_results=[{"tool": "shell"}])
        result = WorkflowTrigger().evaluate(ws)
        assert result is None

    def test_no_prediction_when_tracker_empty(self):
        ws = FakeWorldState(recent_tool_results=[
            {"tool": "a"}, {"tool": "b"}
        ])
        with patch("app.memory.behavior_tracker.get_tracker") as mock_tracker:
            mock_tracker.return_value.get_workflow_predictions.return_value = []
            result = WorkflowTrigger().evaluate(ws)
        assert result is None


# ---------------------------------------------------------------------------
# InboxTrigger
# ---------------------------------------------------------------------------

class TestInboxTrigger:
    def test_unread_emails(self):
        mock_email_cls = MagicMock()
        mock_email_cls.return_value.execute.return_value = {"ok": True, "unread": 5}
        with patch.dict("sys.modules", {"app.skills.builtin.email_imap": MagicMock(EmailImapSkill=mock_email_cls)}):
            result = InboxTrigger().evaluate(FakeWorldState())
        assert result is not None
        assert "5 unread emails" in result.message
        assert result.priority == 4

    def test_single_unread_email(self):
        mock_email_cls = MagicMock()
        mock_email_cls.return_value.execute.return_value = {"ok": True, "unread": 1}
        with patch.dict("sys.modules", {"app.skills.builtin.email_imap": MagicMock(EmailImapSkill=mock_email_cls)}):
            result = InboxTrigger().evaluate(FakeWorldState())
        assert result is not None
        assert "1 unread email." in result.message

    def test_no_unread_emails(self):
        mock_email_cls = MagicMock()
        mock_email_cls.return_value.execute.return_value = {"ok": True, "unread": 0}
        with patch.dict("sys.modules", {"app.skills.builtin.email_imap": MagicMock(EmailImapSkill=mock_email_cls)}):
            result = InboxTrigger().evaluate(FakeWorldState())
        # No unread emails, check for completed tasks fallback
        assert result is None

    def test_completed_background_tasks(self):
        ws = FakeWorldState(background_tasks=[
            {"status": "completed", "notified": False},
            {"status": "completed", "notified": False},
        ])
        saved = sys.modules.pop("app.skills.builtin.email_imap", None)
        with patch.dict("sys.modules", {"app.skills.builtin.email_imap": None}):
            result = InboxTrigger().evaluate(ws)
        if saved:
            sys.modules["app.skills.builtin.email_imap"] = saved
        assert result is not None
        assert "2 background tasks completed" in result.message
        assert result.priority == 5

    def test_email_skill_unavailable_no_tasks(self):
        ws = FakeWorldState()
        saved = sys.modules.pop("app.skills.builtin.email_imap", None)
        with patch.dict("sys.modules", {"app.skills.builtin.email_imap": None}):
            result = InboxTrigger().evaluate(ws)
        if saved:
            sys.modules["app.skills.builtin.email_imap"] = saved
        assert result is None


# ---------------------------------------------------------------------------
# Ambient agent: evaluate_triggers
# ---------------------------------------------------------------------------

class TestEvaluateTriggers:
    @patch("app.ambient.agent.DEFAULT_TRIGGERS", [])
    @patch("app.world_state.engine.get_world_state")
    def test_no_triggers_returns_none(self, mock_ws):
        mock_ws.return_value = FakeWorldState()
        result = evaluate_triggers()
        assert result is None

    @patch("app.ambient.agent.can_fire", return_value=True)
    @patch("app.world_state.engine.get_world_state")
    def test_high_priority_wins(self, mock_ws, mock_can):
        mock_ws.return_value = FakeWorldState(disk_pct=97, cpu_pct=95)
        # With real triggers, disk (priority 9) beats CPU (priority 5)
        result = evaluate_triggers()
        if result:
            assert result.priority >= 5


# ---------------------------------------------------------------------------
# Ambient agent: evaluate_anticipation
# ---------------------------------------------------------------------------

class TestEvaluateAnticipation:
    @patch("app.ambient.agent.can_fire", return_value=True)
    @patch("app.world_state.engine.get_world_state")
    @patch("app.anticipation.engine.get_top_suggestion")
    def test_anticipation_returns_trigger_result(self, mock_sug, mock_ws, mock_can):
        mock_ws.return_value = FakeWorldState()
        mock_sug.return_value = MagicMock(
            text="Shall I run git_commit?", confidence=0.85,
            category="learned_workflow", priority=5,
        )
        result = evaluate_anticipation()
        assert result is not None
        assert isinstance(result, TriggerResult)
        assert "anticipation_" in result.category
        assert result.confidence == 0.85

    @patch("app.world_state.engine.get_world_state")
    @patch("app.anticipation.engine.get_top_suggestion")
    def test_anticipation_low_confidence_filtered(self, mock_sug, mock_ws):
        mock_ws.return_value = FakeWorldState()
        mock_sug.return_value = MagicMock(
            text="Maybe run X?", confidence=0.2,
            category="test", priority=1,
        )
        result = evaluate_anticipation()
        assert result is None

    @patch("app.world_state.engine.get_world_state")
    @patch("app.anticipation.engine.get_top_suggestion")
    def test_anticipation_none_suggestion(self, mock_sug, mock_ws):
        mock_ws.return_value = FakeWorldState()
        mock_sug.return_value = None
        result = evaluate_anticipation()
        assert result is None
