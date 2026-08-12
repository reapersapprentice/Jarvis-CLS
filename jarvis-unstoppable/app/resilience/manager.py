"""Resilience manager: coordinates watchdogs, safe-mode, startup diagnostics, recovery log."""
import json
import logging
import time
from typing import Any

from app.config import CACHE_DIR, DB_PATH, FAISS_DIR, JARVIS_HOME, LOGS_DIR
from app.resilience.watchdog import SubsystemWatchdog

logger = logging.getLogger(__name__)

RECOVERY_LOG = LOGS_DIR / "recovery.jsonl"

_watchdogs: list[SubsystemWatchdog] = []


def _log_recovery(event: str, subsystem: str, details: str = "") -> None:
    """Append entry to recovery log."""
    RECOVERY_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = json.dumps({
        "ts": time.time(),
        "event": event,
        "subsystem": subsystem,
        "details": details,
    })
    try:
        with open(RECOVERY_LOG, "a") as f:
            f.write(entry + "\n")
    except OSError:
        pass


def run_diagnostics() -> dict[str, Any]:
    """Run startup diagnostics and return a report."""
    report: dict[str, Any] = {"timestamp": time.time(), "checks": {}}

    # Check directories
    for name, path in [
        ("jarvis_home", JARVIS_HOME),
        ("logs_dir", LOGS_DIR),
        ("faiss_dir", FAISS_DIR),
        ("cache_dir", CACHE_DIR),
    ]:
        exists = path.exists()
        report["checks"][name] = {"path": str(path), "exists": exists}
        if not exists:
            try:
                path.mkdir(parents=True, exist_ok=True)
                report["checks"][name]["created"] = True
                report["checks"][name]["exists"] = True
            except OSError as e:
                report["checks"][name]["error"] = str(e)

    # Check database
    try:
        from app.memory.sqlite_store import _get_conn
        conn = _get_conn()
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        conn.close()
        report["checks"]["database"] = {
            "path": str(DB_PATH),
            "tables": [t[0] for t in tables],
            "ok": True,
        }
    except Exception as e:
        report["checks"]["database"] = {"error": str(e), "ok": False}

    # Check LLM adapter
    try:
        from app.llm.selector import get_llm_adapter
        adapter = get_llm_adapter()
        report["checks"]["llm"] = {
            "adapter": type(adapter).__name__,
            "ok": True,
        }
    except Exception as e:
        report["checks"]["llm"] = {"error": str(e), "ok": False}

    # Check TTS / voice backends
    try:
        from app.audio.tts import _piper_available
        from app.audio.voices import registry
        from app.audio.voices.engine import get_backend
        active = registry.active_profile()
        backends = {}
        for bname in ("piper", "pyttsx3", "elevenlabs", "openai"):
            try:
                b = get_backend(bname)
                backends[bname] = bool(b and b.available())
            except Exception:
                backends[bname] = False
        report["checks"]["tts"] = {
            "piper": _piper_available(),
            "active_profile": active.name if active else None,
            "backends": backends,
            "ok": True,
        }
    except Exception as e:
        report["checks"]["tts"] = {"error": str(e), "ok": False}

    # Retrieval configuration
    try:
        from app.config import Config
        report["checks"]["retrieval"] = {
            "embeddings_model": Config.embeddings_model(),
            "hybrid": Config.hybrid_retrieval_enabled(),
            "rerank": Config.rerank_enabled(),
            "ok": True,
        }
    except Exception as e:
        report["checks"]["retrieval"] = {"error": str(e), "ok": False}

    # LLM telemetry snapshot
    try:
        from app.llm import telemetry
        s = telemetry.summary()
        report["checks"]["llm_telemetry"] = {
            "calls": s.get("calls", 0),
            "avg_ms": s.get("avg_ms", 0.0),
            "ok": True,
        }
    except Exception as e:
        report["checks"]["llm_telemetry"] = {"error": str(e), "ok": False}

    # Check psutil
    try:
        import psutil
        report["checks"]["psutil"] = {"version": psutil.__version__, "ok": True}
    except ImportError:
        report["checks"]["psutil"] = {"ok": False, "error": "not installed"}

    report["all_ok"] = all(
        c.get("ok", c.get("exists", False)) for c in report["checks"].values()
    )
    return report


def register_watchdog(watchdog: SubsystemWatchdog) -> None:
    """Register and start a watchdog."""
    _watchdogs.append(watchdog)
    watchdog.start()
    logger.debug("Registered watchdog: %s", watchdog.name)


def get_failed_subsystems() -> list[str]:
    """Return names of subsystems that have exhausted restart attempts."""
    return [w.name for w in _watchdogs if w.failed]


def is_safe_mode_needed() -> bool:
    """Return True if >=3 subsystems have failed (trigger safe mode)."""
    return len(get_failed_subsystems()) >= 3


def run_self_test() -> dict[str, Any]:
    """Run a comprehensive self-test of all subsystems and return a health report.

    Checks every registered watchdog's health, plus core subsystems.
    Returns a report with per-subsystem status and an overall health score.
    """
    report: dict[str, Any] = {
        "timestamp": time.time(),
        "subsystems": {},
        "total": 0,
        "healthy": 0,
        "degraded": 0,
        "failed": 0,
    }

    # Check all registered watchdogs
    for w in _watchdogs:
        status = "healthy"
        try:
            if w.failed:
                status = "failed"
            elif not w._health_check():
                status = "degraded"
        except Exception:
            status = "degraded"

        report["subsystems"][w.name] = {
            "status": status,
            "restart_count": w.restart_count,
            "failed": w.failed,
        }
        report["total"] += 1
        if status == "healthy":
            report["healthy"] += 1
        elif status == "degraded":
            report["degraded"] += 1
        else:
            report["failed"] += 1

    # Run core diagnostics
    diag = run_diagnostics()
    report["diagnostics"] = diag
    report["all_ok"] = diag.get("all_ok", False) and report["failed"] == 0

    return report


def attempt_recovery(subsystem: str) -> bool:
    """Attempt to recover a specific subsystem by calling its registered restart function.

    Emits ``health_alert`` events on both failure and success.
    Returns True if recovery succeeded.
    """
    for w in _watchdogs:
        if w.name == subsystem:
            if w._restart_fn is None:
                logger.warning("No restart function for subsystem: %s", subsystem)
                _log_recovery("recovery_skipped", subsystem, "no restart function registered")
                return False

            try:
                w._restart_fn()
                # Verify recovery worked
                ok = w._health_check()
                if ok:
                    w._failed = False
                    w._restart_count = 0
                    _log_recovery("recovery_success", subsystem)
                    # Emit health alert
                    try:
                        from app.event_bus import emit
                        emit("health_alert", {"subsystem": subsystem, "status": "recovered"})
                    except Exception:
                        pass
                    logger.info("Recovery succeeded for subsystem: %s", subsystem)
                    return True
                else:
                    _log_recovery("recovery_failed", subsystem, "health check still failing")
                    try:
                        from app.event_bus import emit
                        emit("health_alert", {"subsystem": subsystem, "status": "recovery_failed"})
                    except Exception:
                        pass
                    return False
            except Exception as e:
                _log_recovery("recovery_error", subsystem, str(e))
                logger.error("Recovery failed for %s: %s", subsystem, e)
                return False

    logger.warning("Subsystem not found: %s", subsystem)
    return False


def stop_all_watchdogs() -> None:
    """Stop all running watchdogs."""
    for w in _watchdogs:
        w.stop()
    _watchdogs.clear()
