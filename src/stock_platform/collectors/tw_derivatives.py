"""Phase 2.5 Collector: TAIFEX Futures & Options Positioning (Foreign TX OI, Retail MTX Ratio, P/C Ratio)."""

from __future__ import annotations

import csv
import io
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests


USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

DERIV_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS tw_derivatives_daily (
    trade_date TEXT PRIMARY KEY,
    foreign_tx_net_oi INTEGER NOT NULL DEFAULT 0,
    trust_tx_net_oi INTEGER NOT NULL DEFAULT 0,
    dealer_tx_net_oi INTEGER NOT NULL DEFAULT 0,
    inst_mtx_net_oi INTEGER NOT NULL DEFAULT 0,
    mtx_total_oi INTEGER NOT NULL DEFAULT 0,
    retail_mtx_net_oi INTEGER NOT NULL DEFAULT 0,
    retail_mtx_ratio_pct REAL NOT NULL DEFAULT 0.0,
    pc_vol_ratio_pct REAL,
    pc_oi_ratio_pct REAL,
    fetched_at TEXT NOT NULL
);
"""


def _to_float(val: Any) -> float | None:
    s = str(val or "").replace(",", "").strip()
    if not s or s in {"-", "--"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


class TwDerivativesStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(DERIV_SCHEMA_SQL)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def upsert_rows(self, rows: list[dict[str, Any]]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO tw_derivatives_daily (
                    trade_date, foreign_tx_net_oi, trust_tx_net_oi, dealer_tx_net_oi,
                    inst_mtx_net_oi, mtx_total_oi, retail_mtx_net_oi, retail_mtx_ratio_pct,
                    pc_vol_ratio_pct, pc_oi_ratio_pct, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(trade_date) DO UPDATE SET
                    foreign_tx_net_oi = excluded.foreign_tx_net_oi,
                    trust_tx_net_oi = excluded.trust_tx_net_oi,
                    dealer_tx_net_oi = excluded.dealer_tx_net_oi,
                    inst_mtx_net_oi = excluded.inst_mtx_net_oi,
                    mtx_total_oi = excluded.mtx_total_oi,
                    retail_mtx_net_oi = excluded.retail_mtx_net_oi,
                    retail_mtx_ratio_pct = excluded.retail_mtx_ratio_pct,
                    pc_vol_ratio_pct = excluded.pc_vol_ratio_pct,
                    pc_oi_ratio_pct = excluded.pc_oi_ratio_pct,
                    fetched_at = excluded.fetched_at
                """,
                [
                    (
                        r["trade_date"],
                        r["foreign_tx_net_oi"],
                        r["trust_tx_net_oi"],
                        r["dealer_tx_net_oi"],
                        r["inst_mtx_net_oi"],
                        r["mtx_total_oi"],
                        r["retail_mtx_net_oi"],
                        r["retail_mtx_ratio_pct"],
                        r.get("pc_vol_ratio_pct"),
                        r.get("pc_oi_ratio_pct"),
                        now,
                    )
                    for r in rows
                ],
            )

    def get_recent(self, limit: int = 15) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tw_derivatives_daily ORDER BY trade_date DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]


def sync_derivatives(store: TwDerivativesStore, start_day: date, end_day: date) -> list[dict[str, Any]]:
    """Fetch TX/MTX institutional OI, MTX total OI (FinMind) & Put/Call ratio (TAIFEX official CSV)."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    start_iso = start_day.strftime("%Y-%m-%d")

    # 1. TX (Large TAIEX Futures) Institutional OI
    tx_resp = session.get(
        "https://api.finmindtrade.com/api/v4/data",
        params={"dataset": "TaiwanFuturesInstitutionalInvestors", "data_id": "TX", "start_date": start_iso},
        timeout=20,
    ).json()
    tx_by_date: dict[str, dict[str, int]] = defaultdict(lambda: {"foreign": 0, "trust": 0, "dealer": 0})
    for r in tx_resp.get("data") or []:
        dt = str(r["date"])
        net_oi = int(r.get("long_open_interest_balance_volume", 0)) - int(r.get("short_open_interest_balance_volume", 0))
        inv = str(r.get("institutional_investors", ""))
        if "外資" in inv:
            tx_by_date[dt]["foreign"] = net_oi
        elif "投信" in inv:
            tx_by_date[dt]["trust"] = net_oi
        elif "自營商" in inv:
            tx_by_date[dt]["dealer"] = net_oi

    # 2. MTX (Mini TAIEX Futures) Institutional OI -> Retail MTX = -sum(all 3 insts)
    mtx_inst_resp = session.get(
        "https://api.finmindtrade.com/api/v4/data",
        params={"dataset": "TaiwanFuturesInstitutionalInvestors", "data_id": "MTX", "start_date": start_iso},
        timeout=20,
    ).json()
    mtx_inst_by_date: dict[str, int] = defaultdict(int)
    for r in mtx_inst_resp.get("data") or []:
        dt = str(r["date"])
        net_oi = int(r.get("long_open_interest_balance_volume", 0)) - int(r.get("short_open_interest_balance_volume", 0))
        mtx_inst_by_date[dt] += net_oi

    # 3. MTX Total Market Open Interest (position session, outright contracts only — no calendar spreads '/')
    mtx_daily_resp = session.get(
        "https://api.finmindtrade.com/api/v4/data",
        params={"dataset": "TaiwanFuturesDaily", "data_id": "MTX", "start_date": start_iso},
        timeout=20,
    ).json()
    mtx_oi_by_date: dict[str, int] = defaultdict(int)
    for r in mtx_daily_resp.get("data") or []:
        if r.get("trading_session") != "position":
            continue
        if "/" in str(r.get("contract_date", "")):
            continue
        mtx_oi_by_date[str(r["date"])] += int(r.get("open_interest") or 0)

    # 4. TAIFEX Official Put/Call Ratio CSV
    pc_by_date: dict[str, tuple[float | None, float | None]] = {}
    try:
        pc_resp = session.post(
            "https://www.taifex.com.tw/cht/3/pcRatioDown",
            data={
                "queryStartDate": start_day.strftime("%Y/%m/%d"),
                "queryEndDate": end_day.strftime("%Y/%m/%d"),
            },
            timeout=20,
        )
        if pc_resp.status_code == 200 and "," in pc_resp.text:
            text = pc_resp.content.decode("cp950", errors="replace")
            reader = csv.reader(io.StringIO(text))
            next(reader, None)  # header
            for cols in reader:
                if len(cols) < 7 or "/" not in cols[0]:
                    continue
                parts = cols[0].strip().split("/")
                if len(parts) != 3:
                    continue
                iso_dt = f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
                pc_by_date[iso_dt] = (_to_float(cols[3]), _to_float(cols[6]))
    except Exception as exc:
        print(f"      [WARN] TAIFEX pcRatioDown failed: {exc}")

    all_dates = sorted(set(tx_by_date.keys()) | set(mtx_inst_by_date.keys()) | set(pc_by_date.keys()))
    rows: list[dict[str, Any]] = []
    for dt in all_dates:
        tx = tx_by_date.get(dt, {"foreign": 0, "trust": 0, "dealer": 0})
        inst_mtx = mtx_inst_by_date.get(dt, 0)
        total_mtx_oi = mtx_oi_by_date.get(dt, 0)
        retail_mtx = -inst_mtx
        retail_ratio = round((retail_mtx / total_mtx_oi) * 100.0, 2) if total_mtx_oi > 0 else 0.0
        pc_vol, pc_oi = pc_by_date.get(dt, (None, None))
        rows.append(
            {
                "trade_date": dt,
                "foreign_tx_net_oi": tx["foreign"],
                "trust_tx_net_oi": tx["trust"],
                "dealer_tx_net_oi": tx["dealer"],
                "inst_mtx_net_oi": inst_mtx,
                "mtx_total_oi": total_mtx_oi,
                "retail_mtx_net_oi": retail_mtx,
                "retail_mtx_ratio_pct": retail_ratio,
                "pc_vol_ratio_pct": pc_vol,
                "pc_oi_ratio_pct": pc_oi,
            }
        )
    if rows:
        store.upsert_rows(rows)
    return rows


def analyze_derivatives(store: TwDerivativesStore, limit: int = 12) -> dict[str, Any]:
    hist = store.get_recent(limit=limit)
    if not hist:
        return {"available": False, "history": [], "signals": []}

    # Enrich with day-over-day delta
    enriched: list[dict[str, Any]] = []
    for i, r in enumerate(hist):
        prev = hist[i - 1] if i > 0 else None
        f_chg = r["foreign_tx_net_oi"] - prev["foreign_tx_net_oi"] if prev else 0
        r_chg = r["retail_mtx_net_oi"] - prev["retail_mtx_net_oi"] if prev else 0
        enriched.append(
            {
                **r,
                "foreign_tx_oi_change": f_chg,
                "retail_mtx_oi_change": r_chg,
            }
        )

    latest = enriched[-1]
    signals: list[str] = []
    if latest["foreign_tx_net_oi"] <= -40000:
        action = "回補空單" if latest["foreign_tx_oi_change"] > 1500 else "持續加空" if latest["foreign_tx_oi_change"] < -1500 else "維持高空單"
        signals.append(
            f"外資台指期淨部位 {latest['foreign_tx_net_oi']:+,d} 口（單日 {latest['foreign_tx_oi_change']:+,d} 口，{action}）。"
        )
    if latest["retail_mtx_ratio_pct"] >= 15.0:
        signals.append(
            f"散戶小台多空比達 +{latest['retail_mtx_ratio_pct']:.2f}%（淨多單 {latest['retail_mtx_net_oi']:+,d} 口），散戶積極抄底偏多，反向指標偏警戒。"
        )
    elif latest["retail_mtx_ratio_pct"] <= -15.0:
        signals.append(
            f"散戶小台多空比達 {latest['retail_mtx_ratio_pct']:.2f}%（淨空單 {latest['retail_mtx_net_oi']:+,d} 口），散戶偏空恐慌，反向指標有利醞釀反彈。"
        )
    if latest.get("pc_oi_ratio_pct") is not None:
        pc = latest["pc_oi_ratio_pct"]
        mood = "空方氣氛濃厚（低檔留意支撐）" if pc < 80 else "偏多支撐（莊家 Sell Put 強）" if pc >= 110 else "中性偏保守"
        signals.append(f"選擇權未平倉 P/C Ratio 為 {pc:.2f}%（{mood}）。")

    return {
        "available": True,
        "latest": latest,
        "history": enriched,
        "signals": signals,
    }
