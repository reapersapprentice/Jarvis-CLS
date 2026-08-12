"""Risk tiers; check toggles; confirmation for high-risk; audit log."""
import json
import logging
import re
import threading
import time
from typing import Any

from app.config import AUDIT_LOG_PATH, get_config
from app.constants import CONFIRMATION_TIMEOUT_SEC, RiskTier

logger = logging.getLogger(__name__)

_pending_confirmation: dict[str, tuple[float, str]] = {}  # tool_call_id -> (expiry_ts, code)
_conf_lock = threading.Lock()

_AFFIRM = {"confirm", "confirmed", "yes", "yeah", "yep", "approve", "approved", "proceed"}
_NEGATE = {"no", "nope", "cancel", "stop", "abort", "don't", "dont", "disagree", "deny", "denied"}


def tier_allowed(tier: RiskTier) -> bool:
    cfg = get_config()
    if tier == RiskTier.READ_ONLY:
        return True
    if tier == RiskTier.NETWORK:
        return cfg.network_tools
    if tier == RiskTier.WRITES_FILES:
        return cfg.file_write_tools
    if tier == RiskTier.SYSTEM_CONTROL:
        return cfg.system_tools
    if tier == RiskTier.COMMUNICATIONS:
        return cfg.communications_enabled
    return False


def requires_confirmation(tier: RiskTier) -> bool:
    return tier in (RiskTier.SYSTEM_CONTROL, RiskTier.WRITES_FILES, RiskTier.COMMUNICATIONS)


def request_confirmation(tool: str, args: dict[str, Any]) -> tuple[str, str]:
    """Return (call_id, 4-char code). Caller shows code to user; check with confirm_tool_call."""
    import secrets
    import string
    code = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(4))
    call_id = secrets.token_hex(8)
    with _conf_lock:
        _pending_confirmation[call_id] = (time.time() + CONFIRMATION_TIMEOUT_SEC, code)
    return call_id, code


def confirm_tool_call(call_id: str, user_said: str, expected_code: str) -> bool:
    with _conf_lock:
        entry = _pending_confirmation.pop(call_id, None)
    if entry is None:
        return False
    expiry, code = entry
    if time.time() > expiry:
        return False
    if expected_code.upper().strip() != code.upper():
        return False
    # Word-level affirmation: reject if any negation is present (e.g.
    # "yes, I disagree" must NOT confirm).
    words = set(re.findall(r"[a-z']+", user_said.lower()))
    return bool(words & _AFFIRM) and not (words & _NEGATE)


def audit_log(tool: str, args: dict, result: Any, duration_ms: float, approved_by_user: bool) -> None:
    AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({
        "ts": time.time(),
        "tool": tool,
        "args": args,
        "result": result,
        "duration_ms": duration_ms,
        "approved_by_user": approved_by_user,
    }) + "\n"
    try:
        with open(AUDIT_LOG_PATH, "a") as f:
            f.write(line)
    except OSError as e:
        logger.warning("Audit log write failed: %s", e)
