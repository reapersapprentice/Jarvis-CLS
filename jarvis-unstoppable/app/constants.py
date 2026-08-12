"""Constants: app state, risk tiers, schema keys."""
from enum import Enum


class AppState(str, Enum):
    IDLE = "idle"
    WAKE_LISTENING = "wake_listening"
    LISTENING = "listening"
    THINKING = "thinking"
    ACTING = "acting"
    SPEAKING = "speaking"
    PROACTIVE = "proactive"
    ERROR = "error"


class RiskTier(str, Enum):
    READ_ONLY = "read_only"
    WRITES_FILES = "writes_files"
    SYSTEM_CONTROL = "system_control"
    NETWORK = "network"
    COMMUNICATIONS = "communications"


SCHEMA_KEYS = frozenset({
    "intent",
    "should_speak",
    "spoken_response",
    "tool_calls",
    "memory_updates",
})

CONFIRMATION_TIMEOUT_SEC = 15
CONFIRMATION_CODE_LEN = 4
SUMMARY_UPDATE_EVERY_N = 5
MEMORY_TOP_K = 5
ROUTER_LAST_N_TURNS = 5
