"""Tests for native-tool-use routing: plan mapping, gating, resilient delegation."""
import pytest

from app.router import _should_use_native_tools, _tool_result_to_plan


class TestToolResultToPlan:
    def test_with_tool_calls_and_text(self):
        plan = _tool_result_to_plan({"text": "On it.", "tool_calls": [{"name": "time_date", "args": {}}]})
        assert plan.intent == "tool_use"
        assert plan.spoken_response == "On it."
        assert len(plan.tool_calls) == 1
        assert plan.tool_calls[0].name == "time_date"

    def test_tool_calls_no_text(self):
        plan = _tool_result_to_plan({"text": "", "tool_calls": [{"name": "notes_read", "args": {}}]})
        assert plan.spoken_response == "Done."
        # should_speak must stay consistent with a non-empty spoken_response
        assert plan.should_speak is True

    def test_empty_result(self):
        plan = _tool_result_to_plan({"text": "", "tool_calls": []})
        assert plan.spoken_response == ""
        assert plan.should_speak is False

    def test_chat_only(self):
        plan = _tool_result_to_plan({"text": "Hello.", "tool_calls": []})
        assert plan.intent == "chat"
        assert plan.should_speak is True

    def test_drops_unnamed_calls(self):
        plan = _tool_result_to_plan({"text": "x", "tool_calls": [{"args": {}}]})
        assert plan.tool_calls == []


class _NoTools:
    def generate(self, *a, **k):
        return "{}"


class _WithTools:
    def generate(self, *a, **k):
        return "{}"

    def generate_with_tools(self, *a, **k):
        return {"text": "", "tool_calls": [], "stop_reason": None}

    def supports_tools(self):
        return True


class TestShouldUseNative:
    def test_disabled_by_default(self, monkeypatch):
        monkeypatch.delenv("JARVIS_NATIVE_TOOLS", raising=False)
        assert _should_use_native_tools(_WithTools()) is False

    def test_enabled_and_capable(self, monkeypatch):
        monkeypatch.setenv("JARVIS_NATIVE_TOOLS", "true")
        assert _should_use_native_tools(_WithTools()) is True

    def test_enabled_but_incapable(self, monkeypatch):
        monkeypatch.setenv("JARVIS_NATIVE_TOOLS", "true")
        assert _should_use_native_tools(_NoTools()) is False


class TestResilientDelegation:
    def test_supports_and_delegate(self):
        from app.llm.selector import ResilientAdapter
        r = ResilientAdapter([_NoTools(), _WithTools()])
        assert r.supports_tools() is True
        assert r.generate_with_tools("hi", []) == {"text": "", "tool_calls": [], "stop_reason": None}

    def test_no_capable_raises(self):
        from app.llm.selector import ResilientAdapter
        r = ResilientAdapter([_NoTools()])
        assert r.supports_tools() is False
        with pytest.raises(RuntimeError):
            r.generate_with_tools("hi", [])

    def test_base_adapter_not_tool_capable(self):
        # A base-derived adapter inherits generate_with_tools but supports_tools()
        # is False, so hasattr would lie; supports_tools() must report False.
        from app.llm.selector import ResilientAdapter, RuleBasedAdapter
        r = ResilientAdapter([RuleBasedAdapter()])
        assert r.supports_tools() is False
        with pytest.raises(RuntimeError):
            r.generate_with_tools("hi", [])
