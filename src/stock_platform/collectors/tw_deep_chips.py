"""Phase 2.5 Collector: Per-Stock Margin/Short/Securities-Lending (TWSE+TPEX) & Weekly TDCC Whale Holdings."""

from __future__ import annotations

import csv
import io
import random
import sqlite3
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import requests


USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

DEEP_CHIPS_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS tw_margin_stock_daily (
    trade_date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    name TEXT NOT NULL,
    market TEXT NOT NULL,
    margin_prev_lots INTEGER NOT NULL DEFAULT 0,
    margin_bal_lots INTEGER NOT NULL DEFAULT 0,
    margin_chg_lots INTEGER NOT NULL DEFAULT 0,
    margin_limit_lots INTEGER NOT NULL DEFAULT 0,
    margin_usage_pct REAL NOT NULL DEFAULT 0.0,
    short_bal_lots INTEGER NOT NULL DEFAULT 0,
    short_chg_lots INTEGER NOT NULL DEFAULT 0,
    short_margin_ratio_pct REAL NOT NULL DEFAULT 0.0,
    sbl_short_bal_lots INTEGER NOT NULL DEFAULT 0,
    sbl_short_chg_lots INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (trade_date, symbol)
);

CREATE TABLE IF NOT EXISTS tw_tdcc_weekly (
    week_date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    total_holders INTEGER NOT NULL DEFAULT 0,
    whale_400_pct REAL NOT NULL DEFAULT 0.0,
    whale_400_holders INTEGER NOT NULL DEFAULT 0,
    whale_1000_pct REAL NOT NULL DEFAULT 0.0,
    whale_1000_holders INTEGER NOT NULL DEFAULT 0,
    retail_under50_pct REAL NOT NULL DEFAULT 0.0,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (week_date, symbol)
);

CREATE INDEX IF NOT EXISTS idx_tw_margin_sym_date ON tw_margin_stock_daily(symbol, trade_date DESC);
CREATE INDEX IF NOT EXISTS idx_tw_tdcc_sym_week ON tw_tdcc_weekly(symbol, week_date DESC);
"""


def _to_int(v: Any) -> int:
    s = str(v or "").replace(",", "").strip()
    if not s or s in {"-", "--"}:
        return 0
    try:
        return int(float(s))
    except ValueError:
        return 0


def _to_float(v: Any) -> float:
    s = str(v or "").replace(",", "").strip()
    if not s or s in {"-", "--"}:
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


class TwDeepChipsStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(DEEP_CHIPS_SCHEMA_SQL)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def has_margin_date(self, trade_date: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM tw_margin_stock_daily WHERE trade_date = ?",
                (trade_date,),
            ).fetchone()
            return bool(row and row["cnt"] > 500)

    def upsert_margin_day(self, trade_date: str, rows: list[dict[str, Any]]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM tw_margin_stock_daily WHERE trade_date = ?", (trade_date,))
            conn.executemany(
                """
                INSERT INTO tw_margin_stock_daily (
                    trade_date, symbol, name, market,
                    margin_prev_lots, margin_bal_lots, margin_chg_lots, margin_limit_lots, margin_usage_pct,
                    short_bal_lots, short_chg_lots, short_margin_ratio_pct,
                    sbl_short_bal_lots, sbl_short_chg_lots
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        trade_date,
                        r["symbol"],
                        r["name"],
                        r["market"],
                        r["margin_prev_lots"],
                        r["margin_bal_lots"],
                        r["margin_chg_lots"],
                        r["margin_limit_lots"],
                        r["margin_usage_pct"],
                        r["short_bal_lots"],
                        r["short_chg_lots"],
                        r["short_margin_ratio_pct"],
                        r["sbl_short_bal_lots"],
                        r["sbl_short_chg_lots"],
                    )
                    for r in rows
                ],
            )

    def has_tdcc_week(self, week_date: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM tw_tdcc_weekly WHERE week_date = ?",
                (week_date,),
            ).fetchone()
            return bool(row and row["cnt"] > 500)

    def upsert_tdcc_week(self, week_date: str, rows: list[dict[str, Any]]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("DELETE FROM tw_tdcc_weekly WHERE week_date = ?", (week_date,))
            conn.executemany(
                """
                INSERT INTO tw_tdcc_weekly (
                    week_date, symbol, total_holders,
                    whale_400_pct, whale_400_holders,
                    whale_1000_pct, whale_1000_holders,
                    retail_under50_pct, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        week_date,
                        r["symbol"],
                        r["total_holders"],
                        r["whale_400_pct"],
                        r["whale_400_holders"],
                        r["whale_1000_pct"],
                        r["whale_1000_holders"],
                        r["retail_under50_pct"],
                        now,
                    )
                    for r in rows
                ],
            )

    def get_stock_deep_chips(self, symbol: str, days: int = 7) -> dict[str, Any]:
        with self._connect() as conn:
            m_rows = conn.execute(
                """
                SELECT * FROM tw_margin_stock_daily
                WHERE symbol = ?
                ORDER BY trade_date DESC LIMIT ?
                """,
                (symbol, days),
            ).fetchall()
            t_rows = conn.execute(
                """
                SELECT * FROM tw_tdcc_weekly
                WHERE symbol = ?
                ORDER BY week_date DESC LIMIT 4
                """,
                (symbol,),
            ).fetchall()

        margin_hist = [dict(r) for r in reversed(m_rows)]
        tdcc_hist = [dict(r) for r in reversed(t_rows)]
        margin_5d_chg = sum(r["margin_chg_lots"] for r in margin_hist[-5:]) if margin_hist else 0
        sbl_5d_chg = sum(r["sbl_short_chg_lots"] for r in margin_hist[-5:]) if margin_hist else 0

        tdcc_delta_1000 = None
        if len(tdcc_hist) >= 2:
            tdcc_delta_1000 = round(tdcc_hist[-1]["whale_1000_pct"] - tdcc_hist[-2]["whale_1000_pct"], 2)

        return {
            "margin_available": len(margin_hist) > 0,
            "latest_margin": margin_hist[-1] if margin_hist else None,
            "margin_5d_chg_lots": margin_5d_chg,
            "sbl_5d_chg_lots": sbl_5d_chg,
            "margin_history": margin_hist,
            "tdcc_available": len(tdcc_hist) > 0,
            "latest_tdcc": tdcc_hist[-1] if tdcc_hist else None,
            "tdcc_delta_1000_pct": tdcc_delta_1000,
            "tdcc_history": tdcc_hist,
        }

    def get_market_margin_highlights(self, trade_date: str) -> dict[str, Any]:
        """Rank stocks by biggest margin flush, margin surge, high margin usage, and SBL short surges.

        If `trade_date` margin data is not published yet (typically published around 20:30-21:00),
        gracefully falls back to the latest available margin date in SQLite.
        """
        with self._connect() as conn:
            effective_date = trade_date
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM tw_margin_stock_daily WHERE trade_date = ?",
                (trade_date,),
            ).fetchone()
            if not cnt_row or cnt_row["cnt"] == 0:
                latest_m = conn.execute("SELECT MAX(trade_date) AS d FROM tw_margin_stock_daily").fetchone()
                if latest_m and latest_m["d"]:
                    effective_date = latest_m["d"]

            rows = conn.execute(
                """
                SELECT m.*, i.close_price, i.pct_change
                FROM tw_margin_stock_daily m
                LEFT JOIN tw_inst_stock_daily i
                  ON i.trade_date = m.trade_date AND i.symbol = m.symbol
                WHERE m.trade_date = ?
                """,
                (effective_date,),
            ).fetchall()
            tdcc_week_row = conn.execute("SELECT MAX(week_date) AS w FROM tw_tdcc_weekly").fetchone()
            latest_week = tdcc_week_row["w"] if tdcc_week_row else None
            tdcc_map: dict[str, dict[str, Any]] = {}
            if latest_week:
                for tr in conn.execute("SELECT * FROM tw_tdcc_weekly WHERE week_date = ?", (latest_week,)).fetchall():
                    tdcc_map[tr["symbol"]] = dict(tr)

        items: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            px = d.get("close_price") or 0.0
            d["margin_chg_yi"] = round((d["margin_chg_lots"] * 1000 * px) / 1e8, 2) if px else 0.0
            d["sbl_chg_yi"] = round((d["sbl_short_chg_lots"] * 1000 * px) / 1e8, 2) if px else 0.0
            td = tdcc_map.get(d["symbol"])
            d["whale_1000_pct"] = td["whale_1000_pct"] if td else None
            d["whale_400_pct"] = td["whale_400_pct"] if td else None
            items.append(d)

        # Filter to normal stocks (4-digit codes, avoiding ETFs like 00631L distortion where desired, though keep ETFs visible in flush!)
        margin_flush_top = sorted(items, key=lambda x: x["margin_chg_yi"])[:15]
        margin_surge_top = sorted(items, key=lambda x: x["margin_chg_yi"], reverse=True)[:15]
        high_usage_top = sorted(
            [x for x in items if x["margin_bal_lots"] >= 2000 and x["margin_usage_pct"] > 0 and not x["symbol"].startswith("00")],
            key=lambda x: x["margin_usage_pct"],
            reverse=True,
        )[:15]
        sbl_surge_top = sorted(
            [x for x in items if x["sbl_short_chg_lots"] > 0],
            key=lambda x: x["sbl_chg_yi"],
            reverse=True,
        )[:15]

        return {
            "trade_date": effective_date,
            "tdcc_week_date": latest_week,
            "total_stocks": len(items),
            "margin_flush_top": margin_flush_top,
            "margin_surge_top": margin_surge_top,
            "high_usage_top": high_usage_top,
            "sbl_surge_top": sbl_surge_top,
        }


class TwDeepChipsCollector:
    def __init__(self, delay_range: tuple[float, float] = (0.5, 1.0), timeout: int = 25) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.delay_range = delay_range
        self.timeout = timeout
        self._last_ts = 0.0

    def _get(self, url: str) -> requests.Response:
        elapsed = time.monotonic() - self._last_ts
        wait = random.uniform(*self.delay_range)
        if self._last_ts > 0 and elapsed < wait:
            time.sleep(wait - elapsed)
        resp = self.session.get(url, timeout=self.timeout)
        self._last_ts = time.monotonic()
        resp.raise_for_status()
        return resp

    def fetch_margin_day(self, day: date) -> list[dict[str, Any]]:
        """Fetch TWSE + TPEX per-stock margin/short balances + TWSE TWT93U securities lending."""
        ymd = day.strftime("%Y%m%d")
        slash_date = day.strftime("%Y/%m/%d")
        out_map: dict[str, dict[str, Any]] = {}

        # 1. TWSE MI_MARGN selectType=ALL (table 1 = individual listed stocks)
        r_twse = self._get(
            f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={ymd}&selectType=ALL&response=json"
        ).json()
        tables = r_twse.get("tables") or []
        if r_twse.get("stat") == "OK" and len(tables) >= 2 and tables[1].get("data"):
            for row in tables[1]["data"]:
                if len(row) < 15:
                    continue
                sym = str(row[0]).strip()
                name = str(row[1]).strip()
                m_prev = _to_int(row[5])
                m_bal = _to_int(row[6])
                m_lim = _to_int(row[7])
                s_prev = _to_int(row[11])
                s_bal = _to_int(row[12])
                usage = round((m_bal / m_lim) * 100.0, 2) if m_lim > 0 else 0.0
                sm_ratio = round((s_bal / m_bal) * 100.0, 2) if m_bal > 0 else 0.0
                out_map[sym] = {
                    "symbol": sym,
                    "name": name,
                    "market": "TWSE",
                    "margin_prev_lots": m_prev,
                    "margin_bal_lots": m_bal,
                    "margin_chg_lots": m_bal - m_prev,
                    "margin_limit_lots": m_lim,
                    "margin_usage_pct": usage,
                    "short_bal_lots": s_bal,
                    "short_chg_lots": s_bal - s_prev,
                    "short_margin_ratio_pct": sm_ratio,
                    "sbl_short_bal_lots": 0,
                    "sbl_short_chg_lots": 0,
                }

        # 2. TWSE TWT93U (Securities Lending / 借券賣出餘額, reported in shares -> convert to lots!)
        try:
            r_sbl = self._get(
                f"https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U?date={ymd}&response=json"
            ).json()
            if r_sbl.get("stat") == "OK" and r_sbl.get("data"):
                for row in r_sbl["data"]:
                    if len(row) < 13:
                        continue
                    sym = str(row[0]).strip()
                    sbl_prev = int(round(_to_int(row[8]) / 1000))
                    sbl_curr = int(round(_to_int(row[12]) / 1000))
                    if sym in out_map:
                        out_map[sym]["sbl_short_bal_lots"] = sbl_curr
                        out_map[sym]["sbl_short_chg_lots"] = sbl_curr - sbl_prev
        except Exception as exc:
            print(f"      [WARN] TWSE TWT93U failed for {ymd}: {exc}")

        # 3. TPEX OTC per-stock margin/short balances
        try:
            r_tpex = self._get(
                f"https://www.tpex.org.tw/www/zh-tw/margin/balance?date={slash_date}&id=&response=json"
            ).json()
            t_tables = r_tpex.get("tables") or []
            if t_tables and t_tables[0].get("data"):
                for row in t_tables[0]["data"]:
                    if len(row) < 18:
                        continue
                    sym = str(row[0]).strip()
                    name = str(row[1]).strip()
                    m_prev = _to_int(row[2])
                    m_bal = _to_int(row[6])
                    usage = _to_float(row[8])
                    m_lim = _to_int(row[9])
                    s_prev = _to_int(row[10])
                    s_bal = _to_int(row[14])
                    sm_ratio = round((s_bal / m_bal) * 100.0, 2) if m_bal > 0 else 0.0
                    out_map[sym] = {
                        "symbol": sym,
                        "name": name,
                        "market": "TPEX",
                        "margin_prev_lots": m_prev,
                        "margin_bal_lots": m_bal,
                        "margin_chg_lots": m_bal - m_prev,
                        "margin_limit_lots": m_lim,
                        "margin_usage_pct": usage,
                        "short_bal_lots": s_bal,
                        "short_chg_lots": s_bal - s_prev,
                        "short_margin_ratio_pct": sm_ratio,
                        "sbl_short_bal_lots": 0,
                        "sbl_short_chg_lots": 0,
                    }
        except Exception as exc:
            print(f"      [WARN] TPEX margin/balance failed for {slash_date}: {exc}")

        return list(out_map.values())

    def fetch_latest_tdcc_weekly(self) -> tuple[str, list[dict[str, Any]]]:
        """Download official free TDCC OpenData weekly shareholding distribution CSV (all TW stocks)."""
        resp = self.session.get("https://opendata.tdcc.com.tw/getOD.ashx?id=1-5", timeout=45)
        resp.raise_for_status()
        text = resp.content.decode("utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(text))
        next(reader, None)  # header

        week_date = ""
        agg: dict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "total_holders": 0,
                "whale_400_pct": 0.0,
                "whale_400_holders": 0,
                "whale_1000_pct": 0.0,
                "whale_1000_holders": 0,
                "retail_under50_pct": 0.0,
            }
        )

        for cols in reader:
            if len(cols) < 6:
                continue
            dt_raw = cols[0].strip()
            if not week_date and len(dt_raw) == 8 and dt_raw.isdigit():
                week_date = f"{dt_raw[:4]}-{dt_raw[4:6]}-{dt_raw[6:8]}"
            sym = cols[1].strip()
            level = _to_int(cols[2])
            holders = _to_int(cols[3])
            pct = _to_float(cols[5])

            item = agg[sym]
            if level == 17:  # 合計
                item["total_holders"] = holders
            elif 1 <= level <= 5:  # 1股 ~ 50張 (散戶區間)
                item["retail_under50_pct"] = round(item["retail_under50_pct"] + pct, 2)
            elif 12 <= level <= 15:  # 400張以上
                item["whale_400_pct"] = round(item["whale_400_pct"] + pct, 2)
                item["whale_400_holders"] += holders
                if level == 15:  # 1,000張以上
                    item["whale_1000_pct"] = round(pct, 2)
                    item["whale_1000_holders"] = holders

        rows = [{"symbol": sym, **vals} for sym, vals in agg.items()]
        return week_date, rows
