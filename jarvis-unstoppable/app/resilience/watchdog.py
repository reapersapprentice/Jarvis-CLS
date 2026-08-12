"""Per-subsystem watchdog threads with auto-restart and exponential backoff."""
import logging
import threading
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)


class SubsystemWatchdog:
    """Monitor a subsystem health check and auto-restart on failure."""

    def __init__(
        self,
        name: str,
        health_check: Callable[[], bool],
        restart_fn: Callable[[], None] | None = None,
        max_restarts: int = 5,
        check_interval: float = 15.0,
    ) -> None:
        self.name = name
        self._health_check = health_check
        self._restart_fn = restart_fn
        self._max_restarts = max_restarts
        self._check_interval = check_interval
        self._restart_count = 0
        self._backoff = 1.0
        self._failed = False
        self._running = False
        self._thread: threading.Thread | None = None

    @property
    def failed(self) -> bool:
        return self._failed

    @property
    def restart_count(self) -> int:
        return self._restart_count

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name=f"watchdog-{self.name}"
        )
        self._thread.start()

    def stop(self) -> None:
        self._running = False

    def _loop(self) -> None:
        logger.debug("Watchdog started for %s", self.name)
        while self._running:
            time.sleep(self._check_interval)
            if not self._running:
                break
            try:
                healthy = self._health_check()
            except Exception:
                healthy = False

            if healthy:
                # Reset backoff on healthy check
                if self._restart_count > 0:
                    self._backoff = 1.0
                continue

            if self._failed:
                continue  # Already gave up

            if self._restart_fn is None:
                logger.warning("Watchdog %s: unhealthy but no restart function", self.name)
                continue

            if self._restart_count >= self._max_restarts:
                self._failed = True
                logger.error(
                    "Watchdog %s: max restarts (%d) reached — marking FAILED",
                    self.name, self._max_restarts,
                )
                continue

            logger.warning(
                "Watchdog %s: unhealthy — attempting restart (attempt %d, backoff %.1fs)",
                self.name, self._restart_count + 1, self._backoff,
            )
            time.sleep(self._backoff)
            try:
                self._restart_fn()
                self._restart_count += 1
                self._backoff = min(self._backoff * 2, 60.0)
                logger.info("Watchdog %s: restart issued", self.name)
            except Exception as e:
                self._restart_count += 1
                self._backoff = min(self._backoff * 2, 60.0)
                logger.error("Watchdog %s: restart failed: %s", self.name, e)
