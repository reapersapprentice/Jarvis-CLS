"""Wireless device adapter — HTTP/REST-based communication with IoT devices.

Supports any device that exposes a REST API over WiFi (ESP32, Raspberry Pi,
IP cameras, smart speakers, sensor hubs, etc.).  Uses aiohttp-style requests
but falls back to synchronous urllib for environments without async.

Device protocol:
    GET  /status         → device status JSON
    GET  /capabilities   → list of supported commands
    POST /command         → execute { "command": ..., "args": ... }
    GET  /stream/video   → MJPEG video stream (optional)
    GET  /stream/audio   → raw audio stream (optional)
"""
import json
import logging
import urllib.error
import urllib.request
from typing import Any

from app.devices.adapters.base import DeviceAdapter

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 5  # seconds


class WirelessAdapter(DeviceAdapter):
    """Adapter for WiFi/LAN REST-API devices."""

    def __init__(
        self,
        device_id: str,
        address: str,
        port: int = 80,
        device_type: str = "wireless",
        protocol: str = "http",
        auth_token: str | None = None,
    ) -> None:
        self.device_id = device_id
        self.device_type = device_type
        self.capabilities: list[str] = []
        self._address = address
        self._port = port
        self._protocol = protocol
        self._auth_token = auth_token
        self._connected = False
        self._base_url = f"{protocol}://{address}:{port}"
        self._last_status: dict[str, Any] = {}

    # ── Connection lifecycle ────────────────────────────────────

    def connect(self) -> bool:
        """Probe device with GET /status to verify reachability."""
        try:
            resp = self._get("/status")
            self._connected = True
            self._last_status = resp
            # Try to fetch capabilities
            try:
                caps = self._get("/capabilities")
                if isinstance(caps, dict) and "capabilities" in caps:
                    self.capabilities = caps["capabilities"]
                elif isinstance(caps, list):
                    self.capabilities = caps
            except Exception:
                self.capabilities = ["status", "command"]
            logger.info("Wireless device connected: %s at %s", self.device_id, self._base_url)
            return True
        except Exception as exc:
            logger.warning("Failed to connect to %s: %s", self.device_id, exc)
            self._connected = False
            return False

    def disconnect(self) -> None:
        self._connected = False
        logger.info("Wireless device disconnected: %s", self.device_id)

    # ── Command execution ───────────────────────────────────────

    def execute_command(self, command: str, args: dict[str, Any]) -> dict[str, Any]:
        if not self._connected:
            return {"error": "Not connected", "device_id": self.device_id}
        try:
            payload = {"command": command, "args": args}
            return self._post("/command", payload)
        except Exception as exc:
            return {"error": str(exc), "device_id": self.device_id}

    def get_status(self) -> dict[str, Any]:
        if not self._connected:
            return {
                "device_id": self.device_id,
                "connected": False,
                "device_type": self.device_type,
            }
        try:
            self._last_status = self._get("/status")
        except Exception as exc:
            logger.debug("Status poll failed for %s: %s", self.device_id, exc)
        return {
            "device_id": self.device_id,
            "connected": self._connected,
            "device_type": self.device_type,
            "address": self._base_url,
            "capabilities": self.capabilities,
            **self._last_status,
        }

    # ── Streaming endpoints (for vision/audio devices) ──────────

    @property
    def video_stream_url(self) -> str:
        """MJPEG video stream URL for IP cameras / ESP32-CAM."""
        return f"{self._base_url}/stream/video"

    @property
    def audio_stream_url(self) -> str:
        """Raw audio stream URL for wireless microphones."""
        return f"{self._base_url}/stream/audio"

    def has_video(self) -> bool:
        return "video" in self.capabilities or "camera" in self.capabilities

    def has_audio(self) -> bool:
        return "audio" in self.capabilities or "microphone" in self.capabilities

    def capture_snapshot(self) -> bytes | None:
        """Grab a single JPEG frame from the video stream."""
        if not self._connected:
            return None
        try:
            url = f"{self._base_url}/snapshot"
            req = self._make_request(url)
            with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT) as resp:
                return resp.read()
        except Exception as exc:
            logger.debug("Snapshot capture failed for %s: %s", self.device_id, exc)
            return None

    # ── HTTP helpers ────────────────────────────────────────────

    def _make_request(self, url: str, data: bytes | None = None, method: str = "GET") -> urllib.request.Request:
        headers = {"Content-Type": "application/json"}
        if self._auth_token:
            headers["Authorization"] = f"Bearer {self._auth_token}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        return req

    def _get(self, path: str) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        req = self._make_request(url)
        with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT) as resp:
            return json.loads(resp.read().decode())

    def _post(self, path: str, payload: dict) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        data = json.dumps(payload).encode()
        req = self._make_request(url, data=data, method="POST")
        with urllib.request.urlopen(req, timeout=DEFAULT_TIMEOUT) as resp:
            return json.loads(resp.read().decode())
