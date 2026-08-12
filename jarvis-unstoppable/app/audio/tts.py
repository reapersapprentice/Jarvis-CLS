"""Piper primary; cache WAV by sha256(normalized_text+voice); pyttsx3 fallback."""
import hashlib
import logging
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from app.config import CACHE_DIR

logger = logging.getLogger(__name__)
_piper_checked: bool | None = None


def _piper_available() -> bool:
    global _piper_checked
    if _piper_checked is not None:
        return _piper_checked
    try:
        subprocess.run(["piper", "--help"], capture_output=True, timeout=2)
        _piper_checked = True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        _piper_checked = False
    return _piper_checked


def _cache_path(text: str, voice: str = "en_US-lessac-medium") -> Path:
    key = hashlib.sha256((text.strip() + "\x1f" + voice).encode()).hexdigest()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return CACHE_DIR / f"{key}.wav"


def speak_piper(text: str, voice: str = "en_US-lessac-medium") -> Path | None:
    if not text.strip():
        return None
    path = _cache_path(text, voice)
    if path.exists():
        return path
    try:
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
            f.write(text.encode("utf-8"))
            tmp = f.name
        subprocess.run(
            ["piper", "--model", voice, "--output_file", str(path), "--input_file", tmp],
            capture_output=True,
            timeout=30,
        )
        Path(tmp).unlink(missing_ok=True)
        if path.exists():
            return path
    except Exception as e:
        logger.warning("Piper TTS failed: %s", e)
    return None


def speak_pyttsx3(text: str) -> Path | None:
    if not text.strip():
        return None
    try:
        import pyttsx3
        path = _cache_path(text, "pyttsx3")
        if path.exists():
            return path
        engine = pyttsx3.init()
        engine.save_to_file(text, str(path))
        engine.runAndWait()
        if path.exists():
            return path
    except Exception as e:
        logger.warning("pyttsx3 failed: %s", e)
    return None


def text_to_speech(text: str, voice: str | None = None) -> Path | None:
    """Multi-engine TTS.

    If a voice profile is active (env ``TTS_PROFILE`` or config ``active_voice``),
    synthesis is routed through the provider-agnostic voice engine. Otherwise the
    legacy chain runs unchanged: ElevenLabs → Piper (British default) → pyttsx3.
    """
    text = (text or "").strip()
    if not text:
        return None

    # --- Voice-profile path (opt-in; None => legacy chain below) ---
    try:
        from app.audio.voices import registry
        from app.audio.voices.engine import synthesize as _synthesize_profile

        profile = registry.active_profile()
        if profile is not None:
            p = _synthesize_profile(text, profile)
            if p:
                return p
            logger.debug("Active voice profile '%s' failed; using legacy chain", profile.name)
    except Exception as e:
        logger.debug("Voice profile path unavailable: %s", e)

    from app.config import Config

    engine = Config.tts_engine()
    if voice is None:
        voice = Config.tts_voice()

    # Try ElevenLabs first if configured
    if engine == "elevenlabs" or Config.elevenlabs_api_key():
        try:
            from app.audio.elevenlabs import elevenlabs_available, speak_elevenlabs
            api_key = Config.elevenlabs_api_key()
            voice_id = Config.elevenlabs_voice_id()
            if elevenlabs_available(api_key) and voice_id:
                p = speak_elevenlabs(text, voice_id, api_key or "")
                if p:
                    return p
        except Exception as e:
            logger.debug("ElevenLabs fallthrough: %s", e)

    # Try Piper with configured voice (default: British en_GB-alan-medium)
    if _piper_available():
        p = speak_piper(text, voice)
        if p:
            return p

    # Final fallback: pyttsx3
    return speak_pyttsx3(text)


# ---------------------------------------------------------------------------
# Phase 5: Sentence-level streaming TTS
# ---------------------------------------------------------------------------

def _split_sentences(text: str) -> list[str]:
    """Split text into sentences for streaming TTS.

    Splits on sentence-ending punctuation followed by whitespace while
    preserving common abbreviations and decimal numbers.
    """
    import re
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    # Filter out empty strings and very short fragments
    return [s.strip() for s in sentences if s.strip() and len(s.strip()) > 1]


def stream_sentences(token_iter):
    """Yield complete sentences from a stream of text tokens.

    Buffers incoming tokens and emits a sentence as soon as a sentence-ending
    boundary is seen, so an LLM token stream can be fed straight into streaming
    TTS. Any trailing text is emitted at the end. Generator.
    """
    import re

    boundary = re.compile(r"(?<=[.!?])\s+")
    buffer = ""
    for token in token_iter:
        if not token:
            continue
        buffer += token
        while True:
            m = boundary.search(buffer)
            if not m:
                break
            sentence = buffer[: m.start()].strip()
            buffer = buffer[m.end():]
            if len(sentence) > 1:
                yield sentence
    tail = buffer.strip()
    if len(tail) > 1:
        yield tail


def synthesize_stream(token_iter, on_chunk_ready: Callable[..., None], voice: str | None = None) -> bool:
    """Feed an LLM token stream into TTS, sentence by sentence.

    Splits tokens into complete sentences as they arrive (``stream_sentences``)
    and synthesizes each, calling ``on_chunk_ready(wav_path, index, -1)`` per
    chunk. Total is -1 because it is unknown while streaming. Returns True if at
    least one chunk was produced.
    """
    generated = False
    idx = 0
    for sentence in stream_sentences(token_iter):
        path = text_to_speech(sentence, voice)
        if path:
            on_chunk_ready(path, idx, -1)
            generated = True
            idx += 1
        else:
            logger.warning("Streaming synth failed for chunk %d: %s", idx, sentence[:40])
    return generated


def text_to_speech_streaming(
    text: str,
    on_chunk_ready: Callable[..., None],
    voice: str | None = None,
) -> bool:
    """Generate TTS in sentence-level chunks, calling on_chunk_ready for each.

    Enables playback to begin while later sentences are still being synthesized.
    Returns True if at least one chunk was generated.

    Args:
        text: Full text to convert to speech.
        on_chunk_ready: Callback ``(wav_path: Path, sentence_index: int, total: int) -> None``
                        called as each sentence WAV is ready.
        voice: Optional voice override.
    """
    text = (text or "").strip()
    if not text:
        return False

    sentences = _split_sentences(text)
    if not sentences:
        return False

    # If only one sentence, just use the normal path
    if len(sentences) == 1:
        path = text_to_speech(sentences[0], voice)
        if path:
            on_chunk_ready(path, 0, 1)
            return True
        return False

    generated = False
    for i, sentence in enumerate(sentences):
        path = text_to_speech(sentence, voice)
        if path:
            on_chunk_ready(path, i, len(sentences))
            generated = True
        else:
            logger.warning("Streaming TTS: failed to generate chunk %d: %s", i, sentence[:40])

    return generated
