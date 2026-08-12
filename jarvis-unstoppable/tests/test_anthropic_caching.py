"""Tests for Anthropic adapter: prompt caching, message array, usage capture."""
import types

import anthropic
import pytest

from app.llm.anthropic_adapter import AnthropicAdapter, _system_param


class TestSystemParam:
    def test_none(self):
        assert _system_param(None, True) is None

    def test_no_cache(self):
        assert _system_param("sys", False) == "sys"

    def test_cache_block(self):
        out = _system_param("sys", True)
        assert isinstance(out, list)
        assert out[0]["text"] == "sys"
        assert out[0]["cache_control"] == {"type": "ephemeral"}


class _FakeMessages:
    def __init__(self):
        self.last_kwargs = None

    def create(self, **kwargs):
        self.last_kwargs = kwargs
        return types.SimpleNamespace(
            content=[types.SimpleNamespace(text='{"ok":true}')],
            usage=types.SimpleNamespace(input_tokens=12, output_tokens=7),
        )


class _FakeClient:
    def __init__(self, *a, **k):
        self.messages = _FakeMessages()


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.setattr(anthropic, "Anthropic", _FakeClient)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("ANTHROPIC_PROMPT_CACHE", "true")
    return AnthropicAdapter()


class TestAdapter:
    def test_generate_returns_text_and_usage(self, adapter):
        out = adapter.generate("hi", system="be brief")
        assert out == '{"ok":true}'
        assert adapter.last_usage == (12, 7)

    def test_system_is_cache_marked(self, adapter):
        adapter.generate("hi", system="be brief")
        kwargs = adapter._client.messages.last_kwargs
        assert isinstance(kwargs["system"], list)
        assert kwargs["system"][0]["cache_control"] == {"type": "ephemeral"}

    def test_no_cache_when_disabled(self, monkeypatch, adapter):
        monkeypatch.setenv("ANTHROPIC_PROMPT_CACHE", "false")
        adapter.generate("hi", system="be brief")
        assert adapter._client.messages.last_kwargs["system"] == "be brief"

    def test_multi_turn_messages(self, adapter):
        msgs = [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "hi"},
            {"role": "user", "content": "again"},
        ]
        adapter.generate_messages(msgs, system="s")
        assert adapter._client.messages.last_kwargs["messages"] == msgs

    def test_model_name(self, adapter):
        assert isinstance(adapter.model_name(), str) and adapter.model_name()
