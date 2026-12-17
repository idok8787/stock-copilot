"""Taiwan stock fundamentals collector: Monthly Revenue, Quarterly Financials (FinMind) & Valuation (TWSE BWIBBU)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

import requests


USER_AGENT = "StockPlatformPersonalResearch/0.3 (non-commercial personal study)"
YI = 100_000_000


def _to_float(val: Any) -> float | None:
    s = str(val or "").replace(",", "").strip()
    if not s or s in {"-", "--", "N/A"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _fetch_monthly_revenue(symbol: str, start_date: str) -> dict[str, Any]:
    resp = requests.get(
        "https://api.finmindtrade.com/api/v4/data",
        params={"dataset": "TaiwanStockMonthRevenue", "data_id": symbol, "start_date": start_date},
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    resp.raise_for_status()
    rows = resp.json().get("data") or []
    if not rows:
        return {"available": False, "months": []}

    # Index by (year, month) for exact MoM & YoY
    by_ym: dict[tuple[int, int], int] = {}
    ordered: list[tuple[int, int, int]] = []
    for r in rows:
        y, m = int(r["revenue_year"]), int(r["revenue_month"])
        rev = int(r["revenue"])
        by_ym[(y, m)] = rev
        ordered.append((y, m, rev))
    ordered.sort(key=lambda x: (x[0], x[1]))

    series: list[dict[str, Any]] = []
    for y, m, rev in ordered[-12:]:
        prev_y, prev_m = (y - 1, 12) if m == 1 else (y, m - 1)
        prev_rev = by_ym.get((prev_y, prev_m))
        yoy_rev = by_ym.get((y - 1, m))
        mom = round(((rev - prev_rev) / prev_rev) * 100.0, 2) if prev_rev else None
        yoy = round(((rev - yoy_rev) / yoy_rev) * 100.0, 2) if yoy_rev else None
        series.append(
            {
                "ym": f"{y}-{m:02d}",
                "revenue_yi": round(rev / YI, 2),
                "mom_pct": mom,
                "yoy_pct": yoy,
            }
        )

    latest = series[-1]
    yoy_streak = 0
    for item in reversed(series):
        if item["yoy_pct"] is not None and item["yoy_pct"] > 0:
            yoy_streak += 1
        else:
            break

    # 3-month rolling YoY
    recent3 = ordered[-3:]
    sum_curr3 = sum(x[2] for x in recent3)
    sum_prev3 = sum(by_ym.get((x[0] - 1, x[1]), 0) for x in recent3)
    rolling3_yoy = round(((sum_curr3 - sum_prev3) / sum_prev3) * 100.0, 2) if sum_prev3 > 0 else None
    max12 = max(x["revenue_yi"] for x in series)
    is_12m_high = latest["revenue_yi"] >= max12 * 0.999

    return {
        "available": True,
        "latest": latest,
        "rolling_3m_yoy_pct": rolling3_yoy,
        "yoy_growth_streak_months": yoy_streak,
        "is_12m_high": is_12m_high,
        "months": series,
    }


def _fetch_quarterly_financials(symbol: str, start_date: str) -> dict[str, Any]:
    resp = requests.get(
        "https://api.finmindtrade.com/api/v4/data",
        params={"dataset": "TaiwanStockFinancialStatements", "data_id": symbol, "start_date": start_date},
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    resp.raise_for_status()
    rows = resp.json().get("data") or []
    if not rows:
        return {"available": False, "quarters": []}

    by_date: dict[str, dict[str, float]] = defaultdict(dict)
    for r in rows:
        by_date[str(r["date"])][str(r["type"])] = float(r["value"])

    quarters: list[dict[str, Any]] = []
    for dt in sorted(by_date.keys())[-6:]:
        d = by_date[dt]
        rev = d.get("Revenue", 0.0)
        gp = d.get("GrossProfit", 0.0)
        oi = d.get("OperatingIncome", 0.0)
        ni = d.get("IncomeAfterTaxes", 0.0)
        eps = d.get("EPS")
        gm = round((gp / rev) * 100.0, 2) if rev else None
        om = round((oi / rev) * 100.0, 2) if rev else None
        nm = round((ni / rev) * 100.0, 2) if rev else None
        quarters.append(
            {
                "quarter_end": dt,
                "revenue_yi": round(rev / YI, 2),
                "gross_margin_pct": gm,
                "op_margin_pct": om,
                "net_margin_pct": nm,
                "eps": round(eps, 2) if eps is not None else None,
            }
        )

    latest_q = quarters[-1]
    prev_q = quarters[-2] if len(quarters) >= 2 else None
    margin_trend = "資料不足"
    if prev_q and all(
        latest_q[k] is not None and prev_q[k] is not None
        for k in ("gross_margin_pct", "op_margin_pct", "net_margin_pct")
    ):
        ups = sum(
            1
            for k in ("gross_margin_pct", "op_margin_pct", "net_margin_pct")
            if latest_q[k] > prev_q[k]
        )
        downs = sum(
            1
            for k in ("gross_margin_pct", "op_margin_pct", "net_margin_pct")
            if latest_q[k] < prev_q[k]
        )
        if ups == 3:
            margin_trend = "三率三升（毛利/營益/淨利率同步季增）"
        elif downs == 3:
            margin_trend = "三率三降（獲利率同步季減）"
        elif ups >= 2:
            margin_trend = "獲利率整體改善"
        else:
            margin_trend = "獲利率表現分化"

    last4_eps = [q["eps"] for q in quarters[-4:] if q["eps"] is not None]
    ttm_eps = round(sum(last4_eps), 2) if len(last4_eps) == 4 else None

    return {
        "available": True,
        "latest": latest_q,
        "margin_trend": margin_trend,
        "ttm_eps": ttm_eps,
        "quarters": quarters,
    }


def _fetch_twse_valuation(symbol: str, ref_date: str | None = None) -> dict[str, Any]:
    """Fetch official TWSE PE / PB / Dividend Yield from BWIBBU_d (scans back up to 7 days if holiday)."""
    base_day = date.fromisoformat(ref_date) if ref_date else date.today()
    for offset in range(8):
        cand = base_day - timedelta(days=offset)
        if cand.weekday() >= 5:
            continue
        ymd = cand.strftime("%Y%m%d")
        try:
            resp = requests.get(
                f"https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?date={ymd}&selectType=ALL&response=json",
                headers={"User-Agent": USER_AGENT},
                timeout=15,
            )
            data = resp.json()
            if data.get("stat") != "OK" or not data.get("data"):
                continue
            for row in data["data"]:
                if str(row[0]).strip() == symbol:
                    return {
                        "available": True,
                        "source": "TWSE_BWIBBU",
                        "as_of_date": cand.strftime("%Y-%m-%d"),
                        "stock_name": str(row[1]).strip(),
                        "dividend_yield_pct": _to_float(row[3]),
                        "pe_ratio": _to_float(row[5]),
                        "pb_ratio": _to_float(row[6]),
                        "financial_quarter": str(row[7]).strip(),
                    }
            # Valid trading day found, but symbol not listed on TWSE (likely TPEX OTC)
            break
        except Exception:
            continue
    return {"available": False, "source": "not_found_twse"}


def fetch_tw_fundamentals(symbol: str, latest_close: float | None = None, as_of_date: str | None = None) -> dict[str, Any]:
    """Aggregate monthly revenue, quarterly financials, and valuation for a Taiwan stock."""
    clean_sym = symbol.strip().upper().replace(".TW", "").replace(".TWO", "")
    start_rev = (date.today() - timedelta(days=760)).strftime("%Y-%m-%d")
    start_fs = (date.today() - timedelta(days=760)).strftime("%Y-%m-%d")

    monthly_rev = _fetch_monthly_revenue(clean_sym, start_date=start_rev)
    quarterly_fs = _fetch_quarterly_financials(clean_sym, start_date=start_fs)
    valuation = _fetch_twse_valuation(clean_sym, ref_date=as_of_date)

    # Supplement implied TTM PE when OTC or verifying TWSE
    ttm_eps = quarterly_fs.get("ttm_eps")
    if latest_close and ttm_eps and ttm_eps > 0:
        valuation["ttm_eps"] = ttm_eps
        valuation["implied_ttm_pe"] = round(latest_close / ttm_eps, 2)
        if not valuation.get("available"):
            valuation["available"] = True
            valuation["pe_ratio"] = valuation["implied_ttm_pe"]
            valuation["source"] = "FinMind_TTM_EPS"

    # Deterministic Fundamental Score (0-100)
    score = 50
    r3 = monthly_rev.get("rolling_3m_yoy_pct")
    if r3 is not None:
        if r3 >= 25:
            score += 20
        elif r3 >= 10:
            score += 12
        elif r3 > 0:
            score += 5
        elif r3 <= -15:
            score -= 18
        else:
            score -= 8
    mt = quarterly_fs.get("margin_trend", "")
    if "三率三升" in mt:
        score += 15
    elif "改善" in mt:
        score += 8
    elif "三率三降" in mt:
        score -= 15
    if monthly_rev.get("is_12m_high"):
        score += 8
    score = max(0, min(100, score))
    light = "green" if score >= 68 else "yellow" if score >= 45 else "red"

    return {
        "symbol": clean_sym,
        "monthly_revenue": monthly_rev,
        "quarterly_financials": quarterly_fs,
        "valuation": valuation,
        "score": {"fundamental_score": score, "traffic_light": light},
    }
