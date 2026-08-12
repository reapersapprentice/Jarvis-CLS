"""IMAP inbox reader skill — reads email inbox for morning briefings.

Env vars:
  IMAP_HOST     — e.g. imap.gmail.com
  IMAP_USER     — email address
  IMAP_PASS     — app password
  IMAP_PORT     — default 993 (SSL)

Phase 9 enhancements:
- Connection pooling: reuse IMAP connection for 5 minutes
- Priority detection: scan subject/sender for urgent keywords
- ``check_new_mail()`` for ambient trigger use
- Proper error recovery on IMAP timeout/disconnect
"""
import email
import email.header
import imaplib
import logging
import os
import threading
import time
from typing import Any

from app.constants import RiskTier
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)

# Connection pool: reuse IMAP connections for up to 5 minutes
_conn_pool_lock = threading.Lock()
_conn_pool: dict[str, tuple] = {}  # key -> (connection, expiry_ts)
# imaplib connections are not thread-safe; this serializes concurrent USE of a
# pooled connection (the pool lock above only guards pool bookkeeping).
_pool_use_lock = threading.Lock()
_POOL_TTL = 300  # 5 minutes

# Urgent keywords for priority detection
_URGENT_KEYWORDS = frozenset({
    "urgent", "asap", "critical", "emergency", "action required",
    "immediate", "time-sensitive", "important", "deadline", "priority",
})


def _decode_header(header_val: str) -> str:
    """Decode RFC 2047 encoded header."""
    if not header_val:
        return ""
    parts = email.header.decode_header(header_val)
    decoded = []
    for part, charset in parts:
        if isinstance(part, bytes):
            decoded.append(part.decode(charset or "utf-8", errors="replace"))
        else:
            decoded.append(str(part))
    return " ".join(decoded)


class InboxReaderSkill(BaseSkill):
    name = "inbox_reader"
    description = "Read email inbox via IMAP — list unread messages, read message body, search emails"
    examples = [
        "Check my email",
        "Any new emails?",
        "Read the latest email",
        "Search my inbox for invoices",
        "How many unread emails do I have?",
    ]
    risk_tier = RiskTier.NETWORK
    args_schema = {
        "action": "unread|read|search|count",
        "count": "number of messages to return (default 5)",
        "message_id": "message ID for read action",
        "query": "search query for search action",
        "folder": "optional IMAP folder (default INBOX)",
    }
    category = "communication"
    output_schema = {"required_keys": ["messages"]}
    async_capable = True

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        host = os.environ.get("IMAP_HOST", "")
        user = os.environ.get("IMAP_USER", "")
        password = os.environ.get("IMAP_PASS", "")
        port = int(os.environ.get("IMAP_PORT", "993"))

        if not all([host, user, password]):
            return {
                "error": "IMAP not configured. Set IMAP_HOST, IMAP_USER, IMAP_PASS env vars.",
                "messages": [],
            }

        action = (args.get("action") or "unread").lower()
        folder = args.get("folder") or "INBOX"

        try:
            conn = imaplib.IMAP4_SSL(host, port)
            conn.login(user, password)
            conn.select(folder, readonly=True)
        except Exception as e:
            return {"error": f"IMAP connection failed: {e}", "messages": []}

        try:
            if action == "count":
                return self._count_unread(conn)
            elif action == "unread":
                return self._list_unread(conn, int(args.get("count") or 5))
            elif action == "read":
                return self._read_message(conn, args.get("message_id") or "")
            elif action == "search":
                return self._search(conn, args.get("query") or "", int(args.get("count") or 5))
            else:
                return {"error": "action must be unread|read|search|count", "messages": []}
        finally:
            try:
                conn.logout()
            except Exception:
                pass

    def _count_unread(self, conn: imaplib.IMAP4_SSL) -> dict:
        _, data = conn.search(None, "UNSEEN")
        ids = data[0].split() if data[0] else []
        return {"messages": [], "unread_count": len(ids)}

    def _list_unread(self, conn: imaplib.IMAP4_SSL, count: int) -> dict:
        _, data = conn.search(None, "UNSEEN")
        ids = data[0].split() if data[0] else []
        ids = ids[-count:]  # Most recent
        ids.reverse()

        messages = []
        for msg_id in ids:
            msg = self._fetch_headers(conn, msg_id)
            if msg:
                messages.append(msg)

        return {"messages": messages, "unread_count": len(data[0].split()) if data[0] else 0}

    def _read_message(self, conn: imaplib.IMAP4_SSL, message_id: str) -> dict:
        if not message_id:
            return {"error": "message_id required", "messages": []}
        _, data = conn.fetch(message_id, "(RFC822)")
        if not data or not data[0]:
            return {"error": f"Message {message_id} not found", "messages": []}

        raw = data[0][1] if isinstance(data[0], tuple) else data[0]
        msg = email.message_from_bytes(raw)

        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                ct = part.get_content_type()
                if ct == "text/plain":
                    payload = part.get_payload(decode=True)
                    if isinstance(payload, bytes):
                        body = payload.decode("utf-8", errors="replace")
                    break
        else:
            payload = msg.get_payload(decode=True)
            if isinstance(payload, bytes):
                body = payload.decode("utf-8", errors="replace")

        return {
            "messages": [{
                "id": message_id,
                "from": _decode_header(msg.get("From", "")),
                "subject": _decode_header(msg.get("Subject", "")),
                "date": msg.get("Date", ""),
                "body": body[:5000],  # Cap body size
            }],
        }

    def _search(self, conn: imaplib.IMAP4_SSL, query: str, count: int) -> dict:
        if not query:
            return {"error": "query required for search", "messages": []}
        # IMAP SEARCH for subject or from containing query.
        # Escape backslash and quote so the query cannot break out of the
        # quoted string and inject IMAP search operators.
        q = query.replace("\\", "\\\\").replace('"', '\\"')
        _, data = conn.search(None, f'(OR SUBJECT "{q}" FROM "{q}")')
        ids = data[0].split() if data[0] else []
        ids = ids[-count:]
        ids.reverse()

        messages = []
        for msg_id in ids:
            msg = self._fetch_headers(conn, msg_id)
            if msg:
                messages.append(msg)

        return {"messages": messages, "total_matches": len(data[0].split()) if data[0] else 0}

    def _fetch_headers(self, conn: imaplib.IMAP4_SSL, msg_id: bytes) -> dict | None:
        _, data = conn.fetch(msg_id.decode(), "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
        if not data or not data[0]:
            return None
        raw = data[0][1] if isinstance(data[0], tuple) else data[0]
        msg = email.message_from_bytes(raw)
        subject = _decode_header(msg.get("Subject", ""))
        sender = _decode_header(msg.get("From", ""))
        return {
            "id": msg_id.decode(),
            "from": sender,
            "subject": subject,
            "date": msg.get("Date", ""),
            "priority": _detect_priority(subject, sender),
        }


def _detect_priority(subject: str, sender: str) -> str:
    """Detect email priority from subject and sender keywords.

    Returns 'urgent', 'high', or 'normal'.
    """
    combined = (subject + " " + sender).lower()
    for kw in _URGENT_KEYWORDS:
        if kw in combined:
            return "urgent"
    # Check for common priority headers that might be in subject
    if "[high]" in combined or "!!" in subject:
        return "high"
    return "normal"


def _get_pooled_connection(host: str, port: int, user: str, password: str) -> imaplib.IMAP4_SSL | None:
    """Get or create a pooled IMAP connection with TTL-based expiry."""
    key = f"{host}:{port}:{user}"
    now = time.time()

    with _conn_pool_lock:
        if key in _conn_pool:
            conn, expiry = _conn_pool[key]
            if now < expiry:
                # Test if connection is still alive
                try:
                    conn.noop()
                    return conn
                except Exception:
                    # Connection dead, remove from pool
                    try:
                        conn.logout()
                    except Exception:
                        pass
                    del _conn_pool[key]

    # Create new connection
    try:
        conn = imaplib.IMAP4_SSL(host, port)
        conn.login(user, password)
        with _conn_pool_lock:
            _conn_pool[key] = (conn, now + _POOL_TTL)
        return conn
    except Exception as e:
        logger.warning("IMAP connection failed: %s", e)
        return None


def check_new_mail(max_count: int = 10) -> list[dict[str, Any]]:
    """Quick check for new unread emails — designed for ambient trigger use.

    Returns a list of unread message headers with priority detection.
    Uses connection pooling for efficiency.
    """
    host = os.environ.get("IMAP_HOST", "")
    user = os.environ.get("IMAP_USER", "")
    password = os.environ.get("IMAP_PASS", "")
    port = int(os.environ.get("IMAP_PORT", "993"))

    if not all([host, user, password]):
        return []

    conn = _get_pooled_connection(host, port, user, password)
    if not conn:
        return []

    try:
        with _pool_use_lock:
            conn.select("INBOX", readonly=True)
            _, data = conn.search(None, "UNSEEN")
            ids = data[0].split() if data[0] else []
            ids = ids[-max_count:]
            ids.reverse()

            messages = []
            for msg_id in ids:
                _, hdr_data = conn.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                if not hdr_data or not hdr_data[0]:
                    continue
                raw = hdr_data[0][1] if isinstance(hdr_data[0], tuple) else hdr_data[0]
                msg = email.message_from_bytes(raw)
                subject = _decode_header(msg.get("Subject", ""))
                sender = _decode_header(msg.get("From", ""))
                messages.append({
                    "id": msg_id.decode(),
                    "from": sender,
                    "subject": subject,
                    "date": msg.get("Date", ""),
                    "priority": _detect_priority(subject, sender),
                })
            return messages
    except Exception as e:
        logger.debug("check_new_mail error: %s", e)
        return []
