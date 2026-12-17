"""SQLite storage for Phase 4 Daily Macro & Fed News Briefs."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS macro_daily_briefs (
    brief_date TEXT PRIMARY KEY,
    market_snapshot_json TEXT NOT NULL,
    raw_feed_json TEXT NOT NULL,
    verified_brief_json TEXT,
    conversation_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class MacroBriefStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def save_brief(
        self,
        *,
        brief_date: str,
        market_snapshot: list[dict[str, Any]],
        raw_feed: dict[str, Any],
        verified_brief: dict[str, Any],
        conversation_id: str,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO macro_daily_briefs (
                    brief_date, market_snapshot_json, raw_feed_json,
                    verified_brief_json, conversation_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(brief_date) DO UPDATE SET
                    market_snapshot_json = excluded.market_snapshot_json,
                    raw_feed_json = excluded.raw_feed_json,
                    verified_brief_json = excluded.verified_brief_json,
                    conversation_id = excluded.conversation_id,
                    updated_at = excluded.updated_at
                """,
                (
                    brief_date,
                    json.dumps(market_snapshot, ensure_ascii=False),
                    json.dumps(raw_feed, ensure_ascii=False),
                    json.dumps(verified_brief, ensure_ascii=False),
                    conversation_id,
                    now,
                    now,
                ),
            )
