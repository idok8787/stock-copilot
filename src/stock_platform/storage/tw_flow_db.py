"""SQLite persistence for Phase 2 Taiwan daily money flow (TWSE + TPEX prices & institutional NTD)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from stock_platform.collectors.twse_flow import TwMarketDaySnapshot


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tw_market_daily (
    trade_date TEXT PRIMARY KEY,
    taiex_close REAL NOT NULL,
    taiex_change REAL NOT NULL,
    taiex_pct REAL NOT NULL,
    total_turnover_ntd INTEGER NOT NULL,
    electronic_share_pct REAL NOT NULL,
    foreign_net_ntd INTEGER NOT NULL,
    trust_net_ntd INTEGER NOT NULL,
    dealer_prop_net_ntd INTEGER NOT NULL,
    dealer_hedge_net_ntd INTEGER NOT NULL,
    total_inst_net_ntd INTEGER NOT NULL,
    margin_balance_k_ntd INTEGER NOT NULL,
    margin_change_k_ntd INTEGER NOT NULL,
    short_balance_lots INTEGER NOT NULL,
    short_change_lots INTEGER NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tw_sector_daily (
    trade_date TEXT NOT NULL REFERENCES tw_market_daily(trade_date) ON DELETE CASCADE,
    sector_name TEXT NOT NULL,
    is_parent INTEGER NOT NULL DEFAULT 0,
    turnover_ntd INTEGER NOT NULL,
    turnover_share_pct REAL NOT NULL,
    volume_shares INTEGER NOT NULL,
    transactions INTEGER NOT NULL,
    index_close REAL,
    pct_change REAL,
    PRIMARY KEY (trade_date, sector_name)
);

CREATE TABLE IF NOT EXISTS tw_inst_stock_daily (
    trade_date TEXT NOT NULL REFERENCES tw_market_daily(trade_date) ON DELETE CASCADE,
    symbol TEXT NOT NULL,
    name TEXT NOT NULL,
    market TEXT NOT NULL DEFAULT 'TWSE',
    close_price REAL,
    pct_change REAL,
    turnover_ntd INTEGER NOT NULL DEFAULT 0,
    foreign_net_shares INTEGER NOT NULL,
    trust_net_shares INTEGER NOT NULL,
    dealer_net_shares INTEGER NOT NULL,
    total_net_shares INTEGER NOT NULL,
    foreign_net_ntd INTEGER NOT NULL DEFAULT 0,
    trust_net_ntd INTEGER NOT NULL DEFAULT 0,
    dealer_net_ntd INTEGER NOT NULL DEFAULT 0,
    total_net_ntd INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (trade_date, symbol)
);

CREATE INDEX IF NOT EXISTS idx_tw_sector_name_date ON tw_sector_daily(sector_name, trade_date DESC);
CREATE INDEX IF NOT EXISTS idx_tw_inst_symbol_date ON tw_inst_stock_daily(symbol, trade_date DESC);
"""

MIGRATION_COLUMNS = [
    ("market", "TEXT NOT NULL DEFAULT 'TWSE'"),
    ("close_price", "REAL"),
    ("pct_change", "REAL"),
    ("turnover_ntd", "INTEGER NOT NULL DEFAULT 0"),
    ("foreign_net_ntd", "INTEGER NOT NULL DEFAULT 0"),
    ("trust_net_ntd", "INTEGER NOT NULL DEFAULT 0"),
    ("dealer_net_ntd", "INTEGER NOT NULL DEFAULT 0"),
    ("total_net_ntd", "INTEGER NOT NULL DEFAULT 0"),
]


class TwFlowStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)
            self._migrate_v2(conn)

    @staticmethod
    def _migrate_v2(conn: sqlite3.Connection) -> None:
        existing = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(tw_inst_stock_daily)").fetchall()
        }
        for col, col_def in MIGRATION_COLUMNS:
            if col not in existing:
                conn.execute(f"ALTER TABLE tw_inst_stock_daily ADD COLUMN {col} {col_def}")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def has_v2_date(self, trade_date: str) -> bool:
        """Check whether a date exists AND has v2 price + TPEX data populated."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM tw_inst_stock_daily
                WHERE trade_date = ? AND close_price IS NOT NULL AND market = 'TPEX'
                """,
                (trade_date,),
            ).fetchone()
            return bool(row and row["cnt"] > 50)

    def has_date(self, trade_date: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM tw_market_daily WHERE trade_date = ?",
                (trade_date,),
            ).fetchone()
            return row is not None

    def upsert_day(self, snap: TwMarketDaySnapshot) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tw_market_daily (
                    trade_date, taiex_close, taiex_change, taiex_pct,
                    total_turnover_ntd, electronic_share_pct,
                    foreign_net_ntd, trust_net_ntd, dealer_prop_net_ntd, dealer_hedge_net_ntd,
                    total_inst_net_ntd, margin_balance_k_ntd, margin_change_k_ntd,
                    short_balance_lots, short_change_lots, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date) DO UPDATE SET
                    taiex_close = excluded.taiex_close,
                    taiex_change = excluded.taiex_change,
                    taiex_pct = excluded.taiex_pct,
                    total_turnover_ntd = excluded.total_turnover_ntd,
                    electronic_share_pct = excluded.electronic_share_pct,
                    foreign_net_ntd = excluded.foreign_net_ntd,
                    trust_net_ntd = excluded.trust_net_ntd,
                    dealer_prop_net_ntd = excluded.dealer_prop_net_ntd,
                    dealer_hedge_net_ntd = excluded.dealer_hedge_net_ntd,
                    total_inst_net_ntd = excluded.total_inst_net_ntd,
                    margin_balance_k_ntd = excluded.margin_balance_k_ntd,
                    margin_change_k_ntd = excluded.margin_change_k_ntd,
                    short_balance_lots = excluded.short_balance_lots,
                    short_change_lots = excluded.short_change_lots,
                    fetched_at = excluded.fetched_at
                """,
                (
                    snap.trade_date,
                    snap.taiex_close,
                    snap.taiex_change,
                    snap.taiex_pct,
                    snap.total_turnover_ntd,
                    snap.electronic_share_pct,
                    snap.foreign_net_ntd,
                    snap.trust_net_ntd,
                    snap.dealer_prop_net_ntd,
                    snap.dealer_hedge_net_ntd,
                    snap.total_inst_net_ntd,
                    snap.margin_balance_k_ntd,
                    snap.margin_change_k_ntd,
                    snap.short_balance_lots,
                    snap.short_change_lots,
                    now,
                ),
            )
            conn.execute("DELETE FROM tw_sector_daily WHERE trade_date = ?", (snap.trade_date,))
            conn.executemany(
                """
                INSERT INTO tw_sector_daily (
                    trade_date, sector_name, is_parent, turnover_ntd,
                    turnover_share_pct, volume_shares, transactions, index_close, pct_change
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        snap.trade_date,
                        s.sector_name,
                        1 if s.is_parent else 0,
                        s.turnover_ntd,
                        s.turnover_share_pct,
                        s.volume_shares,
                        s.transactions,
                        s.index_close,
                        s.pct_change,
                    )
                    for s in snap.sectors
                ],
            )
            conn.execute("DELETE FROM tw_inst_stock_daily WHERE trade_date = ?", (snap.trade_date,))
            conn.executemany(
                """
                INSERT INTO tw_inst_stock_daily (
                    trade_date, symbol, name, market, close_price, pct_change, turnover_ntd,
                    foreign_net_shares, trust_net_shares, dealer_net_shares, total_net_shares,
                    foreign_net_ntd, trust_net_ntd, dealer_net_ntd, total_net_ntd
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        snap.trade_date,
                        st.symbol,
                        st.name,
                        st.market,
                        st.close_price,
                        st.pct_change,
                        st.turnover_ntd,
                        st.foreign_net_shares,
                        st.trust_net_shares,
                        st.dealer_net_shares,
                        st.total_net_shares,
                        st.foreign_net_ntd,
                        st.trust_net_ntd,
                        st.dealer_net_ntd,
                        st.total_net_ntd,
                    )
                    for st in snap.stock_insts
                ],
            )

    def get_recent_market_days(self, limit: int = 12) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tw_market_daily ORDER BY trade_date DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def get_sectors_for_dates(self, dates: list[str]) -> list[dict[str, Any]]:
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM tw_sector_daily
                WHERE trade_date IN ({placeholders})
                ORDER BY trade_date ASC, turnover_ntd DESC
                """,
                dates,
            ).fetchall()
            return [dict(r) for r in rows]

    def get_stock_insts_for_dates(self, dates: list[str]) -> list[dict[str, Any]]:
        if not dates:
            return []
        placeholders = ",".join("?" for _ in dates)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM tw_inst_stock_daily
                WHERE trade_date IN ({placeholders})
                ORDER BY trade_date ASC
                """,
                dates,
            ).fetchall()
            return [dict(r) for r in rows]

    def get_gooaye_mentions_by_symbol(self) -> dict[str, list[dict[str, Any]]]:
        """Cross-link Phase 1 Gooaye mentions for Taiwan stock codes stored in the same SQLite DB."""
        with self._connect() as conn:
            tbl = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='gooaye_stock_items'"
            ).fetchone()
            if not tbl:
                return {}
            rows = conn.execute(
                """
                SELECT episode_number, published_date, name, ticker, stance, section_ref, paragraph_ref
                FROM gooaye_stock_items
                WHERE ticker IS NOT NULL
                ORDER BY episode_number DESC
                """
            ).fetchall()
        out: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            raw_t = str(r["ticker"] or "").upper().replace(".TW", "").replace(".TWO", "").strip()
            if raw_t.isdigit():
                out.setdefault(raw_t, []).append(dict(r))
        return out
