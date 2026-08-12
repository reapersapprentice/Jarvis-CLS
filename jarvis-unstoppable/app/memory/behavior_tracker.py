"""Behavioral preference learning with confidence scoring and local-first storage."""
import logging
import time
from typing import Any

from app.memory.sqlite_store import _get_conn

logger = logging.getLogger(__name__)

# Confidence parameters
INITIAL_CONFIDENCE = 0.5
CONFIDENCE_INCREMENT = 0.1
CONFIDENCE_DECAY_PER_DAY = 0.05
CONFIDENCE_MIN = 0.0
CONFIDENCE_MAX = 1.0


class BehaviorTracker:
    """Track and learn behavioral preferences from user interactions."""

    def record_interaction(self, category: str, key: str, value: str) -> None:
        """Record a behavioral observation.

        If the pattern already exists, increment sample count and boost confidence.
        Otherwise, create a new pattern.
        """
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT id, confidence, sample_count FROM behavior_patterns "
                "WHERE category = ? AND pattern_key = ?",
                (category, key),
            ).fetchone()

            if row:
                new_confidence = min(CONFIDENCE_MAX, row["confidence"] + CONFIDENCE_INCREMENT)
                conn.execute(
                    "UPDATE behavior_patterns SET pattern_value = ?, confidence = ?, "
                    "sample_count = sample_count + 1, updated = ? WHERE id = ?",
                    (value, new_confidence, time.time(), row["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO behavior_patterns "
                    "(category, pattern_key, pattern_value, confidence, sample_count, updated) "
                    "VALUES (?, ?, ?, ?, 1, ?)",
                    (category, key, value, INITIAL_CONFIDENCE, time.time()),
                )
            conn.commit()
        finally:
            pass  # _get_conn() is a pooled thread-local connection; do not close

    def get_preferences(self, category: str | None = None, min_confidence: float = 0.3) -> list[dict[str, Any]]:
        """Get learned preferences, optionally filtered by category."""
        conn = _get_conn()
        try:
            if category:
                rows = conn.execute(
                    "SELECT id, category, pattern_key, pattern_value, confidence, sample_count, updated "
                    "FROM behavior_patterns WHERE category = ? AND confidence >= ? "
                    "ORDER BY confidence DESC LIMIT 20",
                    (category, min_confidence),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, category, pattern_key, pattern_value, confidence, sample_count, updated "
                    "FROM behavior_patterns WHERE confidence >= ? "
                    "ORDER BY confidence DESC LIMIT 20",
                    (min_confidence,),
                ).fetchall()
            return [
                {
                    "id": r["id"],
                    "category": r["category"],
                    "key": r["pattern_key"],
                    "value": r["pattern_value"],
                    "confidence": r["confidence"],
                    "sample_count": r["sample_count"],
                }
                for r in rows
            ]
        finally:
            pass  # _get_conn() is a pooled thread-local connection; do not close

    def decay_unused(self, days: int = 30) -> int:
        """Lower confidence on patterns not updated within `days`.
        Returns number of patterns decayed.
        """
        conn = _get_conn()
        try:
            cutoff = time.time() - (days * 86400)
            rows = conn.execute(
                "SELECT id, confidence FROM behavior_patterns WHERE updated < ?",
                (cutoff,),
            ).fetchall()
            decayed = 0
            for r in rows:
                new_conf = max(CONFIDENCE_MIN, r["confidence"] - CONFIDENCE_DECAY_PER_DAY)
                if new_conf <= CONFIDENCE_MIN:
                    conn.execute("DELETE FROM behavior_patterns WHERE id = ?", (r["id"],))
                else:
                    conn.execute(
                        "UPDATE behavior_patterns SET confidence = ?, updated = ? WHERE id = ?",
                        (new_conf, time.time(), r["id"]),
                    )
                decayed += 1
            conn.commit()
            return decayed
        finally:
            pass  # _get_conn() is a pooled thread-local connection; do not close

    def delete_pattern(self, pattern_id: int) -> bool:
        """Delete a specific pattern by ID. User-controllable."""
        conn = _get_conn()
        try:
            conn.execute("DELETE FROM behavior_patterns WHERE id = ?", (pattern_id,))
            conn.commit()
            return True
        except Exception:
            return False
        finally:
            pass  # _get_conn() is a pooled thread-local connection; do not close

    def record_tool_sequence(self, tools: list[str]) -> None:
        """Record a sequence of tool calls for workflow learning.

        Stores the last 3 tools as a workflow sequence pattern. If the sequence
        already exists, increments confidence. This enables predicting the next
        tool the user will likely need.
        """
        if len(tools) < 2:
            return
        # Store sequences of length 2 and 3
        for seq_len in (2, 3):
            if len(tools) >= seq_len:
                seq = tools[-seq_len:]
                key = ">".join(seq)
                self.record_interaction("workflow_sequence", key, str(len(seq)))

    def record_time_action(self, hour: int, action: str) -> None:
        """Record what the user does at a specific hour for time-based prediction."""
        key = f"hour_{hour}"
        self.record_interaction("time_action", key, action)

    def get_workflow_predictions(self, recent_tools: list[str]) -> list[dict[str, Any]]:
        """Predict next tools based on learned workflow sequences.

        Looks for stored sequences that start with the recent tool(s) and
        returns predicted next steps.
        """
        if not recent_tools:
            return []
        predictions = []
        conn = _get_conn()
        try:
            # Check 2-tool and 3-tool prefixes
            for prefix_len in (1, 2):
                if len(recent_tools) >= prefix_len:
                    prefix = ">".join(recent_tools[-prefix_len:])
                    rows = conn.execute(
                        "SELECT pattern_key, confidence, sample_count FROM behavior_patterns "
                        "WHERE category = 'workflow_sequence' AND pattern_key LIKE ? "
                        "AND confidence >= 0.6 ORDER BY confidence DESC LIMIT 5",
                        (prefix + ">%",),
                    ).fetchall()
                    for r in rows:
                        next_tool = r["pattern_key"].split(">")[-1]
                        predictions.append({
                            "tool": next_tool,
                            "confidence": r["confidence"],
                            "sample_count": r["sample_count"],
                            "sequence": r["pattern_key"],
                        })
        finally:
            pass  # _get_conn() is a pooled thread-local connection; do not close
        return predictions

    def get_time_predictions(self, current_hour: int) -> list[dict[str, Any]]:
        """Get predicted actions for the current hour based on learned patterns."""
        conn = _get_conn()
        try:
            key = f"hour_{current_hour}"
            rows = conn.execute(
                "SELECT pattern_value, confidence, sample_count FROM behavior_patterns "
                "WHERE category = 'time_action' AND pattern_key = ? "
                "AND confidence >= 0.5 ORDER BY confidence DESC LIMIT 5",
                (key,),
            ).fetchall()
            return [
                {"action": r["pattern_value"], "confidence": r["confidence"],
                 "sample_count": r["sample_count"]}
                for r in rows
            ]
        finally:
            pass  # _get_conn() is a pooled thread-local connection; do not close

    def clear_all(self) -> None:
        """Delete all learned patterns. Full reset."""
        conn = _get_conn()
        try:
            conn.execute("DELETE FROM behavior_patterns")
            conn.commit()
        finally:
            pass  # _get_conn() is a pooled thread-local connection; do not close


# Module-level singleton
_tracker: BehaviorTracker | None = None


def get_tracker() -> BehaviorTracker:
    global _tracker
    if _tracker is None:
        _tracker = BehaviorTracker()
    return _tracker
