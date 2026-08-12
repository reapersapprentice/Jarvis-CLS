"""Decode capture audio to 16-bit PCM mono for transcription.

PCM WAV is decoded with the stdlib (no external tools). Compressed formats
(opus/m4a/aac/mp3/ogg/webm) require ffmpeg; when ffmpeg is unavailable the
decode returns None so the caller stores the blob untranscribed rather than
failing. ffmpeg is present in the Docker service plane; often absent on a bare
host (see WEARABLES_PLAN.md Part 1).
"""
from __future__ import annotations

import io
import logging
import shutil
import struct
import subprocess
import wave

logger = logging.getLogger(__name__)

_ffmpeg_path: str | None = None
_ffmpeg_checked = False


def ffmpeg_path() -> str | None:
    global _ffmpeg_path, _ffmpeg_checked
    if not _ffmpeg_checked:
        _ffmpeg_path = shutil.which("ffmpeg")
        _ffmpeg_checked = True
    return _ffmpeg_path


def ffmpeg_available() -> bool:
    return ffmpeg_path() is not None


def _is_wav(mime: str) -> bool:
    return "wav" in mime or "wave" in mime


def _downmix_to_mono(pcm16: bytes, channels: int) -> bytes:
    if channels <= 1:
        return pcm16
    n = len(pcm16) // 2
    samples = struct.unpack(f"<{n}h", pcm16[: n * 2])
    out = [
        sum(samples[i:i + channels]) // channels
        for i in range(0, len(samples) - channels + 1, channels)
    ]
    return struct.pack(f"<{len(out)}h", *out)


def decode_wav_pcm16(data: bytes) -> tuple[bytes, int] | None:
    """Decode an uncompressed 16-bit PCM WAV to (mono_pcm16, sample_rate)."""
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            if w.getcomptype() != "NONE" or w.getsampwidth() != 2:
                return None  # compressed or non-16-bit -> needs ffmpeg
            channels = w.getnchannels()
            rate = w.getframerate()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError, OSError):
        return None
    return _downmix_to_mono(frames, channels), rate


def decode_ffmpeg_pcm16(data: bytes, sample_rate: int = 16000) -> tuple[bytes, int] | None:
    """Decode any container ffmpeg understands to (mono_pcm16, sample_rate)."""
    exe = ffmpeg_path()
    if not exe:
        return None
    try:
        proc = subprocess.run(
            [exe, "-nostdin", "-hide_banner", "-loglevel", "error",
             "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", str(sample_rate), "pipe:1"],
            input=data, capture_output=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        logger.debug("ffmpeg error: %s", e)
        return None
    if proc.returncode != 0 or not proc.stdout:
        logger.debug("ffmpeg decode failed (rc=%s)", proc.returncode)
        return None
    return proc.stdout, sample_rate


def decode_to_pcm16(data: bytes, mime: str) -> tuple[bytes, int] | None:
    """Best-effort decode of a compressed/WAV blob to (mono_pcm16, sample_rate).

    Returns None when the format needs ffmpeg and ffmpeg is unavailable (or the
    decode fails). Raw PCM is handled by the caller, not here.
    """
    mime = (mime or "").lower()
    if _is_wav(mime):
        wav = decode_wav_pcm16(data)
        return wav if wav is not None else decode_ffmpeg_pcm16(data)
    return decode_ffmpeg_pcm16(data)
