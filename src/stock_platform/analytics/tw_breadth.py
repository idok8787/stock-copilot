"""Phase 2.5 Deterministic Market Breadth Engine (ADL, Limit Up/Down, % Stocks Above 5MA / 20MA / 60MA)."""

from __future__ import annotations

from collections import defaultdict
from statistics import mean
from typing import Any

from stock_platform.storage.tw_flow_db import TwFlowStore


def compute_market_breadth(store: TwFlowStore, max_days: int = 65) -> dict[str, Any]:
    """Compute Taiwan full-market (TWSE + TPEX) breadth using already stored daily stock closes."""
    days = store.get_recent_market_days(limit=max_days)
    if not days:
        return {"available": False, "history": [], "signals": []}

    dates = [d["trade_date"] for d in days]
    rows = store.get_stock_insts_for_dates(dates)

    # Filter to regular common stocks (exclude 00xxx ETFs / warrants for pure stock breadth)
    by_sym: dict[str, list[tuple[str, float, float | None]]] = defaultdict(list)
    by_date_pcts: dict[str, list[float]] = defaultdict(list)

    for r in rows:
        sym = str(r["symbol"])
        if sym.startswith("00") or len(sym) > 5 or r["close_price"] is None:
            continue
        dt = str(r["trade_date"])
        px = float(r["close_price"])
        pct = r["pct_change"]
        by_sym[sym].append((dt, px, pct))
        if pct is not None:
            by_date_pcts[dt].append(float(pct))

    # Precompute above-MA flags per date for each stock
    above_ma5_cnt: dict[str, int] = defaultdict(int)
    valid_ma5_cnt: dict[str, int] = defaultdict(int)
    above_ma20_cnt: dict[str, int] = defaultdict(int)
    valid_ma20_cnt: dict[str, int] = defaultdict(int)
    above_ma60_cnt: dict[str, int] = defaultdict(int)
    valid_ma60_cnt: dict[str, int] = defaultdict(int)

    for sym, series in by_sym.items():
        series.sort(key=lambda x: x[0])
        closes = [x[1] for x in series]
        for i, (dt, px, _) in enumerate(series):
            if i + 1 >= 5:
                valid_ma5_cnt[dt] += 1
                if px >= mean(closes[i - 4 : i + 1]):
                    above_ma5_cnt[dt] += 1
            if i + 1 >= 20:
                valid_ma20_cnt[dt] += 1
                if px >= mean(closes[i - 19 : i + 1]):
                    above_ma20_cnt[dt] += 1
            if i + 1 >= 60:
                valid_ma60_cnt[dt] += 1
                if px >= mean(closes[i - 59 : i + 1]):
                    above_ma60_cnt[dt] += 1

    history: list[dict[str, Any]] = []
    adl = 0
    for d in days:
        dt = d["trade_date"]
        pcts = by_date_pcts.get(dt, [])
        adv = sum(1 for p in pcts if p > 0)
        dec = sum(1 for p in pcts if p < 0)
        flat = sum(1 for p in pcts if p == 0)
        limit_up = sum(1 for p in pcts if p >= 9.5)
        limit_down = sum(1 for p in pcts if p <= -9.5)
        adl += adv - dec

        pct_ma5 = round((above_ma5_cnt[dt] / valid_ma5_cnt[dt]) * 100.0, 1) if valid_ma5_cnt[dt] > 100 else None
        pct_ma20 = round((above_ma20_cnt[dt] / valid_ma20_cnt[dt]) * 100.0, 1) if valid_ma20_cnt[dt] > 100 else None
        pct_ma60 = round((above_ma60_cnt[dt] / valid_ma60_cnt[dt]) * 100.0, 1) if valid_ma60_cnt[dt] > 100 else None

        history.append(
            {
                "trade_date": dt,
                "taiex_pct": d["taiex_pct"],
                "total_stocks": len(pcts),
                "advancers": adv,
                "decliners": dec,
                "unchanged": flat,
                "adv_pct": round((adv / len(pcts)) * 100.0, 1) if pcts else 0.0,
                "limit_up": limit_up,
                "limit_down": limit_down,
                "adl": adl,
                "above_ma5_pct": pct_ma5,
                "above_ma20_pct": pct_ma20,
                "above_ma60_pct": pct_ma60,
            }
        )

    latest = history[-1]
    signals: list[str] = []
    if latest["limit_down"] >= 30:
        signals.append(f"市場恐慌蔓延：全市場（上市＋上櫃）跌停家數達 {latest['limit_down']} 家（漲停 {latest['limit_up']} 家）。")
    elif latest["limit_up"] >= 40:
        signals.append(f"多頭買氣火熱：全市場漲停家數達 {latest['limit_up']} 家（跌停 {latest['limit_down']} 家）。")

    if latest["above_ma20_pct"] is not None:
        m20 = latest["above_ma20_pct"]
        if m20 <= 20.0:
            signals.append(f"市場廣度落入冰點：全市場僅 {m20}% 個股站上月線 (20MA)，留意短線超跌反彈契機。")
        elif m20 >= 78.0:
            signals.append(f"市場廣度過熱：全市場高達 {m20}% 個股站上月線 (20MA)，留意短線追高風險。")
        else:
            signals.append(f"市場廣度（站上月線 20MA 比例）：{m20}%（站上 5MA：{latest['above_ma5_pct']}%）。")
    elif latest["above_ma5_pct"] is not None:
        signals.append(f"市場短線廣度：全市場 {latest['above_ma5_pct']}% 個股站上 5MA（累積滿 20 個交易日後自動開啟 20MA 廣度）。")

    # Detect "拉積盤" divergence (TAIEX up > 0.5% while decliners > advancers)
    if latest["taiex_pct"] >= 0.5 and latest["decliners"] > latest["advancers"] * 1.2:
        signals.append(
            f"偵測到『拉積盤／權值撐盤』背離：大盤上漲 +{latest['taiex_pct']}%，但下跌家數（{latest['decliners']}）明顯多於上漲家數（{latest['advancers']}）。"
        )

    return {
        "available": True,
        "stored_days": len(days),
        "latest": latest,
        "history": history[-15:],
        "signals": signals,
    }
