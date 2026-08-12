"""Tests for anticipation engine and patterns."""


def test_time_of_day_pattern():
    from app.anticipation.patterns import TimeOfDayPattern
    pattern = TimeOfDayPattern()
    assert hasattr(pattern, "evaluate")


def test_workflow_pattern():
    from app.anticipation.patterns import WorkflowPattern
    pattern = WorkflowPattern()
    assert hasattr(pattern, "evaluate")


def test_suggestion_dataclass():
    from app.anticipation.patterns import Suggestion
    s = Suggestion(text="Test", confidence=0.8, category="test", priority=5)
    assert s.text == "Test"
    assert s.confidence == 0.8
    assert "test" in str(s)


def test_generate_suggestions_with_none_state():
    from app.anticipation.engine import generate_suggestions
    suggestions = generate_suggestions(world_state=None)
    assert isinstance(suggestions, list)


def test_get_top_suggestion_with_none_state():
    from app.anticipation.engine import get_top_suggestion
    result = get_top_suggestion(world_state=None)
    # May be None or a Suggestion depending on time-of-day
    assert result is None or hasattr(result, "text")


def test_default_patterns_registered():
    from app.anticipation.patterns import DEFAULT_PATTERNS
    assert len(DEFAULT_PATTERNS) >= 4
