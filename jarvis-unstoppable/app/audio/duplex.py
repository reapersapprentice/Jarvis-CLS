"""Single duplex manager: input -> ring buffer; VAD segments; TTS barge-in."""
import logging
import struct
import threading
from collections.abc import Callable

import sounddevice as sd

from app.audio.playback import clear_stop, play_wav, request_stop
from app.audio.ring_buffer import RingBuffer
from app.audio.stt import transcribe_audio
from app.audio.tts import text_to_speech
from app.audio.vad import FRAME_SIZE, SAMPLE_RATE, VADSegmenter
from app.config import Config, get_config
from app.event_bus import emit_barge_in, emit_transcript, emit_wake_word
from app.state_machine import (
    on_barge_in,
    on_tts_end,
    on_tts_start,
    on_vad_end,
    on_vad_start,
    on_wake_detected,
    on_wake_listen,
)

logger = logging.getLogger(__name__)
INPUT_BLOCK = 1024
RING_SIZE = SAMPLE_RATE * 30  # 30 sec


class DuplexManager:
    def __init__(
        self,
        on_final_transcript: Callable[[str, float], None],
        input_device: int | None = None,
        output_device: int | None = None,
    ) -> None:
        self.on_final_transcript = on_final_transcript
        self.input_device = input_device
        self.output_device = output_device
        self.ring = RingBuffer(RING_SIZE)
        self._vad = VADSegmenter(on_speech_start=self._speech_start, on_speech_end=self._speech_end)
        self._running = False
        self._stream: sd.InputStream | None = None
        self._speech_buffer: list[float] = []
        self._playback_lock = threading.Lock()

        # Wake word gating
        self._wake_armed = False
        self._wake_timer: threading.Timer | None = None
        self._wake_detector = None

        cfg = get_config()
        if not cfg.push_to_talk and Config.wake_word_enabled():
            from app.audio.wake_word import WakeWordDetector
            self._wake_detector = WakeWordDetector(
                on_wake_detected=self._on_wake_detected,
                threshold=Config.wake_word_threshold(),
            )

    # --- Wake word callbacks ---

    def _on_wake_detected(self) -> None:
        """Called by WakeWordDetector when 'Hey Jarvis' is heard."""
        self._wake_armed = True
        logger.info("Wake word detected -- listening for command")
        on_wake_detected()
        emit_wake_word(True)
        # Start timeout timer
        if self._wake_timer:
            self._wake_timer.cancel()
        timeout = Config.wake_word_timeout()
        self._wake_timer = threading.Timer(timeout, self._wake_timeout)
        self._wake_timer.daemon = True
        self._wake_timer.start()

    def _wake_timeout(self) -> None:
        """Reset wake state if no command heard within timeout."""
        if self._wake_armed:
            logger.info("Wake word timeout -- returning to wake listening")
            self._wake_armed = False
            on_wake_listen()

    def _reset_wake(self) -> None:
        """Reset wake word state after processing an utterance."""
        self._wake_armed = False
        if self._wake_timer:
            self._wake_timer.cancel()
            self._wake_timer = None
        if self._wake_detector and self._wake_detector.is_active:
            on_wake_listen()

    def _rearm_wake(self) -> None:
        """Re-arm wake word so user can repeat without saying wake word again."""
        if self._wake_detector and self._wake_detector.is_active:
            self._wake_armed = True
            if self._wake_timer:
                self._wake_timer.cancel()
            timeout = Config.wake_word_timeout()
            self._wake_timer = threading.Timer(timeout, self._wake_timeout)
            self._wake_timer.daemon = True
            self._wake_timer.start()

    def listen_now(self) -> None:
        """Software push-to-talk: open a listen window so the next speech is
        transcribed and processed, without needing the 'Hey Jarvis' wake word.
        Triggered by the window's Listen button (or any UI/hotkey)."""
        # Retry the mic if it isn't capturing (e.g. permission granted post-launch).
        stream = self._stream
        if stream is None or not getattr(stream, "active", False):
            threading.Thread(target=self._open_input_stream, daemon=True).start()
        self._wake_armed = True
        on_wake_detected()
        emit_wake_word(True)
        if self._wake_timer:
            self._wake_timer.cancel()
        timeout = Config.wake_word_timeout()
        self._wake_timer = threading.Timer(timeout, self._wake_timeout)
        self._wake_timer.daemon = True
        self._wake_timer.start()
        logger.info("Listen window opened (%ss) — speak your command", timeout)

    # --- VAD callbacks ---

    def _speech_start(self) -> None:
        on_vad_start()
        self._speech_buffer = []

    def _speech_end(self) -> None:
        on_vad_end()
        if not self._speech_buffer:
            return
        buf_len = len(self._speech_buffer)
        duration_s = buf_len / SAMPLE_RATE
        logger.info("Speech segment: %.1fs (%d samples)", duration_s, buf_len)
        if duration_s < 0.8:
            logger.debug("Segment too short (%.1fs), skipping", duration_s)
            self._speech_buffer = []
            return

        # Wake word gate: only process when armed (or wake word not active)
        if self._wake_detector and self._wake_detector.is_active and not self._wake_armed:
            logger.debug("Wake word not armed -- ignoring speech segment")
            self._speech_buffer = []
            return

        text, conf = transcribe_audio(self._speech_buffer, SAMPLE_RATE)
        self._speech_buffer = []
        logger.info("Transcription: %r (confidence=%.2f)", text[:100] if text else "", conf)

        if not text:
            self._reset_wake()
            return

        # --- STT confidence thresholding (tiered) ---
        high_thresh = Config.stt_confidence_high()
        borderline_thresh = Config.stt_confidence_borderline()

        if conf < borderline_thresh:
            # Very low confidence: silent drop
            logger.info("Confidence %.2f below borderline (%.2f) -- silent drop",
                        conf, borderline_thresh)
            emit_transcript(None, f"[dropped] {text}", conf)
            self._reset_wake()
            return

        if conf < high_thresh:
            # Borderline: ask to repeat, re-arm wake so user can just repeat
            logger.info("Confidence %.2f borderline (%.2f to %.2f) -- asking to repeat",
                        conf, borderline_thresh, high_thresh)
            emit_transcript(None, f"[unclear] {text}", conf)
            self.speak("I didn't quite catch that, could you repeat?")
            self._rearm_wake()
            return

        # High confidence: process normally
        emit_transcript(None, text, conf)
        self.on_final_transcript(text, conf)
        self._reset_wake()

    # --- Audio input ---

    def _process_input(self, indata, frames: int, time_info, status) -> None:
        if status:
            logger.debug("Input status: %s", status)
        # Suppress VAD during TTS playback to prevent feedback loop
        from app.constants import AppState
        from app.state_machine import get_state
        if get_state() == AppState.SPEAKING:
            return
        samples = list(indata.flatten())
        self.ring.write(samples)
        self._speech_buffer.extend(samples)
        if len(self._speech_buffer) > SAMPLE_RATE * 60:
            self._speech_buffer = self._speech_buffer[-SAMPLE_RATE * 30 :]
        int16_buf = struct.pack(f"{len(samples)}h", *[int(max(-32768, min(32767, s * 32768))) for s in samples])
        frame_list = [int16_buf[i : i + FRAME_SIZE] for i in range(0, len(int16_buf), FRAME_SIZE) if i + FRAME_SIZE <= len(int16_buf)]
        self._vad.process_frames(frame_list)
        # Feed wake word detector in parallel with VAD
        if self._wake_detector and self._wake_detector.is_active:
            self._wake_detector.process_frames(int16_buf)

    # --- Lifecycle ---

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        # Start wake word detector if configured
        if self._wake_detector:
            self._wake_detector.start()
            on_wake_listen()
        # Open the microphone in a background thread. The first CoreAudio access
        # blocks on the macOS microphone-permission prompt; doing it on the main
        # thread would stall the rest of startup (bridge, GUI window). Failure or
        # denial just disables voice input — the app still comes up.
        threading.Thread(target=self._open_input_stream, daemon=True).start()

    def _open_input_stream(self) -> None:
        try:
            self._stream = sd.InputStream(
                device=self.input_device,
                channels=1,
                samplerate=SAMPLE_RATE,
                dtype="float32",
                blocksize=INPUT_BLOCK,
                callback=self._process_input,
            )
            self._stream.start()
            logger.info("Duplex started (wake_word=%s)", bool(self._wake_detector))
        except Exception as e:
            logger.warning(
                "Microphone unavailable — voice input disabled (%s). Grant access in "
                "System Settings > Privacy & Security > Microphone; typing still works.", e
            )

    def stop(self) -> None:
        self._running = False
        if self._wake_timer:
            self._wake_timer.cancel()
        if self._wake_detector:
            self._wake_detector.stop()
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        logger.info("Duplex stopped")

    # --- TTS output ---

    def speak(self, text: str) -> bool:
        path = text_to_speech(text)
        if not path:
            return False
        clear_stop()
        on_tts_start()
        with self._playback_lock:
            play_wav(path, device=self.output_device, on_done=on_tts_end)
        return True

    def speak_streaming(self, text: str) -> bool:
        """Stream TTS at sentence level: play chunk 1 while later chunks synthesize.

        A background consumer plays chunks off a queue as they are produced; an
        explicit sentinel (``None``) marks end-of-stream, so playback never
        truncates when synthesis is slower than playback. Falls back to
        ``speak()`` when streaming TTS is unavailable or produces nothing.
        """
        try:
            from app.audio.tts import text_to_speech_streaming
        except ImportError:
            return self.speak(text)

        import queue as _queue

        chunk_q: _queue.Queue = _queue.Queue()
        state = {"started": False}

        def _on_chunk(wav_path, idx, total):
            if not state["started"]:
                state["started"] = True
                clear_stop()
                on_tts_start()
                threading.Thread(
                    target=self._play_queue, args=(chunk_q,), daemon=True
                ).start()
            chunk_q.put(wav_path)

        ok = text_to_speech_streaming(text, _on_chunk)
        if not state["started"] or not ok:
            # Nothing was produced/played; use the single-shot path instead.
            if state["started"]:
                chunk_q.put(None)  # let the consumer finish and fire on_tts_end
            return self.speak(text)

        chunk_q.put(None)  # sentinel: synthesis complete
        return True

    def _play_queue(self, chunk_q) -> None:
        """Consume WAV chunks until the end-of-stream sentinel, then end TTS."""
        while True:
            wav_path = chunk_q.get()
            if wav_path is None:  # sentinel
                break
            with self._playback_lock:
                play_wav(wav_path, device=self.output_device)
        on_tts_end()

    def barge_in(self) -> None:
        request_stop()
        on_barge_in()
        emit_barge_in()
        # If wake mode active, arm it so the barge-in utterance gets processed
        if self._wake_detector and self._wake_detector.is_active:
            self._wake_armed = True
