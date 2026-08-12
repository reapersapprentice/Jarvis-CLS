"""Tests for the token -> sentence streaming helper and streaming synthesis."""
from pathlib import Path
from unittest.mock import patch

from app.audio.tts import stream_sentences, synthesize_stream


def test_basic_streaming():
    tokens = ["Hello", " world.", " How", " are", " you?", " Bye."]
    assert list(stream_sentences(iter(tokens))) == ["Hello world.", "How are you?", "Bye."]


def test_single_no_boundary():
    assert list(stream_sentences(iter(["no period here"]))) == ["no period here"]


def test_empty():
    assert list(stream_sentences(iter([]))) == []


def test_ignores_empty_tokens():
    assert list(stream_sentences(iter(["A.", "", " B."]))) == ["A.", "B."]


def test_trailing_tail():
    assert list(stream_sentences(iter(["One. Two. Thr"]))) == ["One.", "Two.", "Thr"]


@patch("app.audio.tts.text_to_speech")
def test_synthesize_stream(mock_tts):
    mock_tts.side_effect = [Path("/tmp/0.wav"), Path("/tmp/1.wav")]
    chunks = []
    ok = synthesize_stream(
        iter(["First sentence.", " Second sentence."]),
        lambda p, i, t: chunks.append((p, i, t)),
    )
    assert ok is True
    assert chunks == [(Path("/tmp/0.wav"), 0, -1), (Path("/tmp/1.wav"), 1, -1)]


@patch("app.audio.tts.text_to_speech")
def test_synthesize_stream_all_fail(mock_tts):
    mock_tts.return_value = None
    assert synthesize_stream(iter(["A. B."]), lambda *a: None) is False
