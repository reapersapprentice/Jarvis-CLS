"""Start/stop: audio duplex, bridge, scheduler, world-state, resilience, health narrator, ambient agent."""
import logging
import threading
import time

from app.health import run_health_checks, set_bridge_ref, set_duplex_ref

logger = logging.getLogger(__name__)
_duplex = None
_bridge_thread = None
_bridge_server = None
_scheduler_thread = None
_health_thread = None
_world_state_thread = None
_health_narrator_thread = None
_stop_health = False


def start_duplex(on_final_transcript):
    global _duplex
    from app.audio.duplex import DuplexManager
    _duplex = DuplexManager(on_final_transcript=on_final_transcript)
    set_duplex_ref(_duplex)
    _duplex.start()
    return _duplex


def start_bridge():
    global _bridge_thread, _bridge_server
    import uvicorn

    from app.bridge.api import BridgeState, create_app
    from app.config import Config
    app = create_app()
    config = uvicorn.Config(app, host=Config.bridge_host(), port=8765, log_level="warning")
    _bridge_server = uvicorn.Server(config)
    _bridge_thread = threading.Thread(target=_bridge_server.run, daemon=True)
    _bridge_thread.start()
    set_bridge_ref(BridgeState)
    logger.info("Bridge started on 8765")
    return _bridge_server


def start_scheduler():
    global _scheduler_thread
    from app.scheduler import run_scheduler_loop
    _scheduler_thread = threading.Thread(target=run_scheduler_loop, daemon=True)
    _scheduler_thread.start()
    logger.info("Scheduler started")


def health_loop():
    global _stop_health
    while not _stop_health:
        time.sleep(10)
        checks = run_health_checks()
        # Feed results to health narrator for spoken alerts
        try:
            from app.health_narrator import process_health_results
            process_health_results(checks)
        except Exception:
            pass
        if not all(checks.values()):
            logger.warning("Health checks: %s", checks)


def start_health_monitor():
    global _health_thread, _stop_health
    _stop_health = False
    _health_thread = threading.Thread(target=health_loop, daemon=True)
    _health_thread.start()


def start_world_state():
    """Launch world-state collectors daemon thread."""
    global _world_state_thread
    from app.world_state.collectors import run_collectors_loop
    _world_state_thread = threading.Thread(target=run_collectors_loop, daemon=True,
                                           name="world-state-collectors")
    _world_state_thread.start()
    logger.info("World-state collectors started")


def start_conversation_indexer():
    """Start the conversation indexer for cross-session memory."""
    try:
        from app.memory.conversation_indexer import start
        start()
        logger.info("Conversation indexer started")
    except Exception as e:
        logger.warning("Conversation indexer setup failed: %s", e)


def start_health_narrator():
    """Wire health narrator to use duplex for spoken alerts."""
    try:
        from app.health_narrator import set_speak_fn
        if _duplex:
            set_speak_fn(_duplex.speak)
            logger.info("Health narrator wired to duplex")
        else:
            logger.debug("Health narrator: no duplex available")
    except Exception as e:
        logger.warning("Health narrator setup failed: %s", e)


def start_resilience():
    """Launch subsystem watchdogs."""
    try:
        from app.health import check_audio, check_bridge, check_stt, check_tts
        from app.resilience.manager import register_watchdog
        from app.resilience.watchdog import SubsystemWatchdog

        register_watchdog(SubsystemWatchdog("audio", check_audio))
        register_watchdog(SubsystemWatchdog("stt", check_stt))
        register_watchdog(SubsystemWatchdog("tts", check_tts))
        register_watchdog(SubsystemWatchdog("bridge", check_bridge))
        logger.info("Resilience watchdogs started")
    except Exception as e:
        logger.warning("Resilience setup failed: %s", e)


def start_ambient_agent():
    """Launch proactive ambient agent daemon (if proactive mode enabled)."""
    try:
        from app.config import Config
        if not Config.proactive_mode():
            logger.info("Proactive mode disabled — ambient agent not started")
            return
        from app.ambient.agent import start_ambient_loop
        t = threading.Thread(target=start_ambient_loop, daemon=True, name="ambient-agent")
        t.start()
        logger.info("Ambient agent started")
    except Exception as e:
        logger.warning("Ambient agent setup failed: %s", e)


def start_safety_monitor():
    """Launch safety monitor and wireless device discovery daemons."""
    try:
        from app.config import Config
        if not Config.device_bridge_enabled():
            logger.info("Device bridge disabled — safety monitor not started")
            return

        from app.devices.safety_monitor import start_safety_monitor as _start_safety
        _start_safety()
        logger.info("Safety monitor started")

        from app.devices.wireless_discovery import start_wireless_discovery
        start_wireless_discovery()
        logger.info("Wireless discovery started")
    except Exception as e:
        logger.warning("Safety monitor setup failed: %s", e)


def start_screen_watcher():
    """Launch screen watcher daemon (if vision enabled)."""
    try:
        from app.config import Config
        if not Config.vision_enabled():
            logger.debug("Vision disabled — screen watcher not started")
            return
        from app.vision.screen_watcher import start
        start()
        logger.info("Screen watcher started")
    except Exception as e:
        logger.warning("Screen watcher setup failed: %s", e)


def stop_all():
    global _duplex, _stop_health
    _stop_health = True
    if _duplex:
        _duplex.stop()
        _duplex = None
    if _bridge_server:
        try:
            _bridge_server.should_exit = True
        except Exception:
            pass
    try:
        from app.vision.screen_watcher import stop
        stop()
    except Exception:
        pass
    try:
        from app.resilience.manager import stop_all_watchdogs
        stop_all_watchdogs()
    except Exception:
        pass
