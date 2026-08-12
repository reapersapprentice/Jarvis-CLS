"""Audit logging — append-only JSONL log with automatic rotation and PII redaction."""
import json
import logging
import shutil
import threading
import time
from typing import Any

from app.config import AUDIT_LOG_PATH, LOGS_DIR

logger = logging.getLogger(__name__)

_lock = threading.Lock()

# --- Log rotation settings ---
MAX_LOG_SIZE_MB = 10       # Rotate when log exceeds this size
MAX_ROTATED_LOGS = 5       # Keep this many rotated logs
MAX_LOG_AGE_DAYS = 30      # Auto-purge logs older than this


def _redact_for_audit(text: str) -> str:
    """Redact any PII that might have leaked into audit detail field."""
    try:
        from app.privacy.redaction import redact_pii
        return redact_pii(text)
    except Exception:
        return text


def _maybe_rotate() -> None:
    """Rotate log file if it exceeds MAX_LOG_SIZE_MB."""
    try:
        if not AUDIT_LOG_PATH.exists():
            return
        size_mb = AUDIT_LOG_PATH.stat().st_size / (1024 * 1024)
        if size_mb < MAX_LOG_SIZE_MB:
            return

        # Rotate: audit.jsonl → audit.1.jsonl → audit.2.jsonl → ...
        for i in range(MAX_ROTATED_LOGS - 1, 0, -1):
            src = LOGS_DIR / f"audit.{i}.jsonl"
            dst = LOGS_DIR / f"audit.{i + 1}.jsonl"
            if src.exists():
                shutil.move(str(src), str(dst))

        # Move current to .1
        shutil.move(str(AUDIT_LOG_PATH), str(LOGS_DIR / "audit.1.jsonl"))

        # Delete oldest if over MAX_ROTATED_LOGS
        oldest = LOGS_DIR / f"audit.{MAX_ROTATED_LOGS + 1}.jsonl"
        if oldest.exists():
            oldest.unlink()

        # Purge by age
        now = time.time()
        cutoff = now - (MAX_LOG_AGE_DAYS * 86400)
        for f in LOGS_DIR.glob("audit.*.jsonl"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError:
                pass

    except OSError as e:
        logger.warning("Audit log rotation failed: %s", e)


def log_audit_event(
    event_type: str,
    *,
    action: str = "",
    detail: str = "",
    risk_tier: str = "",
    user_confirmed: bool = False,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Append an audit event to the local audit log.

    Automatically redacts PII from detail field and rotates log if needed.
    """
    # Redact PII from detail before logging
    detail = _redact_for_audit(detail)

    entry = {
        "timestamp": time.time(),
        "event_type": event_type,
        "action": action,
        "detail": detail,
        "risk_tier": risk_tier,
        "user_confirmed": user_confirmed,
    }
    if metadata:
        entry["metadata"] = metadata

    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    with _lock:
        try:
            _maybe_rotate()
            with open(AUDIT_LOG_PATH, "a") as f:
                f.write(json.dumps(entry, default=str) + "\n")
        except OSError as e:
            logger.warning("Failed to write audit log: %s", e)


def get_audit_log(
    limit: int = 50,
    event_type: str | None = None,
    since: float | None = None,
) -> list[dict[str, Any]]:
    """Read recent audit log entries.

    Args:
        limit: Maximum entries to return (newest first).
        event_type: Filter to a specific event type.
        since: Unix timestamp — only entries after this time.

    Returns:
        List of audit entries, newest first.
    """
    if not AUDIT_LOG_PATH.exists():
        return []

    entries: list[dict[str, Any]] = []
    try:
        with open(AUDIT_LOG_PATH) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event_type and entry.get("event_type") != event_type:
                    continue
                if since and entry.get("timestamp", 0) < since:
                    continue
                entries.append(entry)
    except OSError as e:
        logger.warning("Failed to read audit log: %s", e)
        return []

    # Return newest first, limited
    entries.reverse()
    return entries[:limit]


def clear_audit_log() -> bool:
    """Clear the audit log file (for testing / GDPR erasure).

    Returns True if cleared, False on error.
    """
    try:
        if AUDIT_LOG_PATH.exists():
            AUDIT_LOG_PATH.unlink()
        # Also clear rotated logs
        for f in LOGS_DIR.glob("audit.*.jsonl"):
            f.unlink()
        return True
    except OSError as e:
        logger.warning("Failed to clear audit log: %s", e)
        return False


def audit_log_size() -> int:
    """Return total audit log size in bytes (current + rotated)."""
    total = 0
    if AUDIT_LOG_PATH.exists():
        total += AUDIT_LOG_PATH.stat().st_size
    for f in LOGS_DIR.glob("audit.*.jsonl"):
        total += f.stat().st_size
    return total
