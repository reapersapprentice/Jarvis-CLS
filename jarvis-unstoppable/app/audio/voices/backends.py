"""Concrete TTS backends.

Every backend keeps heavy imports inside methods so importing this module is
cheap and side-effect free. Each returns ``None`` on failure.

Backends:
    piper      local neural (subprocess)                       -> wav
    pyttsx3    OS speech engine (offline fallback)             -> wav
    elevenlabs cloud, high quality, licensed/cloned voices     -> mp3
    openai     cloud (OpenAI TTS)                              -> mp3/wav
    http       generic self-hosted service (XTTS/F5/Piper/...) -> configurable

The ``http`` backend defines a simple contract you control on both ends, so it
is the drop-in for containerized voice services (see docker-compose.gpu.yml):
    POST <url>  {"text": str, "voice": str, "model": str, "settings": {...}}
    200 -> raw audio bytes in the container named by settings["format"].
"""
from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path

from app.audio.voices.base import TTSBackend, VoiceProfile
from app.config import Config

logger = logging.getLogger(__name__)


class PiperBackend(TTSBackend):
    name = "piper"
    ext = "wav"
    _checked: bool | None = None

    def available(self) -> bool:
        if PiperBackend._checked is None:
            try:
                subprocess.run(["piper", "--help"], capture_output=True, timeout=2)
                PiperBackend._checked = True
            except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
                PiperBackend._checked = False
        return bool(PiperBackend._checked)

    def synthesize(self, text: str, out_path: Path, profile: VoiceProfile) -> Path | None:
        voice = profile.voice or Config.tts_voice()
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
                f.write(text.encode("utf-8"))
                tmp = f.name
            subprocess.run(
                ["piper", "--model", voice, "--output_file", str(out_path), "--input_file", tmp],
                capture_output=True,
                timeout=30,
            )
            if out_path.exists() and out_path.stat().st_size > 0:
                return out_path
        except Exception as e:
            logger.warning("Piper backend failed: %s", e)
        finally:
            if tmp:
                Path(tmp).unlink(missing_ok=True)
        return None


class Pyttsx3Backend(TTSBackend):
    name = "pyttsx3"
    ext = "wav"

    def available(self) -> bool:
        try:
            import pyttsx3  # noqa: F401
            return True
        except Exception:
            return False

    def synthesize(self, text: str, out_path: Path, profile: VoiceProfile) -> Path | None:
        try:
            import pyttsx3
            engine = pyttsx3.init()
            if profile.voice:
                try:
                    engine.setProperty("voice", profile.voice)
                except Exception:
                    pass
            rate = profile.settings.get("rate")
            if rate:
                try:
                    engine.setProperty("rate", int(rate))
                except Exception:
                    pass
            engine.save_to_file(text, str(out_path))
            engine.runAndWait()
            if out_path.exists() and out_path.stat().st_size > 0:
                return out_path
        except Exception as e:
            logger.warning("pyttsx3 backend failed: %s", e)
        return None


class ElevenLabsBackend(TTSBackend):
    name = "elevenlabs"
    ext = "mp3"

    def available(self) -> bool:
        if not Config.elevenlabs_api_key():
            return False
        try:
            import elevenlabs  # noqa: F401
            return True
        except ImportError:
            return False

    def synthesize(self, text: str, out_path: Path, profile: VoiceProfile) -> Path | None:
        api_key = Config.elevenlabs_api_key()
        voice_id = profile.voice or Config.elevenlabs_voice_id()
        if not api_key or not voice_id:
            return None
        model = profile.model or Config.elevenlabs_model()
        try:
            from elevenlabs import ElevenLabs

            client = ElevenLabs(api_key=api_key)
            convert_kwargs: dict = {"voice_id": voice_id, "text": text, "model_id": model}

            # Optional voice tuning
            s = profile.settings or {}
            vs_keys = ("stability", "similarity_boost", "style", "use_speaker_boost")
            if any(k in s for k in vs_keys):
                try:
                    from elevenlabs import VoiceSettings

                    convert_kwargs["voice_settings"] = VoiceSettings(
                        stability=float(s.get("stability", 0.5)),
                        similarity_boost=float(s.get("similarity_boost", 0.75)),
                        style=float(s.get("style", 0.0)),
                        use_speaker_boost=bool(s.get("use_speaker_boost", True)),
                    )
                except Exception:
                    pass

            audio_gen = client.text_to_speech.convert(**convert_kwargs)
            with open(out_path, "wb") as f:
                for chunk in audio_gen:
                    f.write(chunk)
            if out_path.exists() and out_path.stat().st_size > 0:
                return out_path
            out_path.unlink(missing_ok=True)
        except Exception as e:
            logger.warning("ElevenLabs backend failed: %s", e)
            out_path.unlink(missing_ok=True)
        return None


class OpenAIBackend(TTSBackend):
    name = "openai"
    ext = "mp3"

    def available(self) -> bool:
        if not Config.openai_api_key():
            return False
        try:
            import openai  # noqa: F401
            return True
        except ImportError:
            return False

    def synthesize(self, text: str, out_path: Path, profile: VoiceProfile) -> Path | None:
        api_key = Config.openai_api_key()
        if not api_key:
            return None
        model = profile.model or "gpt-4o-mini-tts"
        voice = profile.voice or "alloy"
        fmt = (profile.settings or {}).get("format", "mp3")
        try:
            from openai import OpenAI

            client = OpenAI(api_key=api_key)
            with client.audio.speech.with_streaming_response.create(
                model=model, voice=voice, input=text, response_format=fmt
            ) as resp:
                resp.stream_to_file(out_path)
            if out_path.exists() and out_path.stat().st_size > 0:
                return out_path
            out_path.unlink(missing_ok=True)
        except Exception as e:
            logger.warning("OpenAI TTS backend failed: %s", e)
            out_path.unlink(missing_ok=True)
        return None


class HTTPBackend(TTSBackend):
    """Generic self-hosted synthesis service (containerized XTTS/F5/Piper/...)."""

    name = "http"
    ext = "wav"

    def available(self) -> bool:
        return True  # availability is per-profile (needs settings["url"])

    def synthesize(self, text: str, out_path: Path, profile: VoiceProfile) -> Path | None:
        s = profile.settings or {}
        url = s.get("url")
        if not url:
            logger.debug("HTTP voice backend: profile '%s' has no settings.url", profile.name)
            return None
        # Honor the container's declared audio format for the cache extension.
        fmt = s.get("format", "wav")
        if fmt and not str(out_path).endswith(f".{fmt}"):
            out_path = out_path.with_suffix(f".{fmt}")
        payload = {
            "text": text,
            "voice": profile.voice,
            "model": profile.model,
            "settings": {k: v for k, v in s.items() if k not in ("url",)},
        }
        headers = {}
        if s.get("api_key"):
            headers["Authorization"] = f"Bearer {s['api_key']}"
        try:
            import httpx

            timeout = float(s.get("timeout", 30.0))
            with httpx.Client(timeout=timeout) as client:
                r = client.post(url, json=payload, headers=headers)
                r.raise_for_status()
                out_path.write_bytes(r.content)
            if out_path.exists() and out_path.stat().st_size > 0:
                return out_path
            out_path.unlink(missing_ok=True)
        except Exception as e:
            logger.warning("HTTP voice backend failed: %s", e)
            out_path.unlink(missing_ok=True)
        return None


BACKEND_CLASSES: dict[str, type[TTSBackend]] = {
    "piper": PiperBackend,
    "pyttsx3": Pyttsx3Backend,
    "elevenlabs": ElevenLabsBackend,
    "openai": OpenAIBackend,
    "http": HTTPBackend,
}
