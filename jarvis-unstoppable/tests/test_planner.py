"""Tests for the hierarchical multi-step planner (Phase 2)."""
import json
from unittest.mock import MagicMock

from app.planner import (
    MAX_STEPS,
    _classify_request,
    _execute_step,
    _safe_parse,
    _synthesize_results,
    decompose,
)
from app.schema import ToolCallPlan

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_llm(response_dict: dict) -> MagicMock:
    """Create a mock LLM adapter that returns the given dict as JSON."""
    llm = MagicMock()
    llm.generate.return_value = json.dumps(response_dict)
    # Classification uses the fast tier; mirror it to the same mock.
    llm.generate_fast = llm.generate
    return llm


def _multi_response_llm(responses: list[dict]) -> MagicMock:
    """Create a mock LLM that returns different responses on successive calls."""
    llm = MagicMock()
    llm.generate.side_effect = [json.dumps(r) for r in responses]
    # Fast tier (classification) and strong tier share one call sequence.
    llm.generate_fast = llm.generate
    return llm


TOOL_SPECS = [
    {"name": "weather", "description": "Get weather", "args_schema": {}},
    {"name": "email_send", "description": "Send email", "args_schema": {}},
    {"name": "web_search", "description": "Search the web", "args_schema": {}},
]


# ---------------------------------------------------------------------------
# _safe_parse
# ---------------------------------------------------------------------------

class TestSafeParse:
    def test_valid_json(self):
        assert _safe_parse('{"key": "value"}') == {"key": "value"}

    def test_json_with_markdown(self):
        raw = '```json\n{"key": "value"}\n```'
        assert _safe_parse(raw) == {"key": "value"}

    def test_invalid_json_returns_none(self):
        assert _safe_parse("not json at all") is None

    def test_empty_string(self):
        assert _safe_parse("") is None

    def test_whitespace_around_json(self):
        assert _safe_parse('  {"a": 1}  ') == {"a": 1}


# ---------------------------------------------------------------------------
# _classify_request
# ---------------------------------------------------------------------------

class TestClassifyRequest:
    def test_single_step(self):
        llm = _mock_llm({"plan_type": "single"})
        result = _classify_request("What's the weather?", llm)
        assert result["plan_type"] == "single"

    def test_multi_step(self):
        llm = _mock_llm({
            "plan_type": "multi_step",
            "steps": ["Search for weather", "Email results to user"],
        })
        result = _classify_request("Find the weather and email it to me", llm)
        assert result["plan_type"] == "multi_step"
        assert len(result["steps"]) == 2

    def test_llm_error_returns_none(self):
        llm = MagicMock()
        llm.generate.side_effect = RuntimeError("API error")
        result = _classify_request("anything", llm)
        assert result is None


# ---------------------------------------------------------------------------
# _execute_step
# ---------------------------------------------------------------------------

class TestExecuteStep:
    def test_successful_step(self):
        llm = _mock_llm({
            "intent": "get_weather",
            "should_speak": False,
            "spoken_response": "Weather is sunny.",
            "tool_calls": [{"name": "weather", "args": {"city": "NYC"}}],
            "memory_updates": [],
        })
        plan = _execute_step(
            step_num=1, total_steps=2,
            step_desc="Get current weather",
            user_utterance="Find weather and email it",
            llm=llm, tools_blob="- weather: Get weather",
            previous_results=[],
        )
        assert isinstance(plan, ToolCallPlan)
        assert plan.step_summary == "Get current weather"
        assert len(plan.tool_calls) == 1
        assert plan.tool_calls[0].name == "weather"
        assert "sunny" in plan.spoken_response

    def test_step_with_previous_results(self):
        llm = _mock_llm({
            "intent": "send_email",
            "should_speak": False,
            "spoken_response": "Email sent.",
            "tool_calls": [{"name": "email_send", "args": {"body": "sunny"}}],
            "memory_updates": [],
        })
        plan = _execute_step(
            step_num=2, total_steps=2,
            step_desc="Email the weather",
            user_utterance="Find weather and email it",
            llm=llm, tools_blob="- email_send: Send email",
            previous_results=["Step 1 (Get weather): Weather is sunny."],
        )
        assert plan.tool_calls[0].name == "email_send"

    def test_step_llm_error(self):
        llm = MagicMock()
        llm.generate.side_effect = RuntimeError("LLM down")
        plan = _execute_step(
            step_num=1, total_steps=1,
            step_desc="Do something",
            user_utterance="test",
            llm=llm, tools_blob="",
            previous_results=[],
        )
        assert plan.intent == "step_error"
        assert "error" in plan.spoken_response.lower()


# ---------------------------------------------------------------------------
# _synthesize_results
# ---------------------------------------------------------------------------

class TestSynthesizeResults:
    def test_successful_synthesis(self):
        llm = _mock_llm({
            "spoken_response": "Weather is sunny in NYC and the email has been sent, Sir.",
            "memory_updates": [{"key": "last_weather", "value": "sunny", "kind": "fact"}],
        })
        result = _synthesize_results(
            "Find weather and email it",
            ["Step 1 (Get weather): Sunny in NYC", "Step 2 (Email): Email sent"],
            llm,
        )
        assert "Sir" in result["spoken_response"]
        assert len(result["memory_updates"]) == 1

    def test_synthesis_fallback(self):
        llm = MagicMock()
        llm.generate.side_effect = RuntimeError("fail")
        result = _synthesize_results(
            "test",
            ["Step 1 (A): Result A", "Step 2 (B): Result B"],
            llm,
        )
        assert "Result A" in result["spoken_response"]
        assert "Result B" in result["spoken_response"]


# ---------------------------------------------------------------------------
# decompose (full integration)
# ---------------------------------------------------------------------------

class TestDecompose:
    def test_single_step_returns_none(self):
        llm = _mock_llm({"plan_type": "single"})
        result = decompose("What's the weather?", llm, TOOL_SPECS, {})
        assert result is None

    def test_multi_step_returns_plan(self):
        responses = [
            # Classification
            {"plan_type": "multi_step", "steps": ["Search weather", "Send email"]},
            # Step 1
            {"intent": "search", "should_speak": False,
             "spoken_response": "Weather is sunny.",
             "tool_calls": [{"name": "weather", "args": {}}],
             "memory_updates": []},
            # Step 2
            {"intent": "send", "should_speak": False,
             "spoken_response": "Email sent.",
             "tool_calls": [{"name": "email_send", "args": {"body": "sunny"}}],
             "memory_updates": [{"key": "emailed_weather", "value": "true", "kind": "fact"}]},
            # Synthesis
            {"spoken_response": "Weather is sunny and the email has been sent, Sir.",
             "memory_updates": []},
        ]
        llm = _multi_response_llm(responses)
        result = decompose("Find weather and email it", llm, TOOL_SPECS, {})

        assert result is not None
        assert result.plan_type == "multi_step"
        assert len(result.sub_plans) == 2
        assert result.sub_plans[0].tool_calls[0].name == "weather"
        assert result.sub_plans[1].tool_calls[0].name == "email_send"
        assert "Sir" in result.spoken_response
        # Memory updates from sub-plans should be merged
        assert any(m.key == "emailed_weather" for m in result.memory_updates)

    def test_classification_error_returns_none(self):
        llm = MagicMock()
        llm.generate.side_effect = RuntimeError("API error")
        result = decompose("anything", llm, TOOL_SPECS, {})
        assert result is None

    def test_max_steps_enforced(self):
        steps = [f"Step {i}" for i in range(10)]
        responses = [
            {"plan_type": "multi_step", "steps": steps},
        ]
        # Add step responses and synthesis for MAX_STEPS
        for i in range(MAX_STEPS):
            responses.append({
                "intent": f"step_{i}", "should_speak": False,
                "spoken_response": f"Step {i} done.",
                "tool_calls": [], "memory_updates": [],
            })
        responses.append({"spoken_response": "Done.", "memory_updates": []})

        llm = _multi_response_llm(responses)
        result = decompose("complex request", llm, TOOL_SPECS, {})
        assert result is not None
        assert len(result.sub_plans) == MAX_STEPS

    def test_single_step_classification_returns_none(self):
        """If classification returns only 1 step, treat as single."""
        llm = _mock_llm({"plan_type": "multi_step", "steps": ["Just one step"]})
        result = decompose("simple request", llm, TOOL_SPECS, {})
        assert result is None


# ---------------------------------------------------------------------------
# Schema extensions
# ---------------------------------------------------------------------------

class TestSchemaExtensions:
    def test_plan_type_default(self):
        plan = ToolCallPlan()
        assert plan.plan_type == "single"
        assert plan.step_summary == ""
        assert plan.sub_plans == []

    def test_plan_type_multi_step(self):
        plan = ToolCallPlan(
            plan_type="multi_step",
            step_summary="Overall plan",
            sub_plans=[
                ToolCallPlan(step_summary="Step 1"),
                ToolCallPlan(step_summary="Step 2"),
            ],
        )
        assert plan.plan_type == "multi_step"
        assert len(plan.sub_plans) == 2
        assert plan.sub_plans[0].step_summary == "Step 1"

    def test_nested_sub_plans(self):
        """Sub-plans can themselves have sub-plans (though we don't go deeper than 1 level)."""
        plan = ToolCallPlan(
            sub_plans=[
                ToolCallPlan(sub_plans=[ToolCallPlan(step_summary="nested")])
            ]
        )
        assert plan.sub_plans[0].sub_plans[0].step_summary == "nested"

    def test_json_schema_includes_plan_type(self):
        from app.schema import tool_call_plan_json_schema
        schema = tool_call_plan_json_schema()
        assert "plan_type" in str(schema)
        assert "sub_plans" in str(schema)
