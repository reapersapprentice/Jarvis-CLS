"""Process final utterance: store, summarize, route, dispatch tools, speak.

Utterances are enqueued on a priority queue and processed by a background
worker thread so long-running skills never block the audio/VAD pipeline.
"""
import logging
import queue
import threading
from datetime import datetime
from typing import Any

from app.event_bus import emit_response
from app.llm.selector import get_llm_adapter
from app.memory.facts import apply_memory_updates
from app.memory.sqlite_store import add_utterance
from app.memory.summarizer import maybe_update_summary
from app.persona import user_address
from app.router import route
from app.skills import dispatch, get_tool_specs
from app.state_machine import on_router_end, on_router_start, on_tts_end, on_tts_start

logger = logging.getLogger(__name__)
_duplex_ref = None

# --- Utterance priority queue + worker thread ---
_utterance_queue: queue.PriorityQueue = queue.PriorityQueue(maxsize=50)
_worker_thread: threading.Thread | None = None
_worker_running = False


def set_duplex(duplex):
    global _duplex_ref
    _duplex_ref = duplex


def _start_pipeline_worker() -> None:
    """Start the background pipeline worker if not already running."""
    global _worker_thread, _worker_running
    if _worker_running:
        return
    _worker_running = True
    _worker_thread = threading.Thread(target=_pipeline_worker, daemon=True, name="pipeline-worker")
    _worker_thread.start()
    logger.info("Pipeline worker thread started")


def _pipeline_worker() -> None:
    """Dequeue utterances and process them sequentially in a background thread."""
    global _worker_running
    while _worker_running:
        try:
            priority, text, confidence, speak_callback = _utterance_queue.get(timeout=1.0)
            _process_utterance_sync(text, confidence, speak_callback)
            _utterance_queue.task_done()
        except queue.Empty:
            continue
        except Exception as e:
            logger.exception("Pipeline worker error: %s", e)


def process_utterance(text: str, confidence: float, speak_callback=None) -> None:
    """Enqueue an utterance for async processing.  Non-blocking."""
    if not text or not text.strip():
        return
    _start_pipeline_worker()
    priority = 1.0 - confidence  # higher confidence = higher priority (lower number)
    try:
        _utterance_queue.put_nowait((priority, text, confidence, speak_callback))
    except queue.Full:
        logger.warning("Pipeline queue full — dropping utterance: %s", text[:60])


def _process_utterance_sync(
    text: str, confidence: float, speak_callback=None, suppress_speech: bool = False
) -> str:
    """Internal: synchronous processing in the worker thread. Returns the reply
    text (also spoken unless suppress_speech). Callers that only care about the
    side effects may ignore the return."""
    add_utterance("user", text)
    maybe_update_summary()

    # Safety check — auto-arm devices if user expresses safety concern
    try:
        from app.devices.safety_monitor import check_utterance_for_safety, record_user_activity
        record_user_activity()
        check_utterance_for_safety(text)
    except Exception:
        pass
    context: dict[str, Any] = {
        "time": datetime.now().isoformat(),
        "network": "unknown",
        "browser": "",
    }
    try:
        from app.skills.builtin.browser_context import get_browser_context
        ctx = get_browser_context()
        context["browser"] = ctx.get("title") or ctx.get("url") or "N/A"
    except Exception:
        pass
    try:
        from app.skills.builtin.network_status import NetworkStatusSkill
        r = NetworkStatusSkill().execute({})
        context["network"] = "online" if r.get("online") else "offline"
    except Exception:
        pass

    # Inject world-state snapshot
    try:
        from app.world_state import world_state_snapshot
        context["world_state"] = world_state_snapshot()
    except Exception:
        pass

    # Inject behavioral preferences
    try:
        from app.memory.behavior_tracker import get_tracker
        tracker = get_tracker()
        context["preferences"] = tracker.get_preferences(min_confidence=0.5)
    except Exception:
        pass
    on_router_start()
    try:
        llm = get_llm_adapter()
        tool_specs = get_tool_specs()

        # --- Phase 2: Try hierarchical planner first ---
        plan = None
        try:
            from app.planner import decompose
            multi_plan = decompose(text, llm, tool_specs, context)
            if multi_plan is not None:
                logger.info("Multi-step plan detected (%d steps)", len(multi_plan.sub_plans))
                plan = multi_plan
                # Dispatch tools from each sub-plan
                dispatched_tools: list[str] = []
                for i, sub in enumerate(multi_plan.sub_plans, 1):
                    for tc in sub.tool_calls:
                        dispatch(tc.name, tc.args, approved_by_user=False)
                        dispatched_tools.append(tc.name)
                    # Optional interim narration
                    if sub.should_speak and sub.spoken_response:
                        try:
                            import os
                            if os.environ.get("JARVIS_NARRATE_STEPS", "").lower() in ("1", "true", "yes"):
                                _speak(f"Working on step {i}, {user_address()}...", speak_callback)
                        except Exception:
                            pass
        except Exception as e:
            logger.debug("Planner bypass (single-step): %s", e)

        # --- Standard single-step route if planner returned None ---
        if plan is None:
            plan = route(text, llm, tool_specs, context)
            dispatched_tools = []
            for tc in plan.tool_calls:
                dispatch(tc.name, tc.args, approved_by_user=False)
                dispatched_tools.append(tc.name)

        on_router_end()
        logger.info("Plan: tools=%s, speak=%s, response=%r",
                     [tc.name for tc in plan.tool_calls], plan.should_speak,
                     (plan.spoken_response or "")[:120])
        apply_memory_updates([{"key": m.key, "value": m.value, "kind": m.kind} for m in plan.memory_updates])
        reply = plan.spoken_response or "Done."
        add_utterance("assistant", reply)
        emit_response(reply)  # show the reply in the UI even when TTS is silent/unavailable

        # Index this exchange for cross-session recall
        try:
            from app.memory.conversation_indexer import index_exchange
            index_exchange(text, plan.spoken_response or "")
        except Exception:
            pass

        # Record tool sequences and time-of-day actions for learned anticipation
        try:
            if dispatched_tools:
                from app.memory.behavior_tracker import get_tracker
                tracker = get_tracker()
                tracker.record_tool_sequence(dispatched_tools)
                tracker.record_time_action(datetime.now().hour, dispatched_tools[0])
        except Exception:
            pass

        if plan.should_speak and plan.spoken_response and not suppress_speech:
            _speak(plan.spoken_response, speak_callback)
        return plan.spoken_response or "Done."
    except Exception as e:
        logger.exception("Pipeline error: %s", e)
        on_router_end()
        if speak_callback:
            speak_callback("Something went wrong. Please try again.")
        return "Something went wrong. Please try again."


def respond_sync(text: str, confidence: float = 1.0) -> str:
    """Run an utterance through the full brain (planner, tools, memory) and return
    the reply text, without speaking on the host. Used by the remote-control HTTP
    endpoint so a phone can drive the already-running desktop assistant and the
    computer picks up every side effect (memory, tools) exactly as if spoken
    locally. Blocking; call from a worker/threadpool, not an event loop."""
    if not text or not text.strip():
        return ""
    return _process_utterance_sync(text, confidence, speak_callback=None, suppress_speech=True)


def _speak(message: str, speak_callback=None) -> None:
    """Speak a message through duplex or callback.

    Uses streaming TTS when available and enabled (JARVIS_STREAM_TTS=true).
    Streaming splits text into sentences and begins playback while
    later sentences are still being synthesized.
    """
    if _duplex_ref:
        # Try streaming first if enabled
        try:
            from app.config import Config
            if Config.stream_tts() and hasattr(_duplex_ref, "speak_streaming"):
                if _duplex_ref.speak_streaming(message):
                    return
        except Exception:
            pass
        # Fallback to normal speak
        on_tts_start()
        try:
            _duplex_ref.speak(message)
        finally:
            on_tts_end()
    elif speak_callback:
        on_tts_start()
        try:
            speak_callback(message)
        finally:
            on_tts_end()
