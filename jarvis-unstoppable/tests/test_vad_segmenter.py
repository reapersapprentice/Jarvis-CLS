"""Tests for VADSegmenter start/end logic via an injected backend."""
from app.audio.vad import FRAME_SIZE, VADSegmenter

FRAME = b"\x00" * FRAME_SIZE


class FakeBackend:
    """Returns is_speech values from a fixed pattern (False past the end)."""

    def __init__(self, pattern):
        self.pattern = list(pattern)
        self.i = 0

    def is_speech(self, frame, rate):
        v = self.pattern[self.i] if self.i < len(self.pattern) else False
        self.i += 1
        return v


def test_start_then_end():
    events = []
    seg = VADSegmenter(
        lambda: events.append("start"),
        lambda: events.append("end"),
        backend=FakeBackend([True, True, True] + [False] * 15),
    )
    seg.process_frames([FRAME] * 18)
    assert events == ["start", "end"]


def test_requires_consecutive_speech_to_start():
    events = []
    seg = VADSegmenter(
        lambda: events.append("start"),
        lambda: events.append("end"),
        backend=FakeBackend([True, False, True, False, True, False]),
    )
    seg.process_frames([FRAME] * 6)
    assert events == []  # never 3 consecutive speech frames


def test_short_silence_does_not_end():
    events = []
    seg = VADSegmenter(
        lambda: events.append("start"),
        lambda: events.append("end"),
        backend=FakeBackend([True, True, True] + [False] * 5),  # < SILENCE_THRESHOLD
    )
    seg.process_frames([FRAME] * 8)
    assert events == ["start"]  # started, but not enough silence to end


def test_wrong_frame_length_ignored():
    events = []
    seg = VADSegmenter(
        lambda: events.append("start"),
        lambda: events.append("end"),
        backend=FakeBackend([True] * 10),
    )
    seg.process_frames([b"\x00" * 3] * 10)  # wrong length -> skipped
    assert events == []


def test_default_backend_is_constructed():
    # No backend injected -> a real backend is selected without error.
    seg = VADSegmenter(lambda: None, lambda: None)
    assert seg._backend is not None
    assert hasattr(seg._backend, "is_speech")
