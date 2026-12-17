"""SQLite + FTS5 persistence for Phase 1 Gooaye episodes, paragraphs, and analysis."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from stock_platform.collectors.whatmkreallysaid import FetchedEpisode


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS gooaye_episodes (
    episode_number INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    published_date TEXT NOT NULL,
    source_provider TEXT NOT NULL,
    source_url TEXT NOT NULL,
    site_summary TEXT,
    raw_transcript TEXT NOT NULL,
    cleaned_transcript TEXT NOT NULL,
    analysis_json TEXT,
    community_checked_at TEXT,
    analyzed_at TEXT,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gooaye_paragraphs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_number INTEGER NOT NULL REFERENCES gooaye_episodes(episode_number) ON DELETE CASCADE,
    paragraph_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    heading TEXT,
    is_sponsor INTEGER NOT NULL DEFAULT 0,
    content TEXT NOT NULL,
    UNIQUE(episode_number, paragraph_id)
);

CREATE VIRTUAL TABLE IF NOT EXISTS gooaye_paragraphs_fts USING fts5(
    content,
    episode_number UNINDEXED,
    paragraph_id UNINDEXED,
    content='gooaye_paragraphs',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS gooaye_paragraphs_ai AFTER INSERT ON gooaye_paragraphs BEGIN
    INSERT INTO gooaye_paragraphs_fts(rowid, content, episode_number, paragraph_id)
    VALUES (new.id, new.content, new.episode_number, new.paragraph_id);
END;

CREATE TRIGGER IF NOT EXISTS gooaye_paragraphs_ad AFTER DELETE ON gooaye_paragraphs BEGIN
    INSERT INTO gooaye_paragraphs_fts(gooaye_paragraphs_fts, rowid, content, episode_number, paragraph_id)
    VALUES ('delete', old.id, old.content, old.episode_number, old.paragraph_id);
END;

CREATE TABLE IF NOT EXISTS gooaye_stock_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_number INTEGER NOT NULL REFERENCES gooaye_episodes(episode_number) ON DELETE CASCADE,
    published_date TEXT NOT NULL,
    name TEXT NOT NULL,
    ticker TEXT,
    market TEXT NOT NULL,
    origin TEXT NOT NULL,
    stance TEXT NOT NULL,
    thesis TEXT NOT NULL,
    evidence_quote TEXT NOT NULL,
    section_ref TEXT NOT NULL,
    paragraph_ref TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_gooaye_stock_ticker_date
    ON gooaye_stock_items(ticker, published_date DESC);
"""


class GooayeStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def has_episode(self, episode_number: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM gooaye_episodes WHERE episode_number = ?",
                (episode_number,),
            ).fetchone()
            return row is not None

    def upsert_episode(self, ep: FetchedEpisode) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO gooaye_episodes (
                    episode_number, title, published_date, source_provider, source_url,
                    site_summary, raw_transcript, cleaned_transcript, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(episode_number) DO UPDATE SET
                    title = excluded.title,
                    published_date = excluded.published_date,
                    source_url = excluded.source_url,
                    site_summary = excluded.site_summary,
                    raw_transcript = excluded.raw_transcript,
                    cleaned_transcript = excluded.cleaned_transcript,
                    fetched_at = excluded.fetched_at
                """,
                (
                    ep.episode_number,
                    ep.title,
                    ep.published_date,
                    ep.source_provider,
                    ep.source_url,
                    ep.site_summary,
                    ep.raw_transcript,
                    ep.cleaned_transcript,
                    now,
                ),
            )
            conn.execute(
                "DELETE FROM gooaye_paragraphs WHERE episode_number = ?",
                (ep.episode_number,),
            )
            conn.executemany(
                """
                INSERT INTO gooaye_paragraphs (
                    episode_number, paragraph_id, seq, heading, is_sponsor, content
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        ep.episode_number,
                        p.paragraph_id,
                        p.seq,
                        p.heading,
                        1 if p.is_sponsor else 0,
                        p.content,
                    )
                    for p in ep.paragraphs
                ],
            )

    def save_analysis(self, episode_number: int, analysis: dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        published_date = str(analysis.get("published_date", ""))
        community_checked = analysis.get("community_diff", {}).get("checked_at") if analysis.get("community_diff") else None
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE gooaye_episodes
                SET analysis_json = ?, analyzed_at = ?, community_checked_at = ?
                WHERE episode_number = ?
                """,
                (json.dumps(analysis, ensure_ascii=False, indent=2), now, community_checked, episode_number),
            )
            conn.execute("DELETE FROM gooaye_stock_items WHERE episode_number = ?", (episode_number,))
            items = analysis.get("stock_analyses", [])
            conn.executemany(
                """
                INSERT INTO gooaye_stock_items (
                    episode_number, published_date, name, ticker, market,
                    origin, stance, thesis, evidence_quote, section_ref, paragraph_ref
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        episode_number,
                        published_date,
                        item["name"],
                        item.get("ticker"),
                        item["market"],
                        item["origin"],
                        item["stance"],
                        item["thesis"],
                        item.get("evidence_quote", ""),
                        item.get("section_ref", ""),
                        item.get("paragraph_ref", ""),
                    )
                    for item in items
                ],
            )

    def get_paragraph_range(
        self,
        episode_number: int,
        start_paragraph: str,
        end_paragraph: str,
    ) -> list[dict[str, Any]]:
        start_seq = int(start_paragraph.lstrip("Pp"))
        end_seq = int(end_paragraph.lstrip("Pp"))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT paragraph_id, heading, is_sponsor, content
                FROM gooaye_paragraphs
                WHERE episode_number = ? AND seq BETWEEN ? AND ?
                ORDER BY seq ASC
                """,
                (episode_number, start_seq, end_seq),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_section_text(self, episode_number: int, section_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT title, source_url, analysis_json FROM gooaye_episodes WHERE episode_number = ?",
                (episode_number,),
            ).fetchone()
            if not row or not row["analysis_json"]:
                return None
            analysis = json.loads(row["analysis_json"])
            for sec in analysis.get("sections", []):
                if sec.get("section_id", "").upper() == section_id.upper():
                    paragraphs = self.get_paragraph_range(
                        episode_number,
                        sec["start_paragraph"],
                        sec["end_paragraph"],
                    )
                    return {
                        "episode_number": episode_number,
                        "episode_title": row["title"],
                        "source_url": row["source_url"],
                        "section": sec,
                        "paragraphs": paragraphs,
                    }
            return None

    def search_paragraphs(self, keyword: str, limit: int = 10) -> list[dict[str, Any]]:
        """Search paragraphs using FTS5 first, falling back to substring LIKE for CJK phrases."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT p.episode_number, p.paragraph_id, p.heading, p.content
                FROM gooaye_paragraphs_fts f
                JOIN gooaye_paragraphs p ON p.id = f.rowid
                WHERE gooaye_paragraphs_fts MATCH ?
                LIMIT ?
                """,
                (f'"{keyword}"', limit),
            ).fetchall()
            if not rows:
                rows = conn.execute(
                    """
                    SELECT episode_number, paragraph_id, heading, content
                    FROM gooaye_paragraphs
                    WHERE content LIKE ?
                    ORDER BY episode_number DESC, seq ASC
                    LIMIT ?
                    """,
                    (f"%{keyword}%", limit),
                ).fetchall()
            return [dict(r) for r in rows]
