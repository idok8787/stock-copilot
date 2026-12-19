"""0-Token deterministic candidate stock screener bridging Gooaye themes -> Taiwan market chips."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from stock_platform.analytics.tw_money_flow import _compute_streak, _to_yi, load_tw_themes
from stock_platform.collectors.tw_deep_chips import TwDeepChipsStore

TICKER_4D_RE = re.compile(r"(?<!\d)([1-9]\d{3})(?!\d)")


def _extract_tickers_from_texts(texts: list[str], valid_symbols: set[str]) -> set[str]:
    found: set[str] = set()
    for text in texts:
        for m in TICKER_4D_RE.findall(text or ""):
            if m in valid_symbols:
                found.add(m)
    return found


def _fallback_match_themes(analysis: dict[str, Any], themes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Lightweight keyword fallback when Turn 1 didn't emit explicit `matched_themes`."""
    haystack_parts: list[str] = [str(analysis.get("executive_summary") or "")]
    haystack_parts.extend(str(h) for h in analysis.get("highlights") or [])
    for s in analysis.get("stock_analyses") or []:
        haystack_parts.append(f"{s.get('name', '')} {s.get('thesis', '')}")
    haystack = " ".join(haystack_parts).lower()

    matched: list[dict[str, Any]] = []
    for t in themes:
        name = str(t["name"])
        tokens = [tok.strip().lower() for tok in re.split(r"[/／\s]+", name) if len(tok.strip()) >= 2]
        if any(tok in haystack for tok in tokens):
            matched.append(
                {
                    "theme_name": name,
                    "stance": "mention_only",
                    "reason": "由既有摘要關鍵字自動對齊板塊",
                    "section_ref": "S1",
                    "paragraph_ref": "P01",
                }
            )
    return matched[:6]


def screen_gooaye_candidates(
    analysis: dict[str, Any],
    *,
    db_path: Path,
    themes_path: Path,
    lookback_days: int = 5,
    top_per_theme: int = 4,
    max_candidates: int = 16,
) -> dict[str, Any]:
    """Screen Taiwan stocks in Gooaye-matched themes using real SQLite institutional/margin/TDCC data."""
    themes = load_tw_themes(themes_path)
    theme_map: dict[str, dict[str, Any]] = {str(t["name"]): t for t in themes}
    all_theme_symbols: set[str] = {str(sym) for t in themes for sym in t.get("symbols", [])}

    raw_matched = [
        mt for mt in (analysis.get("matched_themes") or [])
        if isinstance(mt, dict) and str(mt.get("theme_name") or "") in theme_map
    ]
    if not raw_matched:
        raw_matched = _fallback_match_themes(analysis, themes)

    # Extract direct mentions (Turn 1) & community-decoded tickers (Turn 2)
    direct_symbols: set[str] = set()
    for item in analysis.get("stock_analyses") or []:
        if item.get("origin") == "direct_mention" and item.get("market") == "TW":
            tk = str(item.get("ticker") or "").strip()
            if TICKER_4D_RE.fullmatch(tk):
                direct_symbols.add(tk)

    cd = analysis.get("community_diff") or {}
    community_texts = list(cd.get("community_additions") or []) + list(cd.get("agreements") or [])
    community_symbols = _extract_tickers_from_texts(community_texts, all_theme_symbols)

    # Collect candidate universe from matched themes + direct mentions + community decoded
    symbol_to_themes: dict[str, list[dict[str, Any]]] = {}
    for mt in raw_matched:
        tname = str(mt["theme_name"])
        for sym in theme_map[tname].get("symbols", []):
            symbol_to_themes.setdefault(str(sym), []).append(mt)

    for sym in direct_symbols | community_symbols:
        symbol_to_themes.setdefault(sym, [])

    if not symbol_to_themes or not db_path.exists():
        return {
            "latest_trade_date": None,
            "matched_themes": raw_matched,
            "direct_mention_symbols": sorted(direct_symbols),
            "community_decoded_symbols": sorted(community_symbols),
            "candidates": [],
        }

    deep_store = TwDeepChipsStore(db_path=db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        date_rows = conn.execute(
            "SELECT trade_date FROM tw_market_daily ORDER BY trade_date DESC LIMIT ?",
            (lookback_days,),
        ).fetchall()
        dates = [str(r["trade_date"]) for r in reversed(date_rows)]  # oldest -> newest
        latest_date = dates[-1] if dates else None
        if not dates:
            return {
                "latest_trade_date": None,
                "matched_themes": raw_matched,
                "direct_mention_symbols": sorted(direct_symbols),
                "community_decoded_symbols": sorted(community_symbols),
                "candidates": [],
            }

        universe = sorted(symbol_to_themes.keys())
        placeholders_d = ",".join("?" for _ in dates)
        placeholders_s = ",".join("?" for _ in universe)
        rows = conn.execute(
            f"""
            SELECT trade_date, symbol, name, market, close_price, pct_change,
                   turnover_ntd, foreign_net_ntd, trust_net_ntd, dealer_net_ntd, total_net_ntd
            FROM tw_inst_stock_daily
            WHERE trade_date IN ({placeholders_d})
              AND symbol IN ({placeholders_s})
            ORDER BY trade_date ASC
            """,
            [*dates, *universe],
        ).fetchall()
    finally:
        conn.close()

    by_symbol: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        by_symbol.setdefault(str(r["symbol"]), []).append(r)

    scored_rows: dict[str, dict[str, Any]] = {}
    for sym, sym_rows in by_symbol.items():
        latest = sym_rows[-1]
        foreign_series = [int(r["foreign_net_ntd"]) for r in sym_rows]
        trust_series = [int(r["trust_net_ntd"]) for r in sym_rows]
        total_series = [int(r["total_net_ntd"]) for r in sym_rows]

        foreign_5d_yi = round(_to_yi(sum(foreign_series)), 2)
        trust_5d_yi = round(_to_yi(sum(trust_series)), 2)
        total_5d_yi = round(_to_yi(sum(total_series)), 2)
        f_streak = _compute_streak(foreign_series)
        t_streak = _compute_streak(trust_series)
        both_buy = foreign_5d_yi > 0 and trust_5d_yi > 0

        # Enrich with margin / TDCC whale data (optional, 0-token)
        margin_chg_lots = None
        margin_usage_pct = None
        whale_1000_pct = None
        whale_1000_chg_pp = None
        try:
            dc = deep_store.get_stock_deep_chips(sym, days=3)
            m_latest = (dc.get("margin_latest") or {}) if isinstance(dc, dict) else {}
            if m_latest:
                margin_chg_lots = m_latest.get("margin_chg_lots")
                margin_usage_pct = m_latest.get("margin_usage_pct")
            tdcc_latest = (dc.get("tdcc_latest") or {}) if isinstance(dc, dict) else {}
            if tdcc_latest:
                whale_1000_pct = tdcc_latest.get("whale_1000_pct")
                whale_1000_chg_pp = tdcc_latest.get("whale_1000_chg_pp")
        except Exception:
            pass

        matched_for_sym = symbol_to_themes.get(sym) or []
        primary_theme = str(matched_for_sym[0]["theme_name"]) if matched_for_sym else "直接提及/社群解碼"
        primary_stance = str(matched_for_sym[0].get("stance") or "mention_only") if matched_for_sym else "mention_only"
        section_ref = str(matched_for_sym[0].get("section_ref") or "S1") if matched_for_sym else "S1"
        paragraph_ref = str(matched_for_sym[0].get("paragraph_ref") or "P01") if matched_for_sym else "P01"

        is_direct = sym in direct_symbols
        is_comm = sym in community_symbols

        # Deterministic composite score favoring real institutional inflow + narrative match
        score = 0.0
        score += max(-15.0, min(25.0, total_5d_yi * 1.2))
        if both_buy:
            score += 12.0
        if f_streak >= 2:
            score += 5.0
        if t_streak >= 2:
            score += 6.0
        if whale_1000_chg_pp is not None and whale_1000_chg_pp > 0:
            score += min(8.0, whale_1000_chg_pp * 4.0)
        if is_direct:
            score += 20.0
        if is_comm:
            score += 12.0
        if primary_stance in ("bullish", "cautious_bullish"):
            score += 6.0

        scored_rows[sym] = {
            "symbol": sym,
            "name": str(latest["name"]),
            "market": str(latest["market"]),
            "theme": primary_theme,
            "all_themes": [str(mt["theme_name"]) for mt in matched_for_sym],
            "theme_stance": primary_stance,
            "section_ref": section_ref,
            "paragraph_ref": paragraph_ref,
            "is_direct_mention": is_direct,
            "is_community_decoded": is_comm,
            "latest_date": str(latest["trade_date"]),
            "close_price": latest["close_price"],
            "pct_change": latest["pct_change"],
            "foreign_5d_yi": foreign_5d_yi,
            "trust_5d_yi": trust_5d_yi,
            "total_5d_yi": total_5d_yi,
            "foreign_streak": f_streak,
            "trust_streak": t_streak,
            "both_buy": both_buy,
            "margin_chg_lots": margin_chg_lots,
            "margin_usage_pct": margin_usage_pct,
            "whale_1000_pct": whale_1000_pct,
            "whale_1000_chg_pp": whale_1000_chg_pp,
            "chip_score": round(score, 1),
        }

    # Pick top N per matched theme + always include direct/community hits
    selected: dict[str, dict[str, Any]] = {}
    for sym in direct_symbols | community_symbols:
        if sym in scored_rows:
            selected[sym] = scored_rows[sym]

    for mt in raw_matched:
        tname = str(mt["theme_name"])
        in_theme = [
            row for row in scored_rows.values()
            if tname in row["all_themes"]
        ]
        in_theme.sort(key=lambda r: r["chip_score"], reverse=True)
        for row in in_theme[:top_per_theme]:
            selected.setdefault(row["symbol"], row)

    ranked = sorted(selected.values(), key=lambda r: r["chip_score"], reverse=True)[:max_candidates]
    return {
        "latest_trade_date": latest_date,
        "lookback_days": len(dates),
        "matched_themes": raw_matched,
        "direct_mention_symbols": sorted(direct_symbols),
        "community_decoded_symbols": sorted(community_symbols),
        "candidates": ranked,
    }
