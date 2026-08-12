"""Tests for the capture ingest API (FastAPI TestClient, fully isolated)."""
import io
import struct
import threading
import wave

import pytest
from fastapi.testclient import TestClient

import app.bridge.ingest.media as media
import app.bridge.ingest.pipeline as pipeline
import app.bridge.ingest.store as store
import app.config as cfg
import app.memory.sqlite_store as ss
from app.bridge.api import create_app
from app.bridge.auth import get_token


def _wav_bytes(samples, rate=16000, channels=1):
    """Build an in-memory 16-bit PCM WAV from a list of int samples."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buf.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    # Isolate the SQLite DB to a temp file.
    monkeypatch.setattr(ss, "DB_PATH", tmp_path / "t.db")
    ss._local = threading.local()
    ss.ensure_schema()
    # Isolate capture blob dir + manifest.
    monkeypatch.setattr(store, "CAPTURES_BLOBS_DIR", tmp_path / "blobs")
    monkeypatch.setattr(store, "CAPTURES_MANIFEST_JSONL", tmp_path / "manifest.jsonl")
    # Notes are written under JARVIS_HOME/notes/captures.
    monkeypatch.setattr(cfg, "JARVIS_HOME", tmp_path)
    # Avoid loading sentence-transformers / FAISS.
    monkeypatch.setattr(pipeline, "_index_memory", lambda text: True)
    return TestClient(create_app())


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {get_token()}"}


def test_health_open(client):
    r = client.get("/v1/capture/health")
    assert r.status_code == 200
    assert r.json()["service"] == "capture"


def test_note_requires_auth(client):
    r = client.post("/v1/capture/note", json={"device_id": "d1", "text": "hi"})
    assert r.status_code == 401


def test_note_creates_and_documents(client, auth):
    r = client.post("/v1/capture/note",
                    json={"device_id": "d1", "device_type": "phone", "text": "buy milk"},
                    headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["type"] == "note" and body["status"] == "indexed" and body["duplicate"] is False
    got = client.get(f"/v1/capture/{body['id']}", headers=auth).json()
    assert got["documented"] is True and got["status"] == "indexed"
    assert "note_path" not in got  # absolute paths must not leak to clients


def test_note_idempotent(client, auth):
    payload = {"device_id": "d1", "text": "same", "idempotency_key": "k-123"}
    a = client.post("/v1/capture/note", json=payload, headers=auth).json()
    b = client.post("/v1/capture/note", json=payload, headers=auth).json()
    assert b["id"] == a["id"] and b["duplicate"] is True


def test_location(client, auth):
    r = client.post("/v1/capture/location",
                    json={"device_id": "d1", "lat": 40.7, "lon": -74.0, "label": "NYC"},
                    headers=auth)
    assert r.status_code == 200 and r.json()["status"] == "indexed"
    got = client.get(f"/v1/capture/{r.json()['id']}", headers=auth).json()
    assert got["geo_lat"] == 40.7 and got["geo_label"] == "NYC"


def test_audio_pcm_transcribes(client, auth, monkeypatch):
    monkeypatch.setattr(pipeline, "transcribe_pcm16", lambda data, sr: ("hello world", -0.2))
    r = client.post(
        "/v1/capture/audio",
        data={"device_id": "d1", "mime": "audio/pcm16", "sample_rate": "16000"},
        files={"file": ("a.pcm", b"\x00\x01" * 100, "application/octet-stream")},
        headers=auth,
    )
    assert r.status_code == 200
    cid = r.json()["id"]
    got = client.get(f"/v1/capture/{cid}", headers=auth).json()
    assert got["transcript"] == "hello world" and got["status"] == "indexed"


def test_audio_content_dedup(client, auth, monkeypatch):
    monkeypatch.setattr(pipeline, "transcribe_pcm16", lambda data, sr: ("x", -0.1))
    files = {"file": ("a.pcm", b"\x02\x03" * 50, "application/octet-stream")}
    data = {"device_id": "d1", "mime": "audio/pcm16", "sample_rate": "16000"}
    a = client.post("/v1/capture/audio", data=data, files=files, headers=auth).json()
    files = {"file": ("a.pcm", b"\x02\x03" * 50, "application/octet-stream")}
    b = client.post("/v1/capture/audio", data=data, files=files, headers=auth).json()
    assert b["id"] == a["id"] and b["duplicate"] is True


def test_photo_stores_blob(client, auth):
    r = client.post(
        "/v1/capture/photo",
        data={"device_id": "d1", "mime": "image/jpeg"},
        files={"file": ("p.jpg", b"\xff\xd8\xff" + b"0" * 20, "image/jpeg")},
        headers=auth,
    )
    assert r.status_code == 200 and r.json()["status"] == "received"


def test_batch_note_and_location(client, auth):
    r = client.post("/v1/capture/batch", json={
        "device_id": "d1",
        "items": [
            {"type": "note", "payload": {"text": "idea one"}},
            {"type": "location", "payload": {"lat": 1.0, "lon": 2.0}},
            {"type": "bogus", "payload": {}},
        ],
    }, headers=auth)
    assert r.status_code == 200
    out = r.json()
    assert out["count"] == 3
    kinds = {x.get("type"): x for x in out["results"]}
    assert "id" in kinds["note"] and "id" in kinds["location"]
    assert kinds["bogus"]["error"] == "unsupported_type"


def test_list_and_404(client, auth):
    client.post("/v1/capture/note", json={"device_id": "dX", "text": "z"}, headers=auth)
    lst = client.get("/v1/capture", headers=auth).json()
    assert any(c["device_id"] == "dX" for c in lst["captures"])
    assert client.get("/v1/capture/cap_nope", headers=auth).status_code == 404


def test_batch_too_large_rejected(client, auth, monkeypatch):
    monkeypatch.setattr(cfg.Config, "capture_batch_max_items", staticmethod(lambda: 2))
    r = client.post("/v1/capture/batch", json={
        "device_id": "d1",
        "items": [{"type": "note", "payload": {"text": "a"}}] * 3,
    }, headers=auth)
    assert r.status_code == 413


def test_batch_invalid_item_reported(client, auth):
    r = client.post("/v1/capture/batch", json={
        "device_id": "d1",
        "items": [{"type": "note", "payload": {}}],  # missing required 'text'
    }, headers=auth)
    assert r.status_code == 200
    assert r.json()["results"][0]["error"] == "invalid_item"


def test_audio_failure_records_error(client, auth, monkeypatch):
    def _boom(data, sr):
        raise RuntimeError("bad pcm")
    monkeypatch.setattr(pipeline, "transcribe_pcm16", _boom)
    r = client.post(
        "/v1/capture/audio",
        data={"device_id": "d1", "mime": "audio/pcm16", "sample_rate": "16000"},
        files={"file": ("a.pcm", b"\x09\x09" * 30, "application/octet-stream")},
        headers=auth,
    )
    assert r.status_code == 200 and r.json()["status"] == "failed"
    got = client.get(f"/v1/capture/{r.json()['id']}", headers=auth).json()
    assert got["error"] and "bad pcm" in got["error"]


def test_audio_wav_transcribes(client, auth, monkeypatch):
    # WAV decodes via the stdlib (no ffmpeg), then transcribes the PCM.
    seen = {}

    def _fake(pcm, sr):
        seen["sr"] = sr
        seen["len"] = len(pcm)
        return "wav text", -0.15

    monkeypatch.setattr(pipeline, "transcribe_pcm16", _fake)
    wav = _wav_bytes([1000, -1000, 500, -500], rate=16000)
    r = client.post(
        "/v1/capture/audio",
        data={"device_id": "d1", "mime": "audio/wav"},
        files={"file": ("a.wav", wav, "audio/wav")},
        headers=auth,
    )
    assert r.status_code == 200
    got = client.get(f"/v1/capture/{r.json()['id']}", headers=auth).json()
    assert got["transcript"] == "wav text" and got["status"] == "indexed"
    assert seen["sr"] == 16000 and seen["len"] == 8  # 4 samples * 2 bytes


def test_audio_wav_stereo_downmixed(client, auth, monkeypatch):
    # Stereo WAV is downmixed to mono before transcription (half the frames).
    seen = {}

    def _fake(pcm, sr):
        seen["len"] = len(pcm)
        return "s", -0.1

    monkeypatch.setattr(pipeline, "transcribe_pcm16", _fake)
    wav = _wav_bytes([100, 200, 300, 400], rate=16000, channels=2)  # 2 stereo frames
    r = client.post(
        "/v1/capture/audio",
        data={"device_id": "d1", "mime": "audio/wav"},
        files={"file": ("s.wav", wav, "audio/wav")},
        headers=auth,
    )
    assert r.status_code == 200
    assert seen["len"] == 4  # 2 mono samples * 2 bytes


def test_audio_compressed_no_ffmpeg_stored_untranscribed(client, auth, monkeypatch):
    # opus with ffmpeg unavailable: stored, not transcribed, not an error.
    monkeypatch.setattr(media, "ffmpeg_path", lambda: None)
    called = {"n": 0}

    def _tr(pcm, sr):
        called["n"] += 1
        return "should not run", -0.1

    monkeypatch.setattr(pipeline, "transcribe_pcm16", _tr)
    r = client.post(
        "/v1/capture/audio",
        data={"device_id": "d1", "mime": "audio/opus"},
        files={"file": ("a.opus", b"OggS\x00\x02opusdata", "audio/opus")},
        headers=auth,
    )
    assert r.status_code == 200 and r.json()["status"] == "received"
    got = client.get(f"/v1/capture/{r.json()['id']}", headers=auth).json()
    assert got["transcript"] is None and got["error"] is None
    assert called["n"] == 0


def test_audio_compressed_with_ffmpeg_transcribes(client, auth, monkeypatch):
    # opus with a working ffmpeg decode: transcribes the decoded PCM.
    monkeypatch.setattr(media, "decode_ffmpeg_pcm16",
                        lambda data, sample_rate=16000: (b"\x00\x00" * 8, 16000))
    monkeypatch.setattr(pipeline, "transcribe_pcm16", lambda pcm, sr: ("opus text", -0.2))
    r = client.post(
        "/v1/capture/audio",
        data={"device_id": "d1", "mime": "audio/opus"},
        files={"file": ("a.opus", b"OggS\x00\x02opusdata2", "audio/opus")},
        headers=auth,
    )
    assert r.status_code == 200
    got = client.get(f"/v1/capture/{r.json()['id']}", headers=auth).json()
    assert got["transcript"] == "opus text" and got["status"] == "indexed"


def test_too_large_rejected(client, auth, monkeypatch):
    monkeypatch.setattr(cfg.Config, "capture_max_bytes", staticmethod(lambda: 10))
    r = client.post(
        "/v1/capture/photo",
        data={"device_id": "d1", "mime": "image/jpeg"},
        files={"file": ("p.jpg", b"0" * 100, "image/jpeg")},
        headers=auth,
    )
    assert r.status_code == 413


def test_update_capture_ignores_unknown_columns(client, auth):
    # update_capture interpolates column names into SQL; unknown keys must be
    # dropped, and known columns still update.
    n = client.post("/v1/capture/note", json={"device_id": "d1", "text": "t"}, headers=auth).json()
    store.update_capture(n["id"], **{"transcript": "ok", "evil; DROP TABLE captures--": "x"})
    row = store.get_capture(n["id"])
    assert row["transcript"] == "ok"
    assert store.get_capture(n["id"]) is not None  # table intact, no injection


def test_sync_requires_auth(client):
    assert client.get("/v1/capture/sync").status_code == 401


def test_sync_cursor_delta(client, auth):
    for t in ("one", "two", "three"):
        client.post("/v1/capture/note", json={"device_id": "d1", "text": t}, headers=auth)
    first = client.get("/v1/capture/sync?cursor=0", headers=auth).json()
    assert first["count"] == 3 and first["cursor"] > 0
    cursors = [i["cursor"] for i in first["items"]]
    assert cursors == sorted(cursors)  # strictly increasing, ascending order
    # No absolute paths leak through sync.
    assert all("blob_path" not in i and "note_path" not in i for i in first["items"])
    # Polling past the last cursor yields nothing new and holds the cursor.
    tail = client.get(f"/v1/capture/sync?cursor={first['cursor']}", headers=auth).json()
    assert tail["count"] == 0 and tail["cursor"] == first["cursor"]


def test_sync_pagination(client, auth):
    for t in ("a", "b", "c"):
        client.post("/v1/capture/note", json={"device_id": "d1", "text": t}, headers=auth)
    p1 = client.get("/v1/capture/sync?cursor=0&limit=2", headers=auth).json()
    assert p1["count"] == 2
    p2 = client.get(f"/v1/capture/sync?cursor={p1['cursor']}&limit=2", headers=auth).json()
    assert p2["count"] == 1
    ids = {i["id"] for i in p1["items"]} | {i["id"] for i in p2["items"]}
    assert len(ids) == 3  # complete, no overlap


def test_blob_fetch_roundtrip(client, auth, monkeypatch):
    monkeypatch.setattr(pipeline, "transcribe_pcm16", lambda pcm, sr: ("x", -0.1))
    raw = b"\x11\x22" * 40
    r = client.post(
        "/v1/capture/audio",
        data={"device_id": "d1", "mime": "audio/pcm16", "sample_rate": "16000"},
        files={"file": ("a.pcm", raw, "application/octet-stream")},
        headers=auth,
    )
    cid = r.json()["id"]
    blob = client.get(f"/v1/capture/{cid}/blob", headers=auth)
    assert blob.status_code == 200 and blob.content == raw
    assert blob.headers["content-type"].startswith("audio/pcm16")


def test_blob_requires_auth(client):
    assert client.get("/v1/capture/cap_x/blob").status_code == 401


def test_blob_404_for_note_and_unknown(client, auth):
    n = client.post("/v1/capture/note", json={"device_id": "d1", "text": "t"}, headers=auth).json()
    r = client.get(f"/v1/capture/{n['id']}/blob", headers=auth)
    assert r.status_code == 404 and r.json()["detail"] == "no_blob"
    assert client.get("/v1/capture/cap_missing/blob", headers=auth).status_code == 404


def test_prune_by_age(client, auth, monkeypatch):
    monkeypatch.setattr(pipeline, "transcribe_pcm16", lambda pcm, sr: ("x", -0.1))
    ids = []
    for i in range(2):
        r = client.post(
            "/v1/capture/audio",
            data={"device_id": "d1", "mime": "audio/pcm16", "sample_rate": "16000"},
            files={"file": ("a.pcm", bytes([i]) + b"\x00" * 63, "application/octet-stream")},
            headers=auth,
        )
        ids.append(r.json()["id"])
    # Back-date the first far into the past, then prune anything older than 1000s.
    old_path = store.get_capture(ids[0])["blob_path"]
    store.update_capture(ids[0], received_ts=1.0)
    stats = store.prune_captures(max_age_seconds=1000)
    assert stats["removed"] == 1 and stats["freed_bytes"] == 64
    assert store.get_capture(ids[0]) is None  # row gone
    assert store.get_capture(ids[1]) is not None  # recent kept
    from pathlib import Path
    assert not Path(old_path).exists()  # blob unlinked


def test_prune_by_size_budget(client, auth, monkeypatch):
    monkeypatch.setattr(pipeline, "transcribe_pcm16", lambda pcm, sr: ("x", -0.1))
    ids = []
    for i in range(3):
        r = client.post(
            "/v1/capture/audio",
            data={"device_id": "d1", "mime": "audio/pcm16", "sample_rate": "16000"},
            files={"file": (f"a{i}.pcm", bytes([i]) + b"\x00" * 99, "application/octet-stream")},
            headers=auth,
        )
        ids.append(r.json()["id"])
        store.update_capture(r.json()["id"], received_ts=float(i))  # deterministic age order
    # Each blob is 100 bytes (300 total); keep <= 150 -> oldest two dropped.
    stats = store.prune_captures(max_total_bytes=150)
    assert stats["removed"] == 2
    assert store.get_capture(ids[0]) is None and store.get_capture(ids[1]) is None
    assert store.get_capture(ids[2]) is not None  # newest survives


def test_sync_survives_prune_of_newest(client, auth):
    # Regression: rowid was reused after deleting the newest row, silently
    # dropping post-prune captures from a client's delta feed. The durable seq
    # cursor must still deliver them.
    a = client.post("/v1/capture/note", json={"device_id": "d1", "text": "a"}, headers=auth).json()
    b = client.post("/v1/capture/note", json={"device_id": "d1", "text": "b"}, headers=auth).json()
    s1 = client.get("/v1/capture/sync?cursor=0", headers=auth).json()
    assert s1["count"] == 2
    cur = s1["cursor"]
    # Delete the NEWEST row (highest rowid) by back-dating + age-pruning it.
    store.update_capture(b["id"], received_ts=1.0)
    assert store.prune_captures(max_age_seconds=1000)["removed"] == 1
    assert store.get_capture(b["id"]) is None
    # New capture after prune. With rowid-as-cursor this reused b's freed rowid
    # (<= cur) and was lost; with seq it gets a strictly greater cursor.
    c = client.post("/v1/capture/note", json={"device_id": "d1", "text": "c"}, headers=auth).json()
    s2 = client.get(f"/v1/capture/sync?cursor={cur}", headers=auth).json()
    assert c["id"] in [i["id"] for i in s2["items"]]
    assert a["id"] not in [i["id"] for i in s2["items"]]  # already consumed, not re-sent


def test_prune_size_budget_spares_notes(client, auth, monkeypatch):
    monkeypatch.setattr(pipeline, "transcribe_pcm16", lambda pcm, sr: ("x", -0.1))
    note = client.post(
        "/v1/capture/note", json={"device_id": "d1", "text": "keep me"}, headers=auth
    ).json()
    ids = []
    for i in range(2):
        r = client.post(
            "/v1/capture/audio",
            data={"device_id": "d1", "mime": "audio/pcm16", "sample_rate": "16000"},
            files={"file": (f"a{i}.pcm", bytes([i]) + b"\x00" * 99, "application/octet-stream")},
            headers=auth,
        )
        ids.append(r.json()["id"])
        store.update_capture(r.json()["id"], received_ts=float(i))
    # Two 100-byte blobs = 200 bytes; budget 150 -> drop oldest blob only.
    stats = store.prune_captures(max_total_bytes=150)
    assert stats["removed"] == 1
    assert store.get_capture(note["id"]) is not None  # text note NOT evicted by a byte budget
    assert store.get_capture(ids[0]) is None and store.get_capture(ids[1]) is not None


def test_note_device_id_too_long_422(client, auth):
    r = client.post("/v1/capture/note", json={"device_id": "d" * 200, "text": "x"}, headers=auth)
    assert r.status_code == 422


def test_note_text_over_cap_422(client, auth):
    from app.bridge.ingest.schemas import MAX_TEXT
    r = client.post(
        "/v1/capture/note", json={"device_id": "d1", "text": "x" * (MAX_TEXT + 1)}, headers=auth
    )
    assert r.status_code == 422


def test_location_out_of_range_422(client, auth):
    r = client.post(
        "/v1/capture/location", json={"device_id": "d1", "lat": 100.0, "lon": 0.0}, headers=auth
    )
    assert r.status_code == 422


def test_json_body_size_guard_413(client, auth, monkeypatch):
    monkeypatch.setattr(cfg.Config, "capture_json_max_bytes", staticmethod(lambda: 10))
    r = client.post(
        "/v1/capture/note",
        json={"device_id": "d1", "text": "this body is well over ten bytes"},
        headers=auth,
    )
    assert r.status_code == 413


def test_photo_exif_documented(client, auth):
    from PIL import ExifTags, Image
    exif = Image.Exif()
    exif[ExifTags.IFD.Exif] = {36867: "2024:06:01 13:45:30", 36881: "+00:00"}
    exif[ExifTags.IFD.GPSInfo] = {1: "N", 2: (40.0, 42.0, 46.08), 3: "W", 4: (74.0, 0.0, 21.6)}
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), "red").save(buf, "JPEG", exif=exif)
    r = client.post(
        "/v1/capture/photo",
        data={"device_id": "d1", "mime": "image/jpeg"},
        files={"file": ("p.jpg", buf.getvalue(), "image/jpeg")},
        headers=auth,
    )
    assert r.status_code == 200
    got = client.get(f"/v1/capture/{r.json()['id']}", headers=auth).json()
    assert got["geo_lat"] == 40.7128 and got["geo_lon"] == -74.006
    assert got["status"] == "indexed" and got["documented"] is True


# --- reference push client (app/bridge/ingest/client.py) ---

class _Boom:
    """A session whose calls always fail as if the receiver is unreachable."""
    def post(self, *a, **k):
        import httpx
        raise httpx.ConnectError("receiver down")

    def get(self, *a, **k):
        import httpx
        raise httpx.ConnectError("receiver down")


def test_client_send_note_and_sync(client):
    from app.bridge.ingest.client import CaptureClient
    c = CaptureClient(base_url="", token=get_token(), device_id="phone",
                      session=client, retries=0)
    r = c.send_note("hello from client", tags=["t"])
    assert r["type"] == "note" and r["status"] == "indexed"
    s = c.sync(cursor=0)
    assert any(i["id"] == r["id"] for i in s["items"])


def test_client_send_audio_and_fetch_blob(client, monkeypatch):
    from app.bridge.ingest.client import CaptureClient
    monkeypatch.setattr(pipeline, "transcribe_pcm16", lambda pcm, sr: ("hi", -0.1))
    c = CaptureClient(base_url="", token=get_token(), device_id="watch",
                      session=client, retries=0)
    raw = b"\x01\x02" * 20
    r = c.send_audio(raw, mime="audio/pcm16", sample_rate=16000)
    assert r["type"] == "audio"
    assert c.fetch_blob(r["id"]) == raw


def test_client_idempotent_resend(client):
    from app.bridge.ingest.client import CaptureClient
    c = CaptureClient(base_url="", token=get_token(), device_id="phone",
                      session=client, retries=0)
    a = c.send_note("dedupe me", idempotency_key="k-fixed")
    b = c.send_note("dedupe me", idempotency_key="k-fixed")
    assert a["id"] == b["id"] and b["duplicate"] is True


def test_client_offline_queue_then_flush(client, tmp_path):
    from app.bridge.ingest.client import CaptureClient
    q = tmp_path / "queue"
    # Offline: send fails, capture is queued (with its idempotency key baked in).
    down = CaptureClient(base_url="", token=get_token(), device_id="d1",
                         session=_Boom(), queue_dir=q, retries=0)
    assert down.send_note("written while offline") is None
    assert down.pending() == 1
    # Reconnected: point at the in-process app and flush the queue.
    up = CaptureClient(base_url="", token=get_token(), device_id="d1",
                       session=client, queue_dir=q, retries=0)
    assert up.flush() == 1 and up.pending() == 0
    lst = client.get("/v1/capture", headers={"Authorization": f"Bearer {get_token()}"}).json()
    assert any(c["device_id"] == "d1" for c in lst["captures"])


def test_client_permanent_error_not_queued(client, tmp_path):
    import httpx

    from app.bridge.ingest.client import CaptureClient
    q = tmp_path / "queue2"
    c = CaptureClient(base_url="", token="WRONG-TOKEN", device_id="d1",
                      session=client, queue_dir=q, retries=0)
    with pytest.raises(httpx.HTTPStatusError):
        c.send_note("bad auth")  # 401 is permanent -> surfaced, never queued
    assert c.pending() == 0
