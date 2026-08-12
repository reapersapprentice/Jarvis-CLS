"""Tests for the bounded agentic tool loop."""
from app.llm.agent_loop import _stringify, run_agent


class ScriptedAdapter:
    """tool_use on step 1, plain text on step 2."""

    def __init__(self):
        self.calls = 0
        self.seen_messages = []

    def generate_messages_with_tools(self, messages, tools, system=None):
        self.calls += 1
        self.seen_messages.append(list(messages))
        if self.calls == 1:
            return {
                "text": "",
                "tool_calls": [{"id": "t1", "name": "time_date", "args": {}}],
                "raw_content": [{"type": "tool_use", "id": "t1", "name": "time_date", "input": {}}],
                "stop_reason": "tool_use",
            }
        return {
            "text": "It is noon.",
            "tool_calls": [],
            "raw_content": [{"type": "text", "text": "It is noon."}],
            "stop_reason": "end_turn",
        }


def test_runs_tools_then_finishes():
    exec_calls = []

    def execute(name, args):
        exec_calls.append((name, args))
        return {"time": "12:00"}

    a = ScriptedAdapter()
    out = run_agent("what time is it", [], a, execute, max_steps=5)
    assert out["text"] == "It is noon."
    assert out["steps"] == 2
    assert out["tool_calls"] == [{"name": "time_date", "args": {}}]
    assert exec_calls == [("time_date", {})]

    last = a.seen_messages[-1]
    assert [m["role"] for m in last] == ["user", "assistant", "user"]
    tr = last[-1]["content"][0]
    assert tr["type"] == "tool_result"
    assert tr["tool_use_id"] == "t1"
    assert tr["is_error"] is False


def test_stops_at_max_steps():
    class Always:
        def generate_messages_with_tools(self, messages, tools, system=None):
            return {
                "text": "loop",
                "tool_calls": [{"id": "x", "name": "noop", "args": {}}],
                "raw_content": [{"type": "tool_use", "id": "x", "name": "noop", "input": {}}],
                "stop_reason": "tool_use",
            }

    out = run_agent("go", [], Always(), lambda n, a: "ok", max_steps=3)
    assert out["steps"] == 3
    assert len(out["tool_calls"]) == 3


def test_tool_error_captured():
    class One:
        def __init__(self):
            self.n = 0

        def generate_messages_with_tools(self, m, t, system=None):
            self.n += 1
            if self.n == 1:
                return {
                    "text": "",
                    "tool_calls": [{"id": "e", "name": "boom", "args": {}}],
                    "raw_content": [{"type": "tool_use", "id": "e", "name": "boom", "input": {}}],
                    "stop_reason": "tool_use",
                }
            return {"text": "handled", "tool_calls": [], "raw_content": [], "stop_reason": "end_turn"}

    def execute(n, a):
        raise ValueError("nope")

    out = run_agent("x", [], One(), execute, max_steps=5)
    assert out["text"] == "handled"
    assert out["steps"] == 2


def test_stringify():
    assert _stringify("x") == "x"
    assert _stringify({"a": 1}) == '{"a": 1}'
