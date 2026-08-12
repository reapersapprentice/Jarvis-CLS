"""faster-whisper chunk transcription; partial + final on VAD end; confidence proxy."""
import logging
import struct

from app.audio.vad import SAMPLE_RATE
from app.normalization import normalize

logger = logging.getLogger(__name__)
_model = None


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        from app.config import Config
        model_name = Config.stt_model()
        compute = Config.stt_compute_type()
        logger.info("Loading Whisper model '%s' (compute=%s)", model_name, compute)
        _model = WhisperModel(model_name, device="cpu", compute_type=compute)
    return _model


def transcribe_audio(samples: list[float], sample_rate: int = SAMPLE_RATE) -> tuple[str, float]:
    if not samples:
        return "", 0.0
    import numpy as np
    model = _get_model()
    arr = np.array(samples, dtype="float32")
    if sample_rate != 16000:
        import scipy.signal as sig
        num = int(len(arr) * 16000 / sample_rate)
        arr = sig.resample(arr, num)
    from app.config import Config
    segments, info = model.transcribe(
        arr,
        language=Config.stt_language(),
        beam_size=Config.stt_beam_size(),
        vad_filter=True,
    )
    text_parts = []
    total_logprob = 0.0
    n = 0
    for s in segments:
        text_parts.append(s.text)
        if hasattr(s, "avg_logprob") and s.avg_logprob:
            total_logprob += s.avg_logprob
            n += 1
    text = " ".join(text_parts).strip()
    text = normalize(text, dedupe=True)
    confidence = (total_logprob / n) if n else 0.0
    return text, confidence


def transcribe_bytes(pcm_bytes: bytes, sample_rate: int = SAMPLE_RATE) -> tuple[str, float]:
    count = len(pcm_bytes) // 2
    samples = list(struct.unpack(f"{count}h", pcm_bytes[: count * 2]))
    samples = [s / 32768.0 for s in samples]
    return transcribe_audio(samples, sample_rate)
