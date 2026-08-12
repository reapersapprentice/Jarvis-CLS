"""Tests for the Anthropic native tool-use path."""
import types

import anthropic
import pytest

from app.llm.anthropic_adapter import AnthropicAdapter


class _Msgs:
    def __init__(self):
        self.last = None

    def create(self, **kw):
        self.last = kw
        return types.SimpleNamespace(
            content=[
                types.SimpleNamespace(type="text", text="ok"),
                types.SimpleNamespace(type="tool_use", name="time_date", input={"tz": "utc"}),
            ],
            usage=types.SimpleNamespace(input_tokens=3, output_tokens=2),
            stop_reason="tool_use",
        )


class _Client:
    def __init__(self, *a, **k):
        self.messages = _Msgs()


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.setattr(anthropic, "Anthropic", _Client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    return AnthropicAdapter()


def test_generate_with_tools_parses(adapter):
    tools = [{"name": "time_date", "description": "d", "input_schema": {"type": "object", "properties": {}}}]
    out = adapter.generate_with_tools("what time", tools)
    assert out["text"] == "ok"
    assert out["stop_reason"] == "tool_use"
    assert out["tool_calls"] == [{"name": "time_date", "args": {"tz": "utc"}}]
    assert adapter.last_usage == (3, 2)


def test_supports_tools_true(adapter):
    assert adapter.supports_tools() is True


def test_tools_passed_through(adapter):
    tools = [{"name": "x", "description": "", "input_schema": {"type": "object", "properties": {}}}]
    adapter.generate_with_tools("hi", tools)
    assert adapter._client.messages.last["tools"] == tools


def test_generate_messages_with_tools_includes_ids_and_raw(adapter):
    tools = [{"name": "time_date", "description": "d", "input_schema": {"type": "object", "properties": {}}}]
    out = adapter.generate_messages_with_tools([{"role": "user", "content": "hi"}], tools)
    assert out["tool_calls"] == [{"id": "", "name": "time_date", "args": {"tz": "utc"}}]
    assert out["raw_content"][0] == {"type": "text", "text": "ok"}
    assert out["raw_content"][1]["type"] == "tool_use"
    assert out["raw_content"][1]["name"] == "time_date"
    assert out["stop_reason"] == "tool_use"
