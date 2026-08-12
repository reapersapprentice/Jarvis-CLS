"""Tests for the anticipation engine and learned patterns (Phase 4)."""
import time
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

from app.anticipation.engine import (
    _call_evaluate,
    generate_suggestions,
    get_suggestions_by_category,
    get_top_suggestion,
)
from app.anticipation.patterns import (
    CalendarAwarePattern,
    ErrorRecoveryPattern,
    LearnedWorkflowPattern,
    ProjectContextPattern,
    Suggestion,
    TimeOfDayPattern,
    WorkflowPattern,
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

    def __post_init__(self):
        self.browser_context = self.browser_context or {}
        self.recent_tool_results = self.recent_tool_results or []
        self.pending_reminders = self.pending_reminders or []


# ---------------------------------------------------------------------------
# Suggestion dataclass
# ---------------------------------------------------------------------------

class TestSuggestion:
    def test_suggestion_str(self):
        s = Suggestion(text="hello", confidence=0.8, category="test", priority=5)
        assert "[test:0.8]" in str(s)
        assert "hello" in str(s)

    def test_suggestion_default_priority(self):
        s = Suggestion(text="x", confidence=0.5, category="c")
        assert s.priority == 5


# ---------------------------------------------------------------------------
# TimeOfDayPattern
# ---------------------------------------------------------------------------

class TestTimeOfDayPattern:
    def test_morning_suggestion(self):
        pattern = TimeOfDayPattern()
        ws = FakeWorldState()
        with patch("app.anticipation.patterns.datetime") as mock_dt:
            mock_dt.now.return_value.hour = 8
            result = pattern.evaluate(ws, [])
        assert result is not None
        assert result.category in ("time_of_day", "learned_time")
        assert "Sir" in result.text

    def test_evening_suggestion(self):
        pattern = TimeOfDayPattern()
        ws = FakeWorldState()
        with patch("app.anticipation.patterns.datetime") as mock_dt:
            mock_dt.now.return_value.hour = 18
            # Mock behavior tracker to return nothing (use fallback)
            with patch("app.memory.behavior_tracker.get_tracker") as mock_tracker:
                mock_tracker.return_value.get_time_predictions.return_value = []
                result = pattern.evaluate(ws, [])
        assert result is not None
        assert "Sir" in result.text
        assert result.category == "time_of_day"

    def test_no_suggestion_midday(self):
        pattern = TimeOfDayPattern()
        ws = FakeWorldState()
        with patch("app.anticipation.patterns.datetime") as mock_dt:
            mock_dt.now.return_value.hour = 12
            with patch("app.memory.behavior_tracker.get_tracker") as mock_tracker:
                mock_tracker.return_value.get_time_predictions.return_value = []
                result = pattern.evaluate(ws, [])
        assert result is None

    def test_learned_time_preference(self):
        pattern = TimeOfDayPattern()
        ws = FakeWorldState()
        with patch("app.anticipation.patterns.datetime") as mock_dt:
            mock_dt.now.return_value.hour = 14
            with patch("app.memory.behavior_tracker.get_tracker") as mock_tracker:
                mock_tracker.return_value.get_time_predictions.return_value = [
                    {"action": "weather_check", "confidence": 0.8, "sample_count": 5}
                ]
                result = pattern.evaluate(ws, [])
        assert result is not None
        assert result.category == "learned_time"
        assert "weather_check" in result.text
        assert result.confidence == 0.8


# ---------------------------------------------------------------------------
# WorkflowPattern
# ---------------------------------------------------------------------------

class TestWorkflowPattern:
    def test_file_review_detected(self):
        pattern = WorkflowPattern()
        ws = FakeWorldState()
        recent = [{"tool": "files_readonly"}, {"tool": "shell_command"}]
        result = pattern.evaluate(ws, recent)
        assert result is not None
        assert result.category == "workflow"

    def test_no_suggestion_with_few_tools(self):
        pattern = WorkflowPattern()
        ws = FakeWorldState()
        result = pattern.evaluate(ws, [{"tool": "shell_command"}])
        assert result is None


# ---------------------------------------------------------------------------
# ErrorRecoveryPattern
# ---------------------------------------------------------------------------

class TestErrorRecoveryPattern:
    def test_error_detected(self):
        pattern = ErrorRecoveryPattern()
        ws = FakeWorldState()
        recent = [{"tool": "shell", "result": {"error": "command not found"}}]
        result = pattern.evaluate(ws, recent)
        assert result is not None
        assert result.category == "error_recovery"
        assert result.confidence == 0.7

    def test_no_error_no_suggestion(self):
        pattern = ErrorRecoveryPattern()
        ws = FakeWorldState()
        recent = [{"tool": "shell", "result": {"ok": True}}]
        result = pattern.evaluate(ws, recent)
        assert result is None


# ---------------------------------------------------------------------------
# LearnedWorkflowPattern
# ---------------------------------------------------------------------------

class TestLearnedWorkflowPattern:
    def test_prediction_returned(self):
        pattern = LearnedWorkflowPattern()
        ws = FakeWorldState()
        recent = [{"tool": "git_status"}, {"tool": "git_diff"}]
        with patch("app.memory.behavior_tracker.get_tracker") as mock_tracker:
            mock_tracker.return_value.get_workflow_predictions.return_value = [
                {"tool": "git_commit", "confidence": 0.85, "sample_count": 10,
                 "sequence": "git_status>git_diff>git_commit"}
            ]
            result = pattern.evaluate(ws, recent)
        assert result is not None
        assert result.category == "learned_workflow"
        assert "git_commit" in result.text
        assert result.confidence == 0.85

    def test_no_prediction_when_insufficient_tools(self):
        pattern = LearnedWorkflowPattern()
        ws = FakeWorldState()
        result = pattern.evaluate(ws, [{"tool": "shell"}])
        assert result is None

    def test_no_prediction_when_tracker_empty(self):
        pattern = LearnedWorkflowPattern()
        ws = FakeWorldState()
        recent = [{"tool": "a"}, {"tool": "b"}]
        with patch("app.memory.behavior_tracker.get_tracker") as mock_tracker:
            mock_tracker.return_value.get_workflow_predictions.return_value = []
            result = pattern.evaluate(ws, recent)
        assert result is None


# ---------------------------------------------------------------------------
# CalendarAwarePattern
# ---------------------------------------------------------------------------

class TestCalendarAwarePattern:
    def test_imminent_event(self):
        pattern = CalendarAwarePattern()
        ws = FakeWorldState()
        now = time.time()
        mock_cal_cls = MagicMock()
        mock_cal_cls.return_value.execute.return_value = {
            "ok": True,
            "events": [
                {"summary": "Team Standup", "start_ts": now + 15 * 60}
            ],
        }
        with patch.dict("sys.modules", {"app.skills.builtin.calendar_ics": MagicMock(CalendarIcsSkill=mock_cal_cls)}):
            result = pattern.evaluate(ws)
        assert result is not None
        assert result.category == "calendar"
        assert "Team Standup" in result.text
        assert result.confidence == 0.8
        assert result.priority == 7

    def test_upcoming_event(self):
        pattern = CalendarAwarePattern()
        ws = FakeWorldState()
        now = time.time()
        mock_cal_cls = MagicMock()
        mock_cal_cls.return_value.execute.return_value = {
            "ok": True,
            "events": [
                {"summary": "Review", "start_ts": now + 45 * 60}
            ],
        }
        with patch.dict("sys.modules", {"app.skills.builtin.calendar_ics": MagicMock(CalendarIcsSkill=mock_cal_cls)}):
            result = pattern.evaluate(ws)
        assert result is not None
        assert result.confidence == 0.5
        assert result.priority == 4

    def test_no_events(self):
        pattern = CalendarAwarePattern()
        ws = FakeWorldState()
        mock_cal_cls = MagicMock()
        mock_cal_cls.return_value.execute.return_value = {"ok": True, "events": []}
        with patch.dict("sys.modules", {"app.skills.builtin.calendar_ics": MagicMock(CalendarIcsSkill=mock_cal_cls)}):
            result = pattern.evaluate(ws)
        assert result is None


# ---------------------------------------------------------------------------
# ProjectContextPattern
# ---------------------------------------------------------------------------

class TestProjectContextPattern:
    def test_github_detected(self):
        pattern = ProjectContextPattern()
        ws = FakeWorldState(browser_context={"url": "https://github.com/user/repo", "title": "repo"})
        result = pattern.evaluate(ws)
        assert result is not None
        assert result.category == "project_context"
        assert "code repository" in result.text

    def test_figma_detected(self):
        pattern = ProjectContextPattern()
        ws = FakeWorldState(browser_context={"url": "https://figma.com/design/abc", "title": "Design"})
        result = pattern.evaluate(ws)
        assert result is not None
        assert "design work" in result.text

    def test_no_browser_context(self):
        pattern = ProjectContextPattern()
        ws = FakeWorldState()
        result = pattern.evaluate(ws)
        assert result is None

    def test_unrecognized_url(self):
        pattern = ProjectContextPattern()
        ws = FakeWorldState(browser_context={"url": "https://example.com", "title": "Example"})
        result = pattern.evaluate(ws)
        assert result is None


# ---------------------------------------------------------------------------
# Engine: _call_evaluate
# ---------------------------------------------------------------------------

class TestCallEvaluate:
    def test_single_param_pattern(self):
        """Patterns with only world_state param receive it correctly."""
        pattern = ProjectContextPattern()
        ws = FakeWorldState(browser_context={"url": "https://github.com/x", "title": "x"})
        result = _call_evaluate(pattern, ws, [], [])
        assert result is not None

    def test_two_param_pattern_tools(self):
        """Patterns with (world_state, recent_tools) receive both."""
        pattern = WorkflowPattern()
        ws = FakeWorldState()
        tools = [{"tool": "files_readonly"}, {"tool": "shell"}]
        result = _call_evaluate(pattern, ws, tools, [])
        assert result is not None

    def test_two_param_pattern_prefs(self):
        """Patterns with (world_state, preferences) receive prefs."""
        pattern = CalendarAwarePattern()
        ws = FakeWorldState()
        mock_cal_cls = MagicMock()
        mock_cal_cls.return_value.execute.return_value = {"ok": True, "events": []}
        with patch.dict("sys.modules", {"app.skills.builtin.calendar_ics": MagicMock(CalendarIcsSkill=mock_cal_cls)}):
            result = _call_evaluate(pattern, ws, [], [{"key": "x"}])
        assert result is None  # no events, so None — but no crash


# ---------------------------------------------------------------------------
# Engine: generate_suggestions
# ---------------------------------------------------------------------------

class TestGenerateSuggestions:
    @patch("app.anticipation.engine.DEFAULT_PATTERNS", [])
    def test_empty_patterns(self):
        ws = FakeWorldState()
        result = generate_suggestions(ws)
        assert result == []

    def test_filters_low_confidence(self):
        """Suggestions below _MIN_CONFIDENCE are excluded."""

        class LowConfPattern:
            def evaluate(self, ws):
                return Suggestion(text="low", confidence=0.1, category="test")

        with patch("app.anticipation.engine.DEFAULT_PATTERNS", [LowConfPattern()]):
            result = generate_suggestions(FakeWorldState())
        assert len(result) == 0

    def test_sorts_by_priority_then_confidence(self):
        class PatternA:
            def evaluate(self, ws):
                return Suggestion(text="a", confidence=0.9, category="a", priority=3)

        class PatternB:
            def evaluate(self, ws):
                return Suggestion(text="b", confidence=0.5, category="b", priority=7)

        with patch("app.anticipation.engine.DEFAULT_PATTERNS", [PatternA(), PatternB()]):
            result = generate_suggestions(FakeWorldState())
        assert len(result) == 2
        assert result[0].text == "b"  # higher priority
        assert result[1].text == "a"

    def test_max_suggestions_limit(self):
        class ManyPattern:
            def __init__(self, n):
                self.n = n

            def evaluate(self, ws):
                return Suggestion(text=f"s{self.n}", confidence=0.6, category=f"c{self.n}")

        patterns = [ManyPattern(i) for i in range(20)]
        with patch("app.anticipation.engine.DEFAULT_PATTERNS", patterns):
            result = generate_suggestions(FakeWorldState())
        assert len(result) <= 10  # _MAX_SUGGESTIONS


# ---------------------------------------------------------------------------
# Engine: get_top_suggestion / get_suggestions_by_category
# ---------------------------------------------------------------------------

class TestEngineHelpers:
    def test_get_top_suggestion_returns_highest(self):
        class HighPri:
            def evaluate(self, ws):
                return Suggestion(text="high", confidence=0.9, category="h", priority=9)

        class LowPri:
            def evaluate(self, ws):
                return Suggestion(text="low", confidence=0.5, category="l", priority=1)

        with patch("app.anticipation.engine.DEFAULT_PATTERNS", [LowPri(), HighPri()]):
            result = get_top_suggestion(FakeWorldState())
        assert result is not None
        assert result.text == "high"

    def test_get_top_suggestion_none_when_empty(self):
        with patch("app.anticipation.engine.DEFAULT_PATTERNS", []):
            assert get_top_suggestion(FakeWorldState()) is None

    def test_get_suggestions_by_category(self):
        class CatA:
            def evaluate(self, ws):
                return Suggestion(text="a", confidence=0.6, category="alpha")

        class CatB:
            def evaluate(self, ws):
                return Suggestion(text="b", confidence=0.7, category="beta")

        with patch("app.anticipation.engine.DEFAULT_PATTERNS", [CatA(), CatB()]):
            result = get_suggestions_by_category(FakeWorldState(), "alpha")
        assert len(result) == 1
        assert result[0].category == "alpha"


# ---------------------------------------------------------------------------
# Engine: error handling
# ---------------------------------------------------------------------------

class TestEngineErrorHandling:
    def test_pattern_exception_skipped(self):
        class BrokenPattern:
            def evaluate(self, ws):
                raise RuntimeError("boom")

        class GoodPattern:
            def evaluate(self, ws):
                return Suggestion(text="ok", confidence=0.8, category="good")

        with patch("app.anticipation.engine.DEFAULT_PATTERNS", [BrokenPattern(), GoodPattern()]):
            result = generate_suggestions(FakeWorldState())
        assert len(result) == 1
        assert result[0].text == "ok"

    def test_pattern_without_evaluate_skipped(self):
        class NoEval:
            pass

        with patch("app.anticipation.engine.DEFAULT_PATTERNS", [NoEval()]):
            result = generate_suggestions(FakeWorldState())
        assert result == []
