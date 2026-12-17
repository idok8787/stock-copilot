"""Platform-wide SQLite store for Watchlist, Discord/Channel AGY Sessions, and Notification Logs."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PLATFORM_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS watchlist (
    symbol TEXT PRIMARY KEY,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS channel_sessions (
    channel_key TEXT PRIMARY KEY,     -- e.g. 'discord:1234567890'
    conversation_id TEXT NOT NULL,
    last_message_at TEXT NOT NULL,
    turn_count INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS notification_logs (
    dedup_key TEXT PRIMARY KEY,
    channel TEXT NOT NULL,
    sent_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    tw_date TEXT NOT NULL,
    channel_key TEXT NOT NULL,
    model_name TEXT NOT NULL,
    tier_label TEXT NOT NULL DEFAULT '',
    quota_group TEXT NOT NULL DEFAULT 'Gemini Models',
    duration_seconds REAL NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    thinking_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    five_hour_before INTEGER,
    five_hour_after INTEGER,
    five_hour_used INTEGER,
    weekly_before INTEGER,
    weekly_after INTEGER,
    weekly_used INTEGER,
    question_preview TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_usage_logs_tw_date ON usage_logs(tw_date);
"""


class PlatformStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(PLATFORM_SCHEMA_SQL)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    # --- Watchlist ---
    def list_watchlist(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT symbol, note, created_at FROM watchlist ORDER BY created_at ASC").fetchall()
            return [dict(r) for r in rows]

    def add_watchlist(self, symbol: str, note: str = "") -> dict[str, Any]:
        sym = symbol.strip().upper().replace(".TW", "").replace(".TWO", "")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO watchlist (symbol, note, created_at) VALUES (?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET note = excluded.note
                """,
                (sym, note.strip(), now),
            )
        return {"symbol": sym, "note": note.strip(), "status": "added"}

    def remove_watchlist(self, symbol: str) -> dict[str, Any]:
        sym = symbol.strip().upper().replace(".TW", "").replace(".TWO", "")
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM watchlist WHERE symbol = ?", (sym,))
        return {"symbol": sym, "deleted": cur.rowcount > 0}

    # --- Channel AGY Sessions ---
    def get_session(self, channel_key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM channel_sessions WHERE channel_key = ?",
                (channel_key,),
            ).fetchone()
            return dict(row) if row else None

    def upsert_session(self, channel_key: str, conversation_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO channel_sessions (channel_key, conversation_id, last_message_at, turn_count)
                VALUES (?, ?, ?, 1)
                ON CONFLICT(channel_key) DO UPDATE SET
                    conversation_id = excluded.conversation_id,
                    last_message_at = excluded.last_message_at,
                    turn_count = channel_sessions.turn_count + 1
                """,
                (channel_key, conversation_id, now),
            )

    def clear_session(self, channel_key: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM channel_sessions WHERE channel_key = ?", (channel_key,))
            return cur.rowcount > 0

    # --- Per-Query Quota & Token Usage Logs ---
    def record_usage(
        self,
        *,
        tw_date: str,
        channel_key: str,
        model_name: str,
        tier_label: str,
        quota_group: str,
        duration_seconds: float,
        usage: dict[str, Any],
        quota_diff: dict[str, Any] | None,
        question_preview: str = "",
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        qd = quota_diff or {}
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO usage_logs (
                    created_at, tw_date, channel_key, model_name, tier_label, quota_group,
                    duration_seconds, input_tokens, cache_read_tokens, thinking_tokens, output_tokens,
                    five_hour_before, five_hour_after, five_hour_used,
                    weekly_before, weekly_after, weekly_used, question_preview
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    tw_date,
                    channel_key,
                    model_name,
                    tier_label,
                    quota_group,
                    round(float(duration_seconds or 0.0), 2),
                    int(usage.get("input_tokens") or 0),
                    int(usage.get("cache_read_tokens") or 0),
                    int(usage.get("thinking_tokens") or 0),
                    int(usage.get("output_tokens") or 0),
                    qd.get("five_hour_before"),
                    qd.get("five_hour_after"),
                    qd.get("five_hour_used"),
                    qd.get("weekly_before"),
                    qd.get("weekly_after"),
                    qd.get("weekly_used"),
                    question_preview[:120],
                ),
            )

    def get_daily_usage_summary(self, tw_date: str) -> dict[str, Any]:
        with self._connect() as conn:
            tot = conn.execute(
                """
                SELECT
                    COUNT(*) AS query_count,
                    COALESCE(SUM(input_tokens), 0) AS input_tokens,
                    COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
                    COALESCE(SUM(thinking_tokens), 0) AS thinking_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens,
                    COALESCE(SUM(COALESCE(five_hour_used, 0)), 0) AS five_hour_used_sum,
                    COALESCE(SUM(COALESCE(weekly_used, 0)), 0) AS weekly_used_sum
                FROM usage_logs
                WHERE tw_date = ?
                """,
                (tw_date,),
            ).fetchone()
            by_model = conn.execute(
                """
                SELECT
                    model_name,
                    quota_group,
                    COUNT(*) AS query_count,
                    COALESCE(SUM(input_tokens), 0) AS input_tokens,
                    COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens,
                    COALESCE(SUM(output_tokens), 0) AS output_tokens,
                    COALESCE(SUM(COALESCE(five_hour_used, 0)), 0) AS five_hour_used_sum
                FROM usage_logs
                WHERE tw_date = ?
                GROUP BY model_name, quota_group
                ORDER BY query_count DESC
                """,
                (tw_date,),
            ).fetchall()
        return {
            "tw_date": tw_date,
            "totals": dict(tot) if tot else {},
            "by_model": [dict(r) for r in by_model],
        }
