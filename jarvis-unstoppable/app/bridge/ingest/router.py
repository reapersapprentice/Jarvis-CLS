"""Capture ingest endpoints: /v1/capture/{audio,photo,note,location,batch}.

Mounted on the existing bridge; every write route requires the bridge token.
Idempotency: a client-supplied idempotency_key (per device) and a content hash
both short-circuit to the existing capture instead of creating a duplicate.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse
from pydantic import ValidationError

from app.bridge.ingest import imagemeta, media, pipeline, store
from app.bridge.ingest.auth import require_token
from app.bridge.ingest.schemas import (
    BatchRequest,
    CaptureResponse,
    LocationCapture,
    NoteCapture,
)
from app.config import Config

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/capture", tags=["capture"])


# --- core handlers (also reused by /batch) ---

def _do_note(body: NoteCapture) -> CaptureResponse:
    dup = store.find_by_idem(body.device_id, body.idempotency_key)
    if dup:
        return CaptureResponse(id=dup["id"], type="note", status=dup["status"], duplicate=True)
    cid = store.new_capture_id()
    now = time.time()
    store.insert_capture({
        "id": cid, "idempotency_key": body.idempotency_key, "device_id": body.device_id,
        "device_type": body.device_type, "type": "note", "ts": body.ts or now,
        "received_ts": now, "text": body.text, "tags": json.dumps(body.tags),
        "status": "processing",
    })
    pipeline.document_text_capture(cid, "note", body.text)
    row = store.get_capture(cid)
    return CaptureResponse(id=cid, type="note", status=(row or {}).get("status", "indexed"))


def _do_location(body: LocationCapture) -> CaptureResponse:
    dup = store.find_by_idem(body.device_id, body.idempotency_key)
    if dup:
        return CaptureResponse(id=dup["id"], type="location", status=dup["status"], duplicate=True)
    cid = store.new_capture_id()
    now = time.time()
    store.insert_capture({
        "id": cid, "idempotency_key": body.idempotency_key, "device_id": body.device_id,
        "device_type": body.device_type, "type": "location", "ts": body.ts or now,
        "received_ts": now, "geo_lat": body.lat, "geo_lon": body.lon,
        "geo_accuracy_m": body.accuracy_m, "geo_label": body.label, "status": "indexed",
    })
    return CaptureResponse(id=cid, type="location", status="indexed")


def _guard_json_size(request: Request) -> None:
    """Reject an over-large JSON body by its declared Content-Length before it is
    buffered/parsed. Per-field max_length still bounds what is persisted; this
    stops honest oversized bodies early. A hard server/proxy body limit is the
    backstop for chunked requests that omit Content-Length."""
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > Config.capture_json_max_bytes():
        raise HTTPException(status_code=413, detail="body_too_large")


async def _read_capped(file: UploadFile) -> bytes:
    """Read at most max_bytes+1 so an oversized upload is rejected without
    pulling the whole body into memory. 413 when over the limit."""
    limit = Config.capture_max_bytes()
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail="capture_too_large")
    return data


# --- routes ---

@router.get("/health")
def capture_health() -> dict[str, str]:
    return {"status": "ok", "service": "capture"}


@router.post("/note", response_model=CaptureResponse)
def capture_note(
    body: NoteCapture,
    _t: str = Depends(require_token),
    _s: None = Depends(_guard_json_size),
) -> CaptureResponse:
    return _do_note(body)


@router.post("/location", response_model=CaptureResponse)
def capture_location(
    body: LocationCapture,
    _t: str = Depends(require_token),
    _s: None = Depends(_guard_json_size),
) -> CaptureResponse:
    return _do_location(body)


@router.post("/audio", response_model=CaptureResponse)
async def capture_audio(
    file: UploadFile = File(...),
    device_id: str = Form(...),
    device_type: str = Form("unknown"),
    mime: str = Form("application/octet-stream"),
    sample_rate: int = Form(16000),
    idempotency_key: str = Form(""),
    _t: str = Depends(require_token),
) -> CaptureResponse:
    dup = store.find_by_idem(device_id, idempotency_key or None)
    if dup:
        return CaptureResponse(id=dup["id"], type="audio", status=dup["status"], duplicate=True)
    data = await _read_capped(file)
    sha = store.sha256_hex(data)
    prior = store.find_by_sha(sha)
    if prior:
        return CaptureResponse(id=prior["id"], type="audio", status=prior["status"], duplicate=True)

    cid = store.new_capture_id()
    now = time.time()
    is_pcm = "pcm" in mime or "l16" in mime
    ext = "pcm16" if is_pcm else (mime.split("/")[-1] if "/" in mime else "bin")
    blob = store.write_blob(cid, ext, data)

    transcript: str | None = None
    conf: float | None = None
    status = "received"
    error_msg: str | None = None

    # Raw PCM transcribes directly; compressed/WAV is decoded first (WAV in
    # pure stdlib, others via ffmpeg when present). Undecodable formats are
    # stored untranscribed (status stays "received") rather than failing.
    pcm: bytes | None = data if is_pcm else None
    sr = sample_rate
    if not is_pcm:
        decoded = media.decode_to_pcm16(data, mime)
        if decoded is not None:
            pcm, sr = decoded
    if pcm is not None:
        try:
            transcript, conf = pipeline.transcribe_pcm16(pcm, sr)
            status = "processing"
        except Exception as e:
            status = "failed"
            error_msg = str(e)[:300]
            logger.warning("capture audio transcription failed (%s): %s", cid, e)

    store.insert_capture({
        "id": cid, "idempotency_key": idempotency_key or None, "device_id": device_id,
        "device_type": device_type, "type": "audio", "ts": now, "received_ts": now,
        "mime": mime, "bytes": len(data), "blob_path": str(blob), "content_sha256": sha,
        "transcript": transcript, "transcript_confidence": conf, "status": status,
        "error": error_msg,
    })
    if transcript:
        pipeline.document_text_capture(cid, "audio", transcript)
    final = store.get_capture(cid)
    return CaptureResponse(id=cid, type="audio", status=(final or {}).get("status", status))


@router.post("/photo", response_model=CaptureResponse)
async def capture_photo(
    file: UploadFile = File(...),
    device_id: str = Form(...),
    device_type: str = Form("unknown"),
    mime: str = Form("image/jpeg"),
    idempotency_key: str = Form(""),
    _t: str = Depends(require_token),
) -> CaptureResponse:
    dup = store.find_by_idem(device_id, idempotency_key or None)
    if dup:
        return CaptureResponse(id=dup["id"], type="photo", status=dup["status"], duplicate=True)
    data = await _read_capped(file)
    sha = store.sha256_hex(data)
    prior = store.find_by_sha(sha)
    if prior:
        return CaptureResponse(id=prior["id"], type="photo", status=prior["status"], duplicate=True)
    cid = store.new_capture_id()
    now = time.time()
    ext = mime.split("/")[-1] if "/" in mime else "jpg"
    blob = store.write_blob(cid, ext, data)
    # EXIF (Pillow): dimensions, capture time, GPS. All best-effort/None-safe.
    meta = imagemeta.extract_image_meta(data)
    desc = imagemeta.describe_image_meta(meta)
    store.insert_capture({
        "id": cid, "idempotency_key": idempotency_key or None, "device_id": device_id,
        "device_type": device_type, "type": "photo",
        "ts": meta["taken_ts"] or now, "received_ts": now,
        "mime": mime, "bytes": len(data), "blob_path": str(blob), "content_sha256": sha,
        "geo_lat": meta["lat"], "geo_lon": meta["lon"], "text": desc, "status": "received",
    })
    if desc:  # searchable note + memory for the on-the-go timeline
        pipeline.document_text_capture(cid, "photo", desc)
    final = store.get_capture(cid)
    return CaptureResponse(id=cid, type="photo", status=(final or {}).get("status", "received"))


@router.post("/batch")
def capture_batch(
    body: BatchRequest,
    _t: str = Depends(require_token),
    _s: None = Depends(_guard_json_size),
) -> dict[str, Any]:
    max_items = Config.capture_batch_max_items()
    if len(body.items) > max_items:
        raise HTTPException(status_code=413, detail=f"batch_too_large (max {max_items})")
    results: list[dict[str, Any]] = []
    for item in body.items:
        t = (item.type or "").lower()
        payload = dict(item.payload or {})
        payload.setdefault("device_id", body.device_id)
        payload.setdefault("device_type", body.device_type)
        try:
            if t == "note":
                r = _do_note(NoteCapture(**payload))
            elif t == "location":
                r = _do_location(LocationCapture(**payload))
            else:
                results.append({"type": t, "error": "unsupported_type"})
                continue
            results.append({"type": t, "id": r.id, "status": r.status, "duplicate": r.duplicate})
        except (ValidationError, ValueError, TypeError) as e:
            results.append({"type": t, "error": "invalid_item", "detail": str(e)[:200]})
        except Exception as e:  # unexpected: surface via logs, keep the batch alive
            logger.warning("batch item (%s) failed: %s", t, e)
            results.append({"type": t, "error": "processing_error"})
    return {"count": len(results), "results": results}


@router.get("")
def list_capture(
    since: float | None = Query(None),
    type: str | None = Query(None),
    limit: int = Query(50),
    _t: str = Depends(require_token),
) -> dict[str, Any]:
    rows = store.list_captures(since, type, limit)
    return {"captures": [
        {"id": r["id"], "type": r["type"], "status": r["status"], "ts": r["ts"],
         "device_id": r["device_id"]}
        for r in rows
    ]}


@router.get("/sync")
def sync_capture(
    cursor: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    _t: str = Depends(require_token),
) -> dict[str, Any]:
    """Cursor-based delta pull for offline devices. Poll with the returned
    `cursor` to fetch only captures newer than the last sync. Media is not
    inlined; `has_blob` items are fetched from /{id}/blob."""
    rows, next_cursor = store.sync_captures(cursor, limit)
    items = [
        {
            "cursor": r["_cursor"], "id": r["id"], "type": r["type"], "status": r["status"],
            "ts": r["ts"], "device_id": r["device_id"], "device_type": r["device_type"],
            "mime": r["mime"], "transcript": r["transcript"], "text": r["text"],
            "geo_lat": r["geo_lat"], "geo_lon": r["geo_lon"], "geo_label": r["geo_label"],
            "has_blob": bool(r["blob_path"]),
        }
        for r in rows
    ]
    return {"cursor": next_cursor, "count": len(items), "items": items}


@router.get("/{capture_id}/blob")
def get_capture_blob(capture_id: str, _t: str = Depends(require_token)) -> FileResponse:
    """Stream a stored capture blob (audio/photo) back to a client. 404 when the
    capture or its blob is absent; paths that escape the blob root are refused."""
    row = store.get_capture(capture_id)
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    p = store.resolve_blob_path(capture_id)
    if p is None:
        raise HTTPException(status_code=404, detail="no_blob")
    return FileResponse(str(p), media_type=row.get("mime") or "application/octet-stream")


@router.get("/{capture_id}")
def get_capture_status(capture_id: str, _t: str = Depends(require_token)) -> dict[str, Any]:
    row = store.get_capture(capture_id)
    if not row:
        raise HTTPException(status_code=404, detail="not_found")
    keys = ("id", "type", "status", "ts", "device_id", "device_type", "mime",
            "transcript", "transcript_confidence", "geo_lat", "geo_lon",
            "geo_label", "error")
    out: dict[str, Any] = {k: row.get(k) for k in keys}
    # Do not leak absolute filesystem paths (username/home) to device clients.
    out["documented"] = bool(row.get("note_path"))
    return out
