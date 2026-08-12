"""Wake word detection via openwakeword ('Hey Jarvis')."""
import logging
from collections.abc import Callable

logger = logging.getLogger(__name__)

WAKE_MODEL_NAME = "hey_jarvis"


class WakeWordDetector:
    """Wraps openwakeword Model for streaming wake word detection.

    Feeds 16-bit 16kHz PCM frames and fires *on_wake_detected* when
    'Hey Jarvis' confidence exceeds threshold.
    """

    def __init__(
        self,
        on_wake_detected: Callable[[], None],
        threshold: float = 0.5,
    ) -> None:
        self.on_wake_detected = on_wake_detected
        self.threshold = threshold
        self._model = None
        self._active = False

    def start(self) -> bool:
        """Initialize the openwakeword model.  Returns True on success."""
        try:
            import openwakeword  # noqa: F811
            from openwakeword.model import Model

            openwakeword.utils.download_models()
            try:
                self._model = Model(
                    wakeword_models=[WAKE_MODEL_NAME],
                    enable_speex_noise_suppression=True,
                )
            except Exception:
                # Speex may not be available on macOS
                self._model = Model(wakeword_models=[WAKE_MODEL_NAME])
            self._active = True
            logger.info(
                "Wake word detector started (model=%s, threshold=%.2f)",
                WAKE_MODEL_NAME,
                self.threshold,
            )
            return True
        except Exception as e:
            logger.warning("Wake word detector unavailable: %s", e)
            self._active = False
            return False

    def process_frames(self, int16_bytes: bytes) -> None:
        """Feed raw 16-bit 16kHz PCM bytes to openwakeword.

        Call from the audio callback thread.  Uses the same int16 buffer
        already constructed in DuplexManager._process_input().
        """
        if not self._active or not self._model:
            return
        try:
            import numpy as np

            audio_array = np.frombuffer(int16_bytes, dtype=np.int16)
            predictions = self._model.predict(audio_array)
            for model_name, score in predictions.items():
                if WAKE_MODEL_NAME in model_name and score >= self.threshold:
                    logger.info("Wake word detected! (score=%.3f)", score)
                    self.on_wake_detected()
        except Exception as e:
            logger.debug("Wake word frame error: %s", e)

    def stop(self) -> None:
        """Deactivate the detector."""
        self._active = False
        self._model = None
        logger.info("Wake word detector stopped")

    @property
    def is_active(self) -> bool:
        return self._active
