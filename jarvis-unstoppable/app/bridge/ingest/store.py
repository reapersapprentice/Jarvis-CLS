"""Capture store: ids, blobs, manifest rows (SQLite + JSONL mirror), dedup."""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from pathlib import Path
from typing import Any

from app.config import CAPTURES_BLOBS_DIR, CAPTURES_MANIFEST_JSONL
from app.memory.sqlite_store import _get_conn

_COLUMNS = (
    "id", "idempotency_key", "device_id", "device_type", "type", "ts", "received_ts",
    "mime", "bytes", "blob_path", "content_sha256", "geo_lat", "geo_lon",
    "geo_accuracy_m", "geo_label", "text", "transcript", "transcript_confidence",
    "tags", "note_path", "faiss_indexed", "status", "error", "meta",
)


def new_capture_id() -> str:
    return "cap_" + secrets.token_hex(12)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_blob(capture_id: str, ext: str, data: bytes) -> Path:
    day = time.strftime("%Y-%m-%d", time.gmtime())
    d = CAPTURES_BLOBS_DIR / day
    d.mkdir(parents=True, exist_ok=True)
    ext = (ext or "bin").lstrip(".") or "bin"
    p = d / f"{capture_id}.{ext}"
    p.write_bytes(data)
    return p


def _next_seq(conn: Any) -> int:
    """Allocate the next durable, never-reused cursor value from the AUTOINCREMENT
    sidecar. The table is kept empty; sqlite_sequence retains the high-water."""
    conn.execute("INSERT INTO capture_seq DEFAULT VALUES")
    s = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    conn.execute("DELETE FROM capture_seq")
    return s


def insert_capture(row: dict[str, Any]) -> None:
    r = {k: row.get(k) for k in _COLUMNS}
    conn = _get_conn()
    seq = _next_seq(conn)
    cols = ", ".join([*_COLUMNS, "seq"])
    ph = ", ".join("?" for _ in range(len(_COLUMNS) + 1))
    conn.execute(
        f"INSERT INTO captures ({cols}) VALUES ({ph})", [r[k] for k in _COLUMNS] + [seq]
    )
    conn.commit()
    _append_manifest({**r, "seq": seq})


def update_capture(capture_id: str, **fields: Any) -> None:
    # Allowlist column names against the known schema: the names are interpolated
    # into SQL, so never let an unexpected key reach the statement.
    fields = {k: v for k, v in fields.items() if k in _COLUMNS}
    if not fields:
        return
    sets = ", ".join(f"{k}=?" for k in fields)
    conn = _get_conn()
    conn.execute(f"UPDATE captures SET {sets} WHERE id=?", [*fields.values(), capture_id])
    conn.commit()


def get_capture(capture_id: str) -> dict[str, Any] | None:
    conn = _get_conn()
    r = conn.execute("SELECT * FROM captures WHERE id=?", (capture_id,)).fetchone()
    return dict(r) if r else None


def find_by_idem(device_id: str, key: str | None) -> dict[str, Any] | None:
    if not key:
        return None
    conn = _get_conn()
    r = conn.execute(
        "SELECT * FROM captures WHERE device_id=? AND idempotency_key=?", (device_id, key)
    ).fetchone()
    return dict(r) if r else None


def find_by_sha(sha: str) -> dict[str, Any] | None:
    if not sha:
        return None
    conn = _get_conn()
    r = conn.execute("SELECT * FROM captures WHERE content_sha256=? LIMIT 1", (sha,)).fetchone()
    return dict(r) if r else None


def list_captures(
    since: float | None = None, ctype: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    q = "SELECT * FROM captures"
    conds: list[str] = []
    args: list[Any] = []
    if since is not None:
        conds.append("ts > ?")
        args.append(since)
    if ctype:
        conds.append("type = ?")
        args.append(ctype)
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY ts DESC LIMIT ?"
    args.append(max(1, min(500, limit)))
    conn = _get_conn()
    return [dict(r) for r in conn.execute(q, args).fetchall()]


def sync_captures(cursor: int = 0, limit: int = 100) -> tuple[list[dict[str, Any]], int]:
    """Delta pull for offline clients. Returns (rows, next_cursor) where each row
    carries a monotonic `_cursor` (the AUTOINCREMENT `seq`) and next_cursor is the
    last one returned (or the input cursor when nothing is newer). `seq` is never
    reused (unlike rowid, which is recycled after deletes), so it is a durable
    resume token across reconnects even when prune deletes rows in between."""
    limit = max(1, min(500, limit))
    conn = _get_conn()
    rows = conn.execute(
        "SELECT seq AS _cursor, * FROM captures WHERE seq > ? ORDER BY seq ASC LIMIT ?",
        (cursor, limit),
    ).fetchall()
    out = [dict(r) for r in rows]
    next_cursor = int(out[-1]["_cursor"]) if out else cursor
    return out, next_cursor


def resolve_blob_path(capture_id: str) -> Path | None:
    """Return the on-disk blob for a capture, but only if it resolves inside the
    blob root and exists. Defense-in-depth: never serve a path that escaped the
    root (tampered DB row / symlink), regardless of how it got stored."""
    row = get_capture(capture_id)
    if not row or not row.get("blob_path"):
        return None
    try:
        root = Path(CAPTURES_BLOBS_DIR).resolve()
        p = Path(row["blob_path"]).resolve()
    except OSError:
        return None
    if not p.is_relative_to(root) or not p.is_file():
        return None
    return p


def _delete_capture_row(conn: Any, row: Any) -> int:
    """Unlink the blob (only if inside the root) and delete the row. Returns
    bytes actually freed on disk."""
    freed = 0
    bp = row["blob_path"]
    if bp:
        try:
            root = Path(CAPTURES_BLOBS_DIR).resolve()
            p = Path(bp).resolve()
            if p.is_relative_to(root) and p.is_file():
                freed = p.stat().st_size
                p.unlink()
        except OSError:
            pass
    conn.execute("DELETE FROM captures WHERE id=?", (row["id"],))
    return freed


def prune_captures(
    max_age_seconds: float | None = None, max_total_bytes: int | None = None
) -> dict[str, int]:
    """Retention. Two independent budgets, both no-ops when None:

    - max_age_seconds: drop every capture older than the cutoff (any type).
    - max_total_bytes: drop the oldest *blob-bearing* captures until stored blob
      bytes fit the budget. Notes/locations carry no blob (bytes NULL) and are
      never evicted here — deleting them frees zero bytes, so a byte budget must
      not destroy them. Only blob rows are loaded, bounding memory to the media
      set rather than the whole table.

    Blobs are unlinked. Returns {"removed": n, "freed_bytes": b}."""
    conn = _get_conn()
    removed = 0
    freed = 0
    if max_age_seconds is not None:
        cutoff = time.time() - max_age_seconds
        for r in conn.execute(
            "SELECT id, blob_path FROM captures WHERE received_ts < ?", (cutoff,)
        ).fetchall():
            freed += _delete_capture_row(conn, r)
            removed += 1
    if max_total_bytes is not None:
        total = conn.execute(
            "SELECT COALESCE(SUM(bytes), 0) FROM captures WHERE blob_path IS NOT NULL"
        ).fetchone()[0] or 0
        if total > max_total_bytes:
            for r in conn.execute(
                "SELECT id, blob_path, bytes FROM captures "
                "WHERE blob_path IS NOT NULL ORDER BY received_ts ASC"
            ).fetchall():
                if total <= max_total_bytes:
                    break
                freed += _delete_capture_row(conn, r)
                removed += 1
                total -= (r["bytes"] or 0)
    conn.commit()
    return {"removed": removed, "freed_bytes": freed}


def _append_manifest(row: dict[str, Any]) -> None:
    try:
        CAPTURES_MANIFEST_JSONL.parent.mkdir(parents=True, exist_ok=True)
        with open(CAPTURES_MANIFEST_JSONL, "a") as f:
            f.write(json.dumps(row, default=str) + "\n")
    except OSError:
        pass
