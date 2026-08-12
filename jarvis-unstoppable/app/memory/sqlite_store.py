"""SQLite store: utterances, tool_calls, preferences, summaries, scheduler_jobs.

Thread safety: Each thread gets its own connection via thread-local storage.
WAL mode enables concurrent reads while a write is in progress.
"""
import json
import sqlite3
import threading
import time
from typing import Any

from app.config import DB_PATH

_local = threading.local()


def _get_conn() -> sqlite3.Connection:
    """Return a thread-local SQLite connection with WAL mode and row factory."""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.execute("SELECT 1")
            return conn
        except (sqlite3.ProgrammingError, sqlite3.OperationalError):
            # Connection was closed or broken — recreate
            _local.conn = None
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    _local.conn = conn
    return conn


def ensure_schema() -> None:
    conn = _get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS utterances (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            role TEXT NOT NULL,
            text TEXT NOT NULL,
            meta TEXT
        );
        CREATE TABLE IF NOT EXISTS tool_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            tool TEXT NOT NULL,
            args TEXT NOT NULL,
            result TEXT,
            duration_ms REAL,
            approved INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS preferences (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS summaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            summary TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS scheduler_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_type TEXT NOT NULL,
            payload TEXT NOT NULL,
            run_at REAL,
            cron_expr TEXT,
            created REAL NOT NULL,
            done INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT NOT NULL,
            value TEXT NOT NULL,
            ts REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS captures (
            id TEXT PRIMARY KEY,
            idempotency_key TEXT,
            device_id TEXT NOT NULL,
            device_type TEXT NOT NULL,
            type TEXT NOT NULL,
            ts REAL NOT NULL,
            received_ts REAL NOT NULL,
            mime TEXT,
            bytes INTEGER,
            blob_path TEXT,
            content_sha256 TEXT,
            geo_lat REAL,
            geo_lon REAL,
            geo_accuracy_m REAL,
            geo_label TEXT,
            text TEXT,
            transcript TEXT,
            transcript_confidence REAL,
            tags TEXT,
            note_path TEXT,
            faiss_indexed INTEGER DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'received',
            error TEXT,
            meta TEXT,
            seq INTEGER
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_captures_idem
            ON captures(device_id, idempotency_key) WHERE idempotency_key IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_captures_sha ON captures(content_sha256);
        CREATE INDEX IF NOT EXISTS idx_captures_ts ON captures(ts);
        -- Durable, strictly-increasing sync cursor. The captures rowid is NOT
        -- safe as a cursor: it is reused after the max row is deleted and resets
        -- when the table empties. AUTOINCREMENT never reuses a value; we allocate
        -- from here and keep the table empty (sqlite_sequence retains high-water).
        CREATE TABLE IF NOT EXISTS capture_seq (seq INTEGER PRIMARY KEY AUTOINCREMENT);
        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            remind_at REAL NOT NULL,
            created REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS behavior_patterns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            pattern_key TEXT NOT NULL,
            pattern_value TEXT NOT NULL,
            confidence REAL DEFAULT 0.5,
            sample_count INTEGER DEFAULT 1,
            updated REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS background_tasks (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT,
            status TEXT NOT NULL DEFAULT 'queued',
            priority INTEGER DEFAULT 5,
            progress REAL DEFAULT 0.0,
            result TEXT,
            error TEXT,
            created_at REAL NOT NULL,
            started_at REAL,
            completed_at REAL
        );
        CREATE TABLE IF NOT EXISTS protocol_runs (
            id TEXT PRIMARY KEY,
            protocol_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'running',
            steps_completed INTEGER DEFAULT 0,
            steps_total INTEGER NOT NULL,
            started_at REAL NOT NULL,
            completed_at REAL,
            audit_log TEXT
        );
        CREATE TABLE IF NOT EXISTS devices (
            id TEXT PRIMARY KEY,
            device_type TEXT NOT NULL,
            name TEXT,
            address TEXT,
            capabilities TEXT,
            last_seen REAL,
            status TEXT DEFAULT 'discovered'
        );
    """)
    conn.commit()

    # Migration: ensure captures.seq exists on databases created before the
    # durable-cursor change, and backfill any rows lacking it (allocating through
    # capture_seq so its high-water sits above every backfilled value).
    have = {r[1] for r in conn.execute("PRAGMA table_info(captures)").fetchall()}
    if "seq" not in have:
        conn.execute("ALTER TABLE captures ADD COLUMN seq INTEGER")
    missing = conn.execute(
        "SELECT id FROM captures WHERE seq IS NULL ORDER BY rowid ASC"
    ).fetchall()
    for (cid,) in missing:
        conn.execute("INSERT INTO capture_seq DEFAULT VALUES")
        s = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute("UPDATE captures SET seq=? WHERE id=?", (s, cid))
    if missing:
        conn.execute("DELETE FROM capture_seq")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_captures_seq ON captures(seq)")
    conn.commit()


def close_thread_connection() -> None:
    """Close the thread-local connection (call at thread shutdown)."""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
        _local.conn = None


def add_utterance(role: str, text: str, meta: dict[str, Any] | None = None) -> None:
    conn = _get_conn()
    conn.execute(
        "INSERT INTO utterances (ts, role, text, meta) VALUES (?, ?, ?, ?)",
        (time.time(), role, text, json.dumps(meta or {}))
    )
    conn.commit()


def add_tool_call(tool: str, args: dict, result: Any, duration_ms: float, approved: bool = False) -> None:
    conn = _get_conn()
    conn.execute(
        "INSERT INTO tool_calls (ts, tool, args, result, duration_ms, approved) VALUES (?, ?, ?, ?, ?, ?)",
        (time.time(), tool, json.dumps(args), json.dumps(result) if result is not None else "null", duration_ms, 1 if approved else 0)
    )
    conn.commit()


def get_recent_utterances(limit: int = 10) -> list[dict[str, Any]]:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT ts, role, text, meta FROM utterances ORDER BY id DESC LIMIT ?",
        (limit,)
    ).fetchall()
    return [
        {"ts": r["ts"], "role": r["role"], "text": r["text"], "meta": json.loads(r["meta"] or "{}")}
        for r in reversed(rows)
    ]


def get_recent_tool_results(limit: int = 5) -> list[dict[str, Any]]:
    conn = _get_conn()
    rows = conn.execute(
        "SELECT ts, tool, args, result, duration_ms FROM tool_calls ORDER BY id DESC LIMIT ?",
        (limit,)
    ).fetchall()
    return [
        {"ts": r["ts"], "tool": r["tool"], "args": json.loads(r["args"]), "result": json.loads(r["result"] or "null"), "duration_ms": r["duration_ms"]}
        for r in reversed(rows)
    ]


def set_preference(key: str, value: str) -> None:
    conn = _get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO preferences (key, value, updated) VALUES (?, ?, ?)",
        (key, value, time.time())
    )
    conn.commit()


def get_preference(key: str, default: str | None = None) -> str | None:
    conn = _get_conn()
    row = conn.execute("SELECT value FROM preferences WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def save_summary(summary: str) -> None:
    conn = _get_conn()
    conn.execute("INSERT INTO summaries (ts, summary) VALUES (?, ?)", (time.time(), summary))
    conn.commit()


def add_fact(key: str, value: str) -> None:
    conn = _get_conn()
    # Deduplicate: update existing fact with same key instead of inserting duplicate
    existing = conn.execute("SELECT id FROM facts WHERE key = ? ORDER BY ts DESC LIMIT 1", (key,)).fetchone()
    if existing:
        conn.execute("UPDATE facts SET value = ?, ts = ? WHERE id = ?", (value, time.time(), existing["id"]))
    else:
        conn.execute("INSERT INTO facts (key, value, ts) VALUES (?, ?, ?)", (key, value, time.time()))
    conn.commit()


def get_recent_facts(limit: int = 20) -> list[dict[str, Any]]:
    """Return most recent facts ordered by timestamp descending."""
    conn = _get_conn()
    rows = conn.execute(
        "SELECT key, value, ts FROM facts ORDER BY ts DESC LIMIT ?",
        (limit,)
    ).fetchall()
    return [{"key": r["key"], "value": r["value"], "ts": r["ts"]} for r in rows]


def get_latest_summary() -> str | None:
    conn = _get_conn()
    row = conn.execute("SELECT summary FROM summaries ORDER BY id DESC LIMIT 1").fetchone()
    return row["summary"] if row else None


def count_utterances_since_last_summary() -> int:
    conn = _get_conn()
    row = conn.execute("SELECT ts FROM summaries ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        r = conn.execute("SELECT COUNT(*) AS c FROM utterances").fetchone()
        return r["c"] if r else 0
    r = conn.execute("SELECT COUNT(*) AS c FROM utterances WHERE ts > ?", (row["ts"],)).fetchone()
    return r["c"] if r else 0
