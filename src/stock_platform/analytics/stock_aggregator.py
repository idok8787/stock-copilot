"""5-Dimension Taiwan Stock Research Packet Aggregator (0 LLM tokens).

Combines:
- 3A: Standalone K-line Technical Analysis (kline.py)
- 3B: Fundamentals: Monthly Revenue, Quarterly Financials, Valuation (tw_fundamentals.py)
- 3C-1: Phase 2 Institutional Chips & Fine-Grained Tide Theme status (from SQLite)
- 3C-2: Phase 1 Gooaye Sentiment Mentions & Anchored Quotes (from SQLite)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from stock_platform.analytics.kline import analyze_kline
from stock_platform.analytics.tw_money_flow import analyze_tw_money_flow, load_tw_themes
from stock_platform.collectors.tw_deep_chips import TwDeepChipsStore
from stock_platform.collectors.tw_fundamentals import fetch_tw_fundamentals
from stock_platform.storage.tw_flow_db import TwFlowStore


YI = 100_000_000


def _build_chips_and_tide(
    symbol: str,
    store: TwFlowStore,
    themes_path: Path,
) -> dict[str, Any]:
    days = store.get_recent_market_days(limit=10)
    if not days:
        return {"available": False, "note": "SQLite 尚無 Phase 2 籌碼資料，請先跑 run_tw_money_flow.py"}

    dates = [d["trade_date"] for d in days]
    with store._connect() as conn:
        placeholders = ",".join("?" for _ in dates)
        rows = conn.execute(
            f"""
            SELECT * FROM tw_inst_stock_daily
            WHERE symbol = ? AND trade_date IN ({placeholders})
            ORDER BY trade_date ASC
            """,
            [symbol, *dates],
        ).fetchall()

    if not rows:
        return {"available": False, "note": f"SQLite 近期籌碼資料中查無 {symbol}"}

    hist = [dict(r) for r in rows]
    daily_flows = [
        {
            "trade_date": h["trade_date"],
            "close": h["close_price"],
            "pct": h["pct_change"],
            "foreign_yi": round(h["foreign_net_ntd"] / YI, 2),
            "trust_yi": round(h["trust_net_ntd"] / YI, 2),
            "dealer_yi": round(h["dealer_net_ntd"] / YI, 2),
            "total_yi": round(h["total_net_ntd"] / YI, 2),
        }
        for h in hist
    ]
    last5 = daily_flows[-5:]
    f5 = round(sum(x["foreign_yi"] for x in last5), 2)
    t5 = round(sum(x["trust_yi"] for x in last5), 2)
    tot5 = round(sum(x["total_yi"] for x in last5), 2)

    # Compute consecutive buy/sell streaks
    def streak(key: str) -> int:
        vals = [x[key] for x in daily_flows]
        if not vals or vals[-1] == 0:
            return 0
        sgn = 1 if vals[-1] > 0 else -1
        c = 0
        for v in reversed(vals):
            if (v > 0 and sgn > 0) or (v < 0 and sgn < 0):
                c += 1
            else:
                break
        return c * sgn

    f_streak = streak("foreign_yi")
    t_streak = streak("trust_yi")

    # Find parent themes & their Tide quadrant
    matched_themes: list[dict[str, Any]] = []
    theme_defs = load_tw_themes(themes_path)
    theme_names = [t["name"] for t in theme_defs if symbol in t["symbols"]]
    if theme_names:
        flow_report = analyze_tw_money_flow(store, lookback_days=len(dates), themes_path=themes_path)
        for th in flow_report.get("latest_themes", []):
            if th["name"] in theme_names:
                matched_themes.append(
                    {
                        "name": th["name"],
                        "group": th["group"],
                        "total_yi": th["total_yi"],
                        "cum3_yi": th["cum3_yi"],
                        "tide_code": th["tide_code"],
                        "tide_label": th["tide_label"],
                    }
                )

    # Deterministic Chips Score (0-100)
    score = 50
    if f5 > 0:
        score += 15
    elif f5 < 0:
        score -= 15
    if t5 > 0:
        score += 12
    elif t5 < 0:
        score -= 10
    if f_streak >= 3:
        score += 8
    elif f_streak <= -3:
        score -= 8
    if t_streak >= 3:
        score += 7
    elif t_streak <= -3:
        score -= 7
    if any(m["tide_code"] == "rising_tide" for m in matched_themes):
        score += 8
    elif matched_themes and all(m["tide_code"] == "ebbing" for m in matched_themes):
        score -= 8
    score = max(0, min(100, score))
    light = "green" if score >= 65 else "yellow" if score >= 42 else "red"

    return {
        "available": True,
        "market": hist[-1]["market"],
        "stock_name": hist[-1]["name"],
        "latest_date": daily_flows[-1]["trade_date"],
        "latest_day": daily_flows[-1],
        "cum5_foreign_yi": f5,
        "cum5_trust_yi": t5,
        "cum5_total_yi": tot5,
        "foreign_streak": f_streak,
        "trust_streak": t_streak,
        "themes": matched_themes,
        "daily_flows": daily_flows,
        "score": {"chips_score": score, "traffic_light": light},
    }


def _build_gooaye_sentiment(symbol: str, stock_name: str, store: TwFlowStore) -> dict[str, Any]:
    with store._connect() as conn:
        tbl = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='gooaye_stock_items'"
        ).fetchone()
        if not tbl:
            return {"available": False, "mentions": []}

        rows = conn.execute(
            """
            SELECT episode_number, published_date, name, ticker, origin, stance,
                   thesis, evidence_quote, section_ref, paragraph_ref
            FROM gooaye_stock_items
            WHERE ticker = ? OR ticker = ? OR ticker = ? OR name LIKE ?
            ORDER BY episode_number DESC
            LIMIT 10
            """,
            (symbol, f"{symbol}.TW", f"{symbol}.TWO", f"%{stock_name}%" if stock_name else symbol),
        ).fetchall()

    mentions = [dict(r) for r in rows]
    return {
        "available": len(mentions) > 0,
        "mention_count": len(mentions),
        "mentions": mentions,
    }


def build_stock_research_packet(
    symbol: str,
    *,
    db_path: Path,
    themes_path: Path,
    period: str = "1y",
) -> dict[str, Any]:
    """Assemble all deterministic 3A+3B+3C data for a Taiwan stock before AGY decision synthesis."""
    clean_sym = symbol.strip().upper().replace(".TW", "").replace(".TWO", "")

    # 3A: Standalone K-line technical analysis
    kline = analyze_kline(clean_sym, period=period, interval="1d")
    latest_close = kline["latest"]["close"]
    as_of_date = kline["as_of_date"]

    # 3B: Fundamentals (monthly revenue + quarterly FS + valuation)
    fundamentals = fetch_tw_fundamentals(clean_sym, latest_close=latest_close, as_of_date=as_of_date)

    # 3C: Phase 2 Chips & Tide + Phase 2.5 Deep Chips (Margin/SBL/TDCC Whale) + Phase 1 Gooaye Sentiment
    store = TwFlowStore(db_path=db_path)
    deep_store = TwDeepChipsStore(db_path=db_path)
    chips = _build_chips_and_tide(clean_sym, store=store, themes_path=themes_path)
    chips["deep_chips"] = deep_store.get_stock_deep_chips(clean_sym, days=7)
    stock_name = (
        chips.get("stock_name")
        or fundamentals.get("valuation", {}).get("stock_name")
        or clean_sym
    )
    gooaye = _build_gooaye_sentiment(clean_sym, stock_name=stock_name, store=store)

    return {
        "symbol": clean_sym,
        "stock_name": stock_name,
        "as_of_date": as_of_date,
        "kline": kline,
        "fundamentals": fundamentals,
        "chips_and_tide": chips,
        "gooaye_sentiment": gooaye,
    }
