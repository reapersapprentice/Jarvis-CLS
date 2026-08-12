"""Load config from env and ~/.jarvis/config.json."""
import json
import os
import secrets
from pathlib import Path
from typing import Any

JARVIS_HOME = Path(os.environ.get("JARVIS_HOME", Path.home() / ".jarvis"))
CONFIG_PATH = JARVIS_HOME / "config.json"
LOGS_DIR = JARVIS_HOME / "logs"
DB_PATH = JARVIS_HOME / "jarvis.db"
FAISS_DIR = JARVIS_HOME / "faiss"
CACHE_DIR = JARVIS_HOME / "cache" / "tts"
VISION_CACHE_DIR = JARVIS_HOME / "cache" / "vision"
WORKSPACES_DIR = JARVIS_HOME / "workspaces"
DRAFTS_DIR = JARVIS_HOME / "drafts"
PROTOCOLS_DIR = JARVIS_HOME / "protocols"
AUDIT_LOG_PATH = LOGS_DIR / "audit.jsonl"
CAPTURES_DIR = JARVIS_HOME / "captures"
CAPTURES_BLOBS_DIR = CAPTURES_DIR / "blobs"
CAPTURES_MANIFEST_JSONL = CAPTURES_DIR / "manifest.jsonl"


def _ensure_dirs() -> None:
    for d in (JARVIS_HOME, LOGS_DIR, FAISS_DIR, CACHE_DIR, VISION_CACHE_DIR,
              WORKSPACES_DIR, DRAFTS_DIR, PROTOCOLS_DIR, CAPTURES_DIR, CAPTURES_BLOBS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with open(path) as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)


class Config:
    """Runtime config: paths, toggles, bridge token, LLM env."""

    def __init__(self) -> None:
        _ensure_dirs()
        self._data: dict[str, Any] = _load_json(CONFIG_PATH)
        self.network_tools: bool = self._data.get("network_tools", False)
        self.system_tools: bool = self._data.get("system_tools", False)
        self.file_write_tools: bool = self._data.get("file_write_tools", False)
        self.push_to_talk: bool = self._data.get("push_to_talk", False)
        self.communications_enabled: bool = self._data.get("communications_enabled", False)
        self._bridge_token: str | None = self._data.get("bridge_token")

    @property
    def bridge_token(self) -> str:
        if self._bridge_token is None:
            self._bridge_token = secrets.token_urlsafe(32)
            self._data["bridge_token"] = self._bridge_token
            _save_json(CONFIG_PATH, self._data)
        return self._bridge_token

    def set_toggle(self, key: str, value: bool) -> None:
        valid = ("network_tools", "system_tools", "file_write_tools",
                 "push_to_talk", "communications_enabled")
        if key in valid:
            setattr(self, key, value)
            self._data[key] = value
            _save_json(CONFIG_PATH, self._data)

    @staticmethod
    def _flag(env_key: str, cfg_key: str, default: bool) -> bool:
        """Effective boolean flag: an explicit environment variable wins; else the
        value persisted in config.json (set from the Settings panel, applied at next
        launch); else the default."""
        env = os.environ.get(env_key)
        if env is not None:
            return env.strip().lower() in ("1", "true", "yes")
        val = _load_json(CONFIG_PATH).get(cfg_key)
        return bool(val) if isinstance(val, bool) else default

    @staticmethod
    def owner_phone() -> str:
        """Owner's phone number (digits), from JARVIS_OWNER_PHONE or config.json.
        Identity/contact field only — the app has no telephony."""
        env = os.environ.get("JARVIS_OWNER_PHONE")
        if env:
            return env
        return str(_load_json(CONFIG_PATH).get("owner_phone", "") or "")

    @staticmethod
    def ollama_base_url() -> str:
        return os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")

    @staticmethod
    def ollama_model() -> str:
        return os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")

    @staticmethod
    def llama_cpp_model_path() -> str | None:
        return os.environ.get("LLAMA_CPP_MODEL_PATH")

    @staticmethod
    def openai_compat_base_url() -> str | None:
        return os.environ.get("OPENAI_COMPAT_BASE_URL")

    @staticmethod
    def openai_compat_api_key() -> str | None:
        return os.environ.get("OPENAI_COMPAT_API_KEY")

    @staticmethod
    def anthropic_api_key() -> str | None:
        return os.environ.get("ANTHROPIC_API_KEY")

    @staticmethod
    def anthropic_model() -> str:
        # Strong model (multi-step planning). Verify the id against your API
        # account access before relying on it.
        return os.environ.get("ANTHROPIC_MODEL", Config.anthropic_model_strong())

    @staticmethod
    def anthropic_model_strong() -> str:
        return os.environ.get("ANTHROPIC_MODEL_STRONG", "claude-sonnet-5")

    @staticmethod
    def anthropic_model_fast() -> str:
        # Cheap/fast model for routing and classification.
        return os.environ.get("ANTHROPIC_MODEL_FAST", "claude-haiku-4-5")

    @staticmethod
    def prompt_cache_enabled() -> bool:
        return os.environ.get("ANTHROPIC_PROMPT_CACHE", "true").lower() in ("1", "true", "yes")

    @staticmethod
    def llm_telemetry_enabled() -> bool:
        return os.environ.get("JARVIS_LLM_TELEMETRY", "true").lower() in ("1", "true", "yes")

    @staticmethod
    def openai_api_key() -> str | None:
        return os.environ.get("OPENAI_API_KEY")

    @staticmethod
    def openai_compat_model() -> str:
        return os.environ.get("OPENAI_COMPAT_MODEL", "gpt-3.5-turbo")

    @staticmethod
    def native_tool_use_enabled() -> bool:
        """Use the Anthropic native tool-use path instead of JSON planning."""
        return Config._flag("JARVIS_NATIVE_TOOLS", "native_tools", False)

    @staticmethod
    def mcp_servers() -> list[dict[str, Any]]:
        """MCP servers to expose as tools, from config.json ``mcp_servers``."""
        servers = _load_json(CONFIG_PATH).get("mcp_servers", [])
        return servers if isinstance(servers, list) else []

    # --- Memory / retrieval ---
    @staticmethod
    def embeddings_model() -> str:
        return os.environ.get("JARVIS_EMBEDDINGS_MODEL", "all-MiniLM-L6-v2")

    @staticmethod
    def embeddings_dim() -> int:
        """Vector dimension for a freshly created FAISS index. Must match the
        embeddings model (all-MiniLM-L6-v2 = 384). Changing the model requires
        rebuilding the index."""
        try:
            return int(os.environ.get("JARVIS_EMBEDDINGS_DIM", "384"))
        except ValueError:
            return 384

    @staticmethod
    def hybrid_retrieval_enabled() -> bool:
        """Fuse BM25 keyword search with vector search (reciprocal rank fusion)."""
        return Config._flag("JARVIS_HYBRID_RETRIEVAL", "hybrid_retrieval", False)

    @staticmethod
    def rerank_enabled() -> bool:
        """Apply a final reranking pass to hybrid results (default: false)."""
        return Config._flag("JARVIS_RERANK", "rerank", False)

    # --- Wearables / capture ingest ---
    @staticmethod
    def capture_max_bytes() -> int:
        """Max accepted blob size for a single capture upload (default 25 MiB)."""
        try:
            return int(os.environ.get("JARVIS_CAPTURE_MAX_BYTES", str(25 * 1024 * 1024)))
        except ValueError:
            return 25 * 1024 * 1024

    @staticmethod
    def capture_batch_max_items() -> int:
        """Max items accepted in one /v1/capture/batch request (default 100)."""
        try:
            return int(os.environ.get("JARVIS_CAPTURE_BATCH_MAX", "100"))
        except ValueError:
            return 100

    @staticmethod
    def capture_json_max_bytes() -> int:
        """Max declared body size for the JSON capture routes note/location/batch
        (default 2 MiB). Blobs go through the separate streaming cap."""
        try:
            return int(os.environ.get("JARVIS_CAPTURE_JSON_MAX_BYTES", str(2 * 1024 * 1024)))
        except ValueError:
            return 2 * 1024 * 1024

    @staticmethod
    def capture_retention_days() -> int:
        """Retention: delete captures older than this many days. 0 = disabled."""
        try:
            return int(os.environ.get("JARVIS_CAPTURE_RETENTION_DAYS", "0"))
        except ValueError:
            return 0

    @staticmethod
    def capture_max_total_bytes() -> int:
        """Retention: cap total stored capture-blob bytes; oldest blobs evicted
        first. 0 = disabled."""
        try:
            return int(os.environ.get("JARVIS_CAPTURE_MAX_TOTAL_BYTES", "0"))
        except ValueError:
            return 0

    @staticmethod
    def bridge_host() -> str:
        """Bind address for the bridge (HTTP + WS). Default 127.0.0.1 (localhost
        only). Set JARVIS_BRIDGE_HOST=0.0.0.0 to reach it from a phone on the LAN
        or through a tunnel — the token is still required, so only expose it on a
        network you trust."""
        return os.environ.get("JARVIS_BRIDGE_HOST", "127.0.0.1")

    # --- TTS engine ---
    @staticmethod
    def tts_engine() -> str:
        return os.environ.get("TTS_ENGINE", "piper")

    @staticmethod
    def tts_voice() -> str:
        return os.environ.get("TTS_VOICE", "en_GB-alan-medium")

    @staticmethod
    def elevenlabs_api_key() -> str | None:
        return os.environ.get("ELEVENLABS_API_KEY")

    @staticmethod
    def elevenlabs_voice_id() -> str | None:
        return os.environ.get("ELEVENLABS_VOICE_ID")

    @staticmethod
    def elevenlabs_model() -> str:
        return os.environ.get("ELEVENLABS_MODEL", "eleven_turbo_v2_5")

    @staticmethod
    def tts_profile() -> str | None:
        """Active voice-profile name override (see app.audio.voices.registry)."""
        return os.environ.get("TTS_PROFILE")

    # --- STT model config ---
    @staticmethod
    def stt_model() -> str:
        """faster-whisper model size. 'base' default; 'distil-large-v3'
        recommended for accuracy (larger first-run download)."""
        return os.environ.get("JARVIS_STT_MODEL", "base")

    @staticmethod
    def stt_compute_type() -> str:
        return os.environ.get("JARVIS_STT_COMPUTE", "int8")

    @staticmethod
    def stt_beam_size() -> int:
        try:
            return int(os.environ.get("JARVIS_STT_BEAM", "1"))
        except ValueError:
            return 1

    @staticmethod
    def stt_language() -> str | None:
        """Language code, or None when set to 'auto' for auto-detection."""
        lang = os.environ.get("JARVIS_STT_LANGUAGE", "en")
        return None if lang.lower() == "auto" else lang

    # --- Proactive / ambient ---
    @staticmethod
    def proactive_mode() -> bool:
        return Config._flag("JARVIS_PROACTIVE", "proactive_mode", True)

    @staticmethod
    def vision_enabled() -> bool:
        return Config._flag("JARVIS_VISION_ENABLED", "vision_enabled", False)

    @staticmethod
    def vision_provider() -> str:
        return os.environ.get("JARVIS_VISION_PROVIDER", "anthropic")

    @staticmethod
    def quiet_hours_start() -> int:
        try:
            return int(os.environ.get("JARVIS_QUIET_HOURS_START", "22"))
        except ValueError:
            return 22

    @staticmethod
    def quiet_hours_end() -> int:
        try:
            return int(os.environ.get("JARVIS_QUIET_HOURS_END", "7"))
        except ValueError:
            return 7

    # --- Communications ---
    @staticmethod
    def smtp_host() -> str | None:
        return os.environ.get("SMTP_HOST")

    @staticmethod
    def smtp_port() -> int:
        try:
            return int(os.environ.get("SMTP_PORT", "587"))
        except ValueError:
            return 587

    @staticmethod
    def smtp_user() -> str | None:
        return os.environ.get("SMTP_USER")

    @staticmethod
    def smtp_pass() -> str | None:
        return os.environ.get("SMTP_PASS")

    @staticmethod
    def imap_host() -> str | None:
        return os.environ.get("IMAP_HOST")

    @staticmethod
    def imap_user() -> str | None:
        return os.environ.get("IMAP_USER")

    @staticmethod
    def imap_pass() -> str | None:
        return os.environ.get("IMAP_PASS")

    @staticmethod
    def device_bridge_enabled() -> bool:
        return os.environ.get("JARVIS_DEVICE_BRIDGE", "false").lower() in ("1", "true", "yes")

    @staticmethod
    def stream_tts() -> bool:
        """Enable sentence-level streaming TTS (default: true)."""
        return Config._flag("JARVIS_STREAM_TTS", "stream_tts", True)

    @staticmethod
    def narrate_steps() -> bool:
        """Enable interim narration during multi-step plans (default: false)."""
        return os.environ.get("JARVIS_NARRATE_STEPS", "false").lower() in ("1", "true", "yes")

    @staticmethod
    def calendar_dir() -> str:
        """Directory containing .ics calendar files."""
        return os.environ.get("JARVIS_CALENDAR_DIR", str(Path.home() / ".jarvis" / "calendars"))

    @staticmethod
    def calendar_url() -> str | None:
        """Optional webcal/https URL for cloud calendar sync."""
        return os.environ.get("JARVIS_CALENDAR_URL")

    @staticmethod
    def imap_port() -> int:
        """IMAP port (default 993 for SSL)."""
        try:
            return int(os.environ.get("IMAP_PORT", "993"))
        except ValueError:
            return 993

    @staticmethod
    def vision_interval() -> int:
        """Screen capture interval in seconds (default 60)."""
        try:
            return int(os.environ.get("JARVIS_VISION_INTERVAL", "60"))
        except ValueError:
            return 60

    # --- Wake word ---
    @staticmethod
    def wake_word_enabled() -> bool:
        """Enable wake word detection (default: true when not push-to-talk)."""
        return Config._flag("JARVIS_WAKE_WORD", "wake_word", True)

    @staticmethod
    def wake_word_threshold() -> float:
        """Wake word detection confidence threshold (0-1, default: 0.5)."""
        try:
            return float(os.environ.get("JARVIS_WAKE_WORD_THRESHOLD", "0.5"))
        except ValueError:
            return 0.5

    @staticmethod
    def wake_word_timeout() -> int:
        """Seconds to wait for command after wake word (default: 10)."""
        try:
            return int(os.environ.get("JARVIS_WAKE_WORD_TIMEOUT", "10"))
        except ValueError:
            return 10

    # --- STT confidence thresholds ---
    @staticmethod
    def stt_confidence_high() -> float:
        """STT confidence threshold for normal processing (default: -0.3)."""
        try:
            return float(os.environ.get("JARVIS_STT_CONF_HIGH", "-0.3"))
        except ValueError:
            return -0.3

    @staticmethod
    def stt_confidence_borderline() -> float:
        """STT confidence threshold for 'repeat please' (default: -0.7)."""
        try:
            return float(os.environ.get("JARVIS_STT_CONF_BORDERLINE", "-0.7"))
        except ValueError:
            return -0.7


_config: Config | None = None


def get_config() -> Config:
    global _config
    if _config is None:
        _config = Config()
    return _config
