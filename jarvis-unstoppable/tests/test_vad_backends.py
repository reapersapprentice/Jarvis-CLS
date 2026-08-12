"""Tests for the pluggable VAD backend layer (no torch/silero model needed)."""
import os
import sys
import types

import pytest

from app.audio.vad_backends import (
    FRAME_SIZE,
    SileroVADBackend,
    VADBackend,
    WebRtcVADBackend,
    get_vad_backend,
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("JARVIS_VAD_BACKEND", raising=False)
    monkeypatch.delenv("JARVIS_VAD_AGGRESSIVENESS", raising=False)


def test_default_backend_is_webrtc():
    backend = get_vad_backend()
    assert isinstance(backend, WebRtcVADBackend)
    assert isinstance(backend, VADBackend)


def test_explicit_webrtc_env(monkeypatch):
    monkeypatch.setenv("JARVIS_VAD_BACKEND", "webrtc")
    assert isinstance(get_vad_backend(), WebRtcVADBackend)


def test_unknown_env_falls_back_to_webrtc(monkeypatch):
    monkeypatch.setenv("JARVIS_VAD_BACKEND", "definitely-not-a-backend")
    assert isinstance(get_vad_backend(), WebRtcVADBackend)


def test_silero_unavailable_falls_back_to_webrtc(monkeypatch):
    monkeypatch.setenv("JARVIS_VAD_BACKEND", "silero")
    monkeypatch.setattr(SileroVADBackend, "available", lambda self: False)
    assert isinstance(get_vad_backend(), WebRtcVADBackend)


def test_silero_available_selected(monkeypatch):
    monkeypatch.setenv("JARVIS_VAD_BACKEND", "silero")
    monkeypatch.setattr(SileroVADBackend, "available", lambda self: True)
    assert isinstance(get_vad_backend(), SileroVADBackend)


def test_aggressiveness_from_env(monkeypatch):
    monkeypatch.setenv("JARVIS_VAD_AGGRESSIVENESS", "0")
    assert WebRtcVADBackend().aggressiveness == 0


def test_aggressiveness_defaults_and_clamps(monkeypatch):
    monkeypatch.setenv("JARVIS_VAD_AGGRESSIVENESS", "not-an-int")
    assert WebRtcVADBackend().aggressiveness == 2
    monkeypatch.setenv("JARVIS_VAD_AGGRESSIVENESS", "99")
    assert WebRtcVADBackend().aggressiveness == 3


def test_webrtc_available_returns_bool():
    assert isinstance(WebRtcVADBackend().available(), bool)


def test_webrtc_is_speech_on_silence_returns_bool():
    backend = WebRtcVADBackend()
    silence = b"\x00" * FRAME_SIZE
    result = backend.is_speech(silence, 16000)
    assert isinstance(result, bool)


def test_webrtc_is_speech_bad_input_fails_closed():
    backend = WebRtcVADBackend()
    # Not bytes -> fail closed to False.
    assert backend.is_speech("not-bytes", 16000) is False  # type: ignore[arg-type]
    # Wrong frame length -> webrtcvad rejects; must not raise.
    assert isinstance(backend.is_speech(b"\x00" * 3, 16000), bool)


def test_webrtc_missing_dep_fails_closed(monkeypatch):
    monkeypatch.setitem(sys.modules, "webrtcvad", None)
    backend = WebRtcVADBackend()
    assert backend.available() is False
    assert backend.is_speech(b"\x00" * FRAME_SIZE, 16000) is False


def test_webrtc_invalid_sample_rate_fails_closed():
    backend = WebRtcVADBackend()
    if backend.available():
        # 44100 is not one of webrtcvad's accepted rates -> False, no crash.
        assert backend.is_speech(b"\x00" * 640, 44100) is False


def test_silero_available_false_after_load_failure():
    b = SileroVADBackend()
    b._load_failed = True  # simulate a prior failed model load
    assert b.available() is False


def test_silero_available_returns_bool_without_crashing():
    result = SileroVADBackend().available()
    assert isinstance(result, bool)


def test_silero_is_speech_without_model_fails_closed():
    backend = SileroVADBackend()
    silence = b"\x00" * FRAME_SIZE
    # No model loaded and no real torch model download; must be False, not raise.
    result = backend.is_speech(silence, 16000)
    assert result is False


def test_silero_available_true_when_torch_present(monkeypatch):
    fake_torch = types.ModuleType("torch")
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    assert SileroVADBackend().available() is True


def test_silero_is_speech_with_fake_model(monkeypatch):
    fake_torch = types.ModuleType("torch")
    fake_torch.float32 = "float32"

    class _Prob:
        def __init__(self, value: float) -> None:
            self._value = value

        def item(self) -> float:
            return self._value

    def _tensor(data, dtype=None):
        return data

    fake_torch.tensor = _tensor

    def _fake_model(audio, sr):
        return _Prob(0.9)

    fake_hub = types.SimpleNamespace(load=lambda **kwargs: (_fake_model, None))
    fake_torch.hub = fake_hub
    monkeypatch.setitem(sys.modules, "torch", fake_torch)

    backend = SileroVADBackend()
    assert backend.is_speech(b"\x01\x00" * (FRAME_SIZE // 2), 16000) is True

    # Below threshold -> False.
    def _fake_model_low(audio, sr):
        return _Prob(0.1)

    fake_hub.load = lambda **kwargs: (_fake_model_low, None)
    backend2 = SileroVADBackend()
    assert backend2.is_speech(b"\x01\x00" * (FRAME_SIZE // 2), 16000) is False


def test_silero_empty_frame_fails_closed():
    assert SileroVADBackend().is_speech(b"", 16000) is False


def test_frame_size_matches_expected():
    # 30ms @ 16kHz, 16-bit mono = 960 bytes; keep parity with vad.py.
    assert FRAME_SIZE == 960
    assert os.environ.get("JARVIS_VAD_BACKEND") is None
