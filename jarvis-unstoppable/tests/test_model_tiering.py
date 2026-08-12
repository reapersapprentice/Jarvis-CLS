"""Tests for LLM model tiering (fast vs strong) and planner classification."""
import types

import anthropic
import pytest

from app.config import Config
from app.llm.anthropic_adapter import AnthropicAdapter


class _Msgs:
    def __init__(self):
        self.last = None

    def create(self, **kw):
        self.last = kw
        return types.SimpleNamespace(
            content=[types.SimpleNamespace(text="{}")],
            usage=types.SimpleNamespace(input_tokens=1, output_tokens=1),
        )


class _Client:
    def __init__(self, *a, **k):
        self.messages = _Msgs()


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.setattr(anthropic, "Anthropic", _Client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    for k in ("ANTHROPIC_MODEL", "ANTHROPIC_MODEL_STRONG", "ANTHROPIC_MODEL_FAST"):
        monkeypatch.delenv(k, raising=False)
    return AnthropicAdapter()


def test_generate_fast_uses_fast_model(adapter):
    adapter.generate_fast("hi", system="s")
    assert adapter._client.messages.last["model"] == Config.anthropic_model_fast()
    assert "haiku" in adapter._client.messages.last["model"]


def test_generate_uses_strong_model(adapter):
    adapter.generate("hi")
    assert adapter._client.messages.last["model"] == Config.anthropic_model_strong()


class RecordingAdapter:
    def __init__(self):
        self.calls = []

    def generate(self, prompt, json_mode=True, system=None):
        self.calls.append(("generate", prompt))
        return "S"

    def generate_fast(self, prompt, json_mode=True, system=None):
        self.calls.append(("generate_fast", prompt))
        return "F"


def test_resilient_generate_fast_delegates():
    from app.llm.selector import ResilientAdapter
    a = RecordingAdapter()
    r = ResilientAdapter([a])
    assert r.generate_fast("x") == "F"
    assert a.calls[-1] == ("generate_fast", "x")
    assert r.generate("y") == "S"


class OnlyGenerate:
    def generate(self, prompt, json_mode=True, system=None):
        return "G"


def test_generate_fast_falls_back_to_generate():
    from app.llm.selector import ResilientAdapter
    r = ResilientAdapter([OnlyGenerate()])
    assert r.generate_fast("z") == "G"


def test_planner_classification_uses_fast():
    from app import planner

    class LLM:
        def __init__(self):
            self.used = []

        def generate(self, p, json_mode=True, system=None):
            self.used.append("generate")
            return '{"plan_type":"single"}'

        def generate_fast(self, p, json_mode=True, system=None):
            self.used.append("generate_fast")
            return '{"plan_type":"single"}'

    llm = LLM()
    assert planner.decompose("hello", llm, [], {}) is None
    assert llm.used == ["generate_fast"]
