"""Tests for the optional cross-encoder reranker hook.

These tests never download a model: the lazy ``CrossEncoder`` import inside
``app.memory.cross_encoder`` is monkeypatched with a fake whose ``predict``
returns fixed scores.
"""
import sys
import types

import pytest

from app.memory import cross_encoder, reranker


@pytest.fixture(autouse=True)
def _restore_reranker():
    yield
    reranker.set_reranker(None)


def _install_fake_st(monkeypatch, cross_encoder_cls):
    """Install a fake ``sentence_transformers`` module exposing CrossEncoder."""
    fake = types.ModuleType("sentence_transformers")
    fake.CrossEncoder = cross_encoder_cls  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake)
    return fake


def test_available_true_with_module(monkeypatch):
    _install_fake_st(monkeypatch, object)
    assert cross_encoder.available() is True


def test_available_false_without_module(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "sentence_transformers":
            raise ImportError("no sentence_transformers")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "sentence_transformers", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert cross_encoder.available() is False


def test_install_registers_scorer_and_reorders(monkeypatch):
    captured: dict[str, object] = {}

    class FakeCrossEncoder:
        def __init__(self, name):
            captured["name"] = name

        def predict(self, pairs):
            # Score = position, so the last doc scores highest.
            return [float(i) for i in range(len(pairs))]

    _install_fake_st(monkeypatch, FakeCrossEncoder)

    assert cross_encoder.install_cross_encoder() is True
    assert captured["name"] == cross_encoder.DEFAULT_MODEL

    # rerank now uses the fake ordering (last doc wins).
    assert reranker.rerank("q", ["a", "b", "c"]) == ["c", "b", "a"]


def test_install_uses_explicit_model_name(monkeypatch):
    captured: dict[str, object] = {}

    class FakeCrossEncoder:
        def __init__(self, name):
            captured["name"] = name

        def predict(self, pairs):
            return [0.0 for _ in pairs]

    _install_fake_st(monkeypatch, FakeCrossEncoder)
    assert cross_encoder.install_cross_encoder("custom/model") is True
    assert captured["name"] == "custom/model"


def test_install_uses_env_model_name(monkeypatch):
    captured: dict[str, object] = {}

    class FakeCrossEncoder:
        def __init__(self, name):
            captured["name"] = name

        def predict(self, pairs):
            return [0.0 for _ in pairs]

    _install_fake_st(monkeypatch, FakeCrossEncoder)
    monkeypatch.setenv("JARVIS_RERANK_MODEL", "env/model")
    assert cross_encoder.install_cross_encoder() is True
    assert captured["name"] == "env/model"


def test_install_failure_returns_false_and_leaves_default(monkeypatch):
    class ExplodingCrossEncoder:
        def __init__(self, name):
            raise RuntimeError("cannot load")

    _install_fake_st(monkeypatch, ExplodingCrossEncoder)

    assert cross_encoder.install_cross_encoder() is False

    # Default lexical reranker still active: coverage wins.
    docs = ["the mat is blue", "the cat sat on the mat", "weather report"]
    assert reranker.rerank("cat mat", docs)[0] == "the cat sat on the mat"


def test_install_missing_dependency_returns_false(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "sentence_transformers":
            raise ImportError("no sentence_transformers")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "sentence_transformers", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert cross_encoder.install_cross_encoder() is False
    # Default reranker untouched.
    assert reranker.rerank("cat", ["cat", "dog"])[0] == "cat"


def test_uninstall_restores_default(monkeypatch):
    class FakeCrossEncoder:
        def __init__(self, name):
            pass

        def predict(self, pairs):
            return [float(i) for i in range(len(pairs))]

    _install_fake_st(monkeypatch, FakeCrossEncoder)
    assert cross_encoder.install_cross_encoder() is True
    assert reranker.rerank("q", ["a", "b", "c"]) == ["c", "b", "a"]

    cross_encoder.uninstall()
    # Back to stable lexical ordering (no query terms -> preserves order).
    assert reranker.rerank("!!!", ["a", "b", "c"]) == ["a", "b", "c"]
