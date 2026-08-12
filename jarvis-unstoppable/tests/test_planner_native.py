"""Tests for native tool use inside the multi-step planner."""
from app import planner
from app.planner import _native_tools_active


class NativeLLM:
    """generate_fast -> classification; generate_with_tools -> step; generate -> synthesis."""

    def __init__(self, classification, step_result, synthesis):
        self._classification = classification
        self._step_result = step_result
        self._synthesis = synthesis

    def supports_tools(self):
        return True

    def generate_fast(self, prompt, json_mode=True, system=None):
        return self._classification

    def generate_with_tools(self, prompt, tools, system=None):
        return self._step_result

    def generate(self, prompt, json_mode=True, system=None):
        return self._synthesis


def test_planner_native_steps(monkeypatch):
    monkeypatch.setenv("JARVIS_NATIVE_TOOLS", "true")
    llm = NativeLLM(
        classification='{"plan_type":"multi_step","steps":["get weather","email it"]}',
        step_result={"text": "done", "tool_calls": [{"name": "weather", "args": {}}], "stop_reason": "tool_use"},
        synthesis='{"spoken_response":"All done, Sir.","memory_updates":[]}',
    )
    specs = [
        {"name": "weather", "description": "w", "args_schema": {}},
        {"name": "email_send", "description": "e", "args_schema": {}},
    ]
    plan = planner.decompose("get weather and email it", llm, specs, {})
    assert plan is not None
    assert plan.plan_type == "multi_step"
    assert len(plan.sub_plans) == 2
    assert plan.sub_plans[0].intent == "tool_use"
    assert plan.sub_plans[0].tool_calls[0].name == "weather"
    assert "Sir" in plan.spoken_response


def test_planner_native_disabled_uses_json(monkeypatch):
    monkeypatch.delenv("JARVIS_NATIVE_TOOLS", raising=False)
    called = {"tools": False}

    class LLM:
        def supports_tools(self):
            return True

        def generate_fast(self, p, json_mode=True, system=None):
            return '{"plan_type":"multi_step","steps":["a","b"]}'

        def generate_with_tools(self, p, tools, system=None):
            called["tools"] = True
            return {"text": "", "tool_calls": [], "stop_reason": "tool_use"}

        def generate(self, p, json_mode=True, system=None):
            return ('{"intent":"s","should_speak":false,"spoken_response":"ok",'
                    '"tool_calls":[{"name":"weather","args":{}}],"memory_updates":[]}')

    plan = planner.decompose("x", LLM(), [{"name": "weather", "description": "", "args_schema": {}}], {})
    assert plan is not None
    assert called["tools"] is False  # native path not used when the flag is off


def test_native_tools_active_gating(monkeypatch):
    class Cap:
        def supports_tools(self):
            return True

    class NoCap:
        pass

    monkeypatch.setenv("JARVIS_NATIVE_TOOLS", "true")
    assert _native_tools_active(Cap()) is True
    assert _native_tools_active(NoCap()) is False
    monkeypatch.setenv("JARVIS_NATIVE_TOOLS", "false")
    assert _native_tools_active(Cap()) is False
