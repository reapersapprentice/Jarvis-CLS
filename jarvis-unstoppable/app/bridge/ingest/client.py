"""Reference push client for the capture ingest API.

The canonical sender a device-side relay imports: idempotent note/location/
audio/photo sends, bounded retry on transient failures, and an on-disk offline
queue that flushes when the receiver is reachable again. Transport is httpx; a
compatible session (e.g. FastAPI's TestClient) can be injected for testing or to
reuse an authenticated connection.

Native glasses/watch apps are separate toolchains; this is the Python client any
phone/laptop/Pi relay can run directly. See WEARABLES_PLAN.md Part 1.
"""
from __future__ import annotations

import base64
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _status_of(exc: Exception) -> int | None:
    resp = getattr(exc, "response", None)
    return getattr(resp, "status_code", None) if resp is not None else None


class CaptureClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8765",
        token: str = "",
        *,
        device_id: str = "device",
        device_type: str = "unknown",
        session: Any = None,
        queue_dir: str | Path | None = None,
        timeout: float = 10.0,
        retries: int = 2,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.device_id = device_id
        self.device_type = device_type
        self.timeout = timeout
        self.retries = retries
        self.queue_dir = Path(queue_dir) if queue_dir else None
        if self.queue_dir is not None:
            self.queue_dir.mkdir(parents=True, exist_ok=True)
        if session is not None:
            self._session = session
            self._owns = False
        else:
            import httpx
            self._session = httpx.Client(timeout=timeout)
            self._owns = True

    # --- lifecycle ---
    def close(self) -> None:
        if self._owns:
            self._session.close()

    def __enter__(self) -> CaptureClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # --- internals ---
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def _dispatch(self, desc: dict[str, Any]) -> dict[str, Any]:
        """Perform the HTTP call described by `desc` (used live and on flush)."""
        path = desc["path"]
        if desc["kind"] in ("note", "location"):
            r = self._session.post(self._url(path), json=desc["json"], headers=self._headers())
        else:  # audio | photo (multipart)
            blob = base64.b64decode(desc["file_b64"])
            files = {"file": (desc["filename"], blob, desc["content_type"])}
            r = self._session.post(
                self._url(path), data=desc["data"], files=files, headers=self._headers()
            )
        r.raise_for_status()
        return dict(r.json())

    def _send(self, desc: dict[str, Any]) -> dict[str, Any] | None:
        """Send with bounded retry. Permanent (4xx) errors are raised; transient
        failures are retried, then queued (if a queue is configured) and None is
        returned so the caller can continue offline."""
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                return self._dispatch(desc)
            except Exception as e:
                status = _status_of(e)
                if status is not None and 400 <= status < 500:
                    raise  # permanent: bad token, too large, invalid — do not queue
                last = e
                if attempt < self.retries:
                    time.sleep(min(0.1 * (2 ** attempt), 2.0))
        if self.queue_dir is not None:
            self._enqueue(desc)
            logger.info("capture queued offline (%s)", desc["kind"])
            return None
        raise last if last else RuntimeError("send failed")

    def _enqueue(self, desc: dict[str, Any]) -> None:
        assert self.queue_dir is not None
        name = f"{time.time():.6f}-{uuid.uuid4().hex}.json"
        (self.queue_dir / name).write_text(json.dumps(desc))

    # --- sends ---
    def send_note(
        self, text: str, *, tags: list[str] | None = None, idempotency_key: str | None = None
    ) -> dict[str, Any] | None:
        return self._send({
            "kind": "note", "path": "/v1/capture/note",
            "json": {
                "device_id": self.device_id, "device_type": self.device_type,
                "text": text, "tags": tags or [],
                "idempotency_key": idempotency_key or uuid.uuid4().hex,
            },
        })

    def send_location(
        self, lat: float, lon: float, *, label: str | None = None,
        accuracy_m: float | None = None, idempotency_key: str | None = None,
    ) -> dict[str, Any] | None:
        return self._send({
            "kind": "location", "path": "/v1/capture/location",
            "json": {
                "device_id": self.device_id, "device_type": self.device_type,
                "lat": lat, "lon": lon, "label": label, "accuracy_m": accuracy_m,
                "idempotency_key": idempotency_key or uuid.uuid4().hex,
            },
        })

    def send_audio(
        self, data: bytes, *, mime: str = "audio/pcm16", sample_rate: int = 16000,
        idempotency_key: str | None = None,
    ) -> dict[str, Any] | None:
        return self._send({
            "kind": "audio", "path": "/v1/capture/audio",
            "data": {
                "device_id": self.device_id, "device_type": self.device_type,
                "mime": mime, "sample_rate": str(sample_rate),
                "idempotency_key": idempotency_key or uuid.uuid4().hex,
            },
            "filename": "audio.bin", "content_type": mime,
            "file_b64": base64.b64encode(data).decode(),
        })

    def send_photo(
        self, data: bytes, *, mime: str = "image/jpeg", idempotency_key: str | None = None
    ) -> dict[str, Any] | None:
        return self._send({
            "kind": "photo", "path": "/v1/capture/photo",
            "data": {
                "device_id": self.device_id, "device_type": self.device_type, "mime": mime,
                "idempotency_key": idempotency_key or uuid.uuid4().hex,
            },
            "filename": "photo.bin", "content_type": mime,
            "file_b64": base64.b64encode(data).decode(),
        })

    # --- remote control ---
    def ask(self, text: str, *, confidence: float = 1.0) -> dict[str, Any]:
        """Drive the running desktop assistant: send a command/question, get the
        reply. Side effects (memory, tools) land on the computer."""
        r = self._session.post(
            self._url("/v1/remote/ask"),
            json={"text": text, "confidence": confidence}, headers=self._headers(),
        )
        r.raise_for_status()
        return dict(r.json())

    # --- pull / retrieve ---
    def sync(self, cursor: int = 0, limit: int = 100) -> dict[str, Any]:
        r = self._session.get(
            self._url("/v1/capture/sync"),
            params={"cursor": cursor, "limit": limit}, headers=self._headers(),
        )
        r.raise_for_status()
        return dict(r.json())

    def fetch_blob(self, capture_id: str) -> bytes:
        r = self._session.get(
            self._url(f"/v1/capture/{capture_id}/blob"), headers=self._headers()
        )
        r.raise_for_status()
        return bytes(r.content)

    # --- offline queue ---
    def flush(self) -> int:
        """Replay queued captures oldest-first. Stops at the first transient
        failure (retried next flush); drops items that fail permanently (4xx),
        e.g. an oversized or malformed capture, to avoid an infinite loop.
        Idempotency keys make re-sends safe after a partial success."""
        if self.queue_dir is None:
            return 0
        sent = 0
        for f in sorted(self.queue_dir.glob("*.json")):
            try:
                self._dispatch(json.loads(f.read_text()))
                f.unlink()
                sent += 1
            except Exception as e:
                status = _status_of(e)
                if status is not None and 400 <= status < 500:
                    logger.warning("dropping un-sendable queued capture %s: %s", f.name, e)
                    f.unlink()
                    continue
                logger.info("flush paused at %s: %s", f.name, e)
                break  # transient: keep the rest for the next flush
        return sent

    def pending(self) -> int:
        return len(list(self.queue_dir.glob("*.json"))) if self.queue_dir else 0
