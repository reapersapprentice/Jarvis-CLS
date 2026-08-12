"""Trim wake word, minimal punctuation fix, dedupe repeated tokens from streaming."""
import re
import unicodedata

DEFAULT_WAKE_WORDS = ("jarvis", "hey jarvis", "ok jarvis")


def normalize(
    text: str,
    wake_words: tuple[str, ...] = DEFAULT_WAKE_WORDS,
    dedupe: bool = True,
) -> str:
    if not text or not text.strip():
        return ""
    t = text.strip().lower()
    for ww in sorted(wake_words, key=len, reverse=True):
        if t.startswith(ww):
            t = t[len(ww) :].strip()
            break
    t = _minimal_punctuation(t)
    if dedupe:
        t = _dedupe_tokens(t)
    return t.strip()


def _minimal_punctuation(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    if text and text[-1] not in ".!?":
        text += "."
    return text


def _dedupe_tokens(text: str) -> str:
    words = text.split()
    out: list[str] = []
    prev = ""
    for w in words:
        w_norm = unicodedata.normalize("NFKC", w)
        if w_norm != prev:
            out.append(w)
        prev = w_norm
    return " ".join(out)
