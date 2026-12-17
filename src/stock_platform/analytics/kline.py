"""Standalone deterministic K-Line Technical Analysis Engine (0 LLM tokens).

Directly callable from external scripts, REST APIs, MCP tools, or Phase 3 Stock Decision pipeline.
Supports Taiwan listed (.TW), OTC (.TWO), and US tickers via Yahoo Finance Chart JSON API.
"""

from __future__ import annotations

import html
import math
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from statistics import mean, pstdev
from typing import Any

import requests


USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


@dataclass(slots=True)
class Candle:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: int


def _fetch_yahoo_chart(yahoo_symbol: str, period: str = "1y", interval: str = "1d") -> dict[str, Any] | None:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol}"
    resp = requests.get(
        url,
        params={"range": period, "interval": interval},
        headers={"User-Agent": USER_AGENT},
        timeout=15,
    )
    if resp.status_code != 200:
        return None
    data = resp.json()
    results = (data.get("chart") or {}).get("result") or []
    if not results:
        return None
    return results[0]


def fetch_ohlcv(symbol: str, period: str = "1y", interval: str = "1d") -> tuple[str, dict[str, Any], list[Candle]]:
    """Fetch OHLCV candles, auto-resolving Taiwan digits to .TW (TWSE) or .TWO (TPEX)."""
    raw = symbol.strip().upper()
    candidates: list[str]
    if raw.endswith(".TW") or raw.endswith(".TWO"):
        candidates = [raw]
    elif raw[0].isdigit():
        candidates = [f"{raw}.TW", f"{raw}.TWO"]
    else:
        candidates = [raw]

    chosen_sym = candidates[0]
    chart_res: dict[str, Any] | None = None
    for cand in candidates:
        res = _fetch_yahoo_chart(cand, period=period, interval=interval)
        if res and res.get("timestamp"):
            chosen_sym = cand
            chart_res = res
            break

    if not chart_res:
        raise ValueError(f"Could not fetch OHLCV data for symbol '{symbol}' (tried {candidates}).")

    timestamps = chart_res.get("timestamp") or []
    quote = ((chart_res.get("indicators") or {}).get("quote") or [{}])[0]
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    vols = quote.get("volume") or []

    candles: list[Candle] = []
    for ts, o, h, l, c, v in zip(timestamps, opens, highs, lows, closes, vols):
        if None in (o, h, l, c):
            continue
        dt_str = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().strftime("%Y-%m-%d")
        candles.append(
            Candle(
                date=dt_str,
                open=round(float(o), 2),
                high=round(float(h), 2),
                low=round(float(l), 2),
                close=round(float(c), 2),
                volume=int(v or 0),
            )
        )

    if len(candles) < 30:
        raise ValueError(f"Insufficient candles ({len(candles)}) for technical analysis of '{symbol}'.")
    return chosen_sym, chart_res.get("meta") or {}, candles


def _sma_series(values: list[float], window: int) -> list[float | None]:
    out: list[float | None] = []
    for i in range(len(values)):
        if i + 1 < window:
            out.append(None)
        else:
            out.append(round(sum(values[i + 1 - window : i + 1]) / window, 2))
    return out


def _ema_series(values: list[float], span: int) -> list[float]:
    k = 2.0 / (span + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _rsi_series(closes: list[float], period: int = 14) -> list[float | None]:
    if len(closes) <= period:
        return [None] * len(closes)
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(0.0, diff))
        losses.append(max(0.0, -diff))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    out: list[float | None] = [None] * period

    def to_rsi(ag: float, al: float) -> float:
        if al == 0:
            return 100.0
        rs = ag / al
        return round(100.0 - (100.0 / (1.0 + rs)), 2)

    out.append(to_rsi(avg_gain, avg_loss))
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out.append(to_rsi(avg_gain, avg_loss))
    return out


def _kd_series(candles: list[Candle], n: int = 9) -> tuple[list[float], list[float]]:
    k_vals: list[float] = []
    d_vals: list[float] = []
    k, d = 50.0, 50.0
    for i, c in enumerate(candles):
        win = candles[max(0, i + 1 - n) : i + 1]
        hi = max(x.high for x in win)
        lo = min(x.low for x in win)
        rsv = 50.0 if hi == lo else ((c.close - lo) / (hi - lo)) * 100.0
        k = (2.0 / 3.0) * k + (1.0 / 3.0) * rsv
        d = (2.0 / 3.0) * d + (1.0 / 3.0) * k
        k_vals.append(round(k, 2))
        d_vals.append(round(d, 2))
    return k_vals, d_vals


def _atr_series(candles: list[Candle], period: int = 14) -> list[float | None]:
    trs: list[float] = []
    for i, c in enumerate(candles):
        if i == 0:
            trs.append(c.high - c.low)
        else:
            prev_c = candles[i - 1].close
            trs.append(max(c.high - c.low, abs(c.high - prev_c), abs(c.low - prev_c)))
    if len(trs) < period:
        return [None] * len(trs)
    atr = sum(trs[:period]) / period
    out: list[float | None] = [None] * (period - 1) + [round(atr, 2)]
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
        out.append(round(atr, 2))
    return out


def _detect_pivots(candles: list[Candle], lookback: int = 90, wing: int = 3) -> tuple[list[float], list[float]]:
    recent = candles[-lookback:]
    pivot_highs: list[float] = []
    pivot_lows: list[float] = []
    for i in range(wing, len(recent) - wing):
        hi = recent[i].high
        lo = recent[i].low
        if all(hi >= recent[j].high for j in range(i - wing, i + wing + 1)):
            pivot_highs.append(hi)
        if all(lo <= recent[j].low for j in range(i - wing, i + wing + 1)):
            pivot_lows.append(lo)
    return pivot_lows, pivot_highs


def _cluster_levels(levels: list[float], tolerance_pct: float = 0.015) -> list[float]:
    if not levels:
        return []
    sorted_lv = sorted(levels)
    clusters: list[list[float]] = [[sorted_lv[0]]]
    for v in sorted_lv[1:]:
        if abs(v - clusters[-1][-1]) / max(clusters[-1][-1], 1.0) <= tolerance_pct:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    return [round(mean(cl), 2) for cl in clusters]


def analyze_kline(symbol: str, period: str = "1y", interval: str = "1d") -> dict[str, Any]:
    """Run complete deterministic K-line technical analysis for a single stock symbol."""
    yahoo_sym, meta, candles = fetch_ohlcv(symbol, period=period, interval=interval)
    closes = [c.close for c in candles]
    vols = [c.volume for c in candles]

    last = candles[-1]
    prev = candles[-2]
    day_change = round(last.close - prev.close, 2)
    day_pct = round((day_change / prev.close) * 100.0, 2) if prev.close else 0.0

    # Moving averages
    ma5_s = _sma_series(closes, 5)
    ma10_s = _sma_series(closes, 10)
    ma20_s = _sma_series(closes, 20)
    ma60_s = _sma_series(closes, 60)
    ma120_s = _sma_series(closes, 120)
    ma240_s = _sma_series(closes, 240)

    ma5, ma10, ma20, ma60, ma120, ma240 = ma5_s[-1], ma10_s[-1], ma20_s[-1], ma60_s[-1], ma120_s[-1], ma240_s[-1]

    if ma5 and ma20 and ma60:
        if last.close > ma5 > ma20 > ma60:
            ma_alignment = "多頭排列（短中長趨勢一致向上）"
        elif last.close < ma5 < ma20 < ma60:
            ma_alignment = "空頭排列（短中長均線反壓）"
        elif ma20 > ma60 and last.close < ma20:
            ma_alignment = "長多短空（中長期偏多、短線回測整理）"
        elif ma20 < ma60 and last.close > ma20:
            ma_alignment = "空頭反彈（站回月線、季線仍反壓）"
        else:
            ma_alignment = "均線糾結震盪（待方向表態）"
    else:
        ma_alignment = "資料天數不足完整排列判定"

    bias_ma20 = round(((last.close - ma20) / ma20) * 100.0, 2) if ma20 else 0.0
    bias_ma60 = round(((last.close - ma60) / ma60) * 100.0, 2) if ma60 else 0.0

    # Momentum indicators
    rsi_s = _rsi_series(closes, 14)
    rsi14 = rsi_s[-1] or 50.0
    k_s, d_s = _kd_series(candles, 9)
    k9, d9, prev_k9, prev_d9 = k_s[-1], d_s[-1], k_s[-2], d_s[-2]
    kd_signal = "中性"
    if prev_k9 <= prev_d9 and k9 > d9:
        kd_signal = "低檔黃金交叉" if k9 < 35 else "黃金交叉"
    elif prev_k9 >= prev_d9 and k9 < d9:
        kd_signal = "高檔死亡交叉" if k9 > 70 else "死亡交叉"
    elif k9 > 80:
        kd_signal = "超買鈍化區"
    elif k9 < 20:
        kd_signal = "超賣區"

    ema12 = _ema_series(closes, 12)
    ema26 = _ema_series(closes, 26)
    dif_s = [a - b for a, b in zip(ema12, ema26)]
    dea_s = _ema_series(dif_s, 9)
    hist_s = [a - b for a, b in zip(dif_s, dea_s)]
    macd_dif = round(dif_s[-1], 2)
    macd_dea = round(dea_s[-1], 2)
    macd_hist = round(hist_s[-1], 2)
    prev_hist = round(hist_s[-2], 2)
    macd_signal = (
        "紅柱翻多（金叉）" if prev_hist <= 0 < macd_hist else
        "綠柱翻空（死叉）" if prev_hist >= 0 > macd_hist else
        "多方柱狀擴大" if macd_hist > 0 and macd_hist > prev_hist else
        "多方動能收斂" if macd_hist > 0 else
        "空方柱狀收斂" if macd_hist < 0 and macd_hist > prev_hist else
        "空方動能擴大"
    )

    # Bollinger Bands (20, 2)
    win20 = closes[-20:]
    bb_mid = round(mean(win20), 2)
    bb_std = pstdev(win20)
    bb_upper = round(bb_mid + 2 * bb_std, 2)
    bb_lower = round(bb_mid - 2 * bb_std, 2)
    bb_pct_b = round((last.close - bb_lower) / max(bb_upper - bb_lower, 0.01), 2)
    bb_width_pct = round(((bb_upper - bb_lower) / bb_mid) * 100.0, 2) if bb_mid else 0.0

    # ATR
    atr_s = _atr_series(candles, 14)
    atr14 = atr_s[-1] or round(last.high - last.low, 2)
    atr_pct = round((atr14 / last.close) * 100.0, 2) if last.close else 0.0

    # Volume metrics
    vol_ma5 = int(round(mean(vols[-5:])))
    vol_ma20 = int(round(mean(vols[-20:])))
    vol_ratio_ma5 = round(last.volume / max(vol_ma5, 1), 2)
    vol_ratio_ma20 = round(last.volume / max(vol_ma20, 1), 2)

    # Candlestick patterns on latest bar
    patterns: list[str] = []
    body = abs(last.close - last.open)
    full_range = max(last.high - last.low, 0.01)
    upper_shadow = last.high - max(last.open, last.close)
    lower_shadow = min(last.open, last.close) - last.low

    if lower_shadow >= body * 1.8 and lower_shadow / full_range >= 0.45:
        patterns.append("長下影線（低檔承接訊號）")
    if upper_shadow >= body * 1.8 and upper_shadow / full_range >= 0.45:
        patterns.append("長上影線（高檔逢壓賣壓）")
    if last.close > last.open and body / full_range >= 0.65 and day_pct >= 2.5:
        patterns.append("實體長紅棒" + ("（帶量）" if vol_ratio_ma20 >= 1.4 else ""))
    if last.close < last.open and body / full_range >= 0.65 and day_pct <= -2.5:
        patterns.append("實體長黑棒" + ("（爆量殺盤）" if vol_ratio_ma20 >= 1.4 else ""))
    if last.low > prev.high:
        patterns.append(f"向上跳空缺口（{prev.high}–{last.low}）")
    if last.high < prev.low:
        patterns.append(f"向下跳空缺口（{last.high}–{prev.low}）")
    if not patterns:
        patterns.append("常態整理 K 棒")

    # Key support & resistance levels
    hi20 = max(c.high for c in candles[-20:])
    lo20 = min(c.low for c in candles[-20:])
    hi60 = max(c.high for c in candles[-60:])
    lo60 = min(c.low for c in candles[-60:])
    hi120 = max(c.high for c in candles[-120:]) if len(candles) >= 120 else hi60
    lo120 = min(c.low for c in candles[-120:]) if len(candles) >= 120 else lo60

    piv_lows, piv_highs = _detect_pivots(candles, lookback=min(100, len(candles)), wing=3)
    raw_supports = [x for x in piv_lows + [lo20, lo60, ma20 or 0, ma60 or 0, ma120 or 0] if 0 < x < last.close * 0.995]
    raw_resistances = [x for x in piv_highs + [hi20, hi60, ma20 or 0, ma60 or 0] if x > last.close * 1.005]

    supports = sorted(_cluster_levels(raw_supports, tolerance_pct=0.018), reverse=True)[:4]
    resistances = sorted(_cluster_levels(raw_resistances, tolerance_pct=0.018))[:4]

    s1 = supports[0] if supports else round(last.close - 1.5 * atr14, 2)
    s2 = supports[1] if len(supports) >= 2 else round(s1 - 1.5 * atr14, 2)
    r1 = resistances[0] if resistances else round(last.close + 1.8 * atr14, 2)
    r2 = resistances[1] if len(resistances) >= 2 else round(r1 + 1.8 * atr14, 2)

    # Objective entry/exit reference plan (deterministic)
    entry_low = round(s1, 2)
    entry_high = round(min(last.close, s1 + 0.6 * atr14), 2)
    if entry_high < entry_low:
        entry_high = entry_low
    entry_mid = round((entry_low + entry_high) / 2.0, 2)
    stop_loss = round(max(0.01, s1 - 0.8 * atr14), 2)
    risk_per_share = max(entry_mid - stop_loss, 0.01)
    reward_t1 = max(r1 - entry_mid, 0.0)
    rr_pullback = round(reward_t1 / risk_per_share, 2)

    breakout_stop = round(max(0.01, r1 - 1.2 * atr14), 2)
    rr_breakout = round(max(r2 - r1, 0.0) / max(r1 - breakout_stop, 0.01), 2)

    # Deterministic Technical Score (0-100)
    score = 50
    if ma20 and last.close > ma20:
        score += 10
    else:
        score -= 10
    if ma60 and last.close > ma60:
        score += 12
    else:
        score -= 12
    if ma20 and ma60 and ma20 > ma60:
        score += 8
    else:
        score -= 6
    if macd_hist > 0:
        score += 8
    elif macd_hist > prev_hist:
        score += 3
    else:
        score -= 7
    if 35 <= rsi14 <= 68:
        score += 6
    elif rsi14 > 78:
        score -= 5  # overheated risk
    elif rsi14 < 28:
        score += 2  # oversold bounce watch
    if k9 > d9:
        score += 6
    else:
        score -= 5
    score = max(0, min(100, score))
    traffic_light = "green" if score >= 65 else "yellow" if score >= 42 else "red"

    # Keep last 90 candles with MA overlay for charting
    chart_n = min(90, len(candles))
    chart_candles = [
        {
            **asdict(candles[i]),
            "ma5": ma5_s[i],
            "ma20": ma20_s[i],
            "ma60": ma60_s[i],
        }
        for i in range(len(candles) - chart_n, len(candles))
    ]

    return {
        "symbol": symbol.strip().upper(),
        "yahoo_symbol": yahoo_sym,
        "currency": meta.get("currency", "TWD"),
        "exchange": meta.get("exchangeName", ""),
        "interval": interval,
        "period": period,
        "as_of_date": last.date,
        "candle_count": len(candles),
        "latest": {
            "open": last.open,
            "high": last.high,
            "low": last.low,
            "close": last.close,
            "change": day_change,
            "pct_change": day_pct,
            "volume": last.volume,
            "vol_ma5": vol_ma5,
            "vol_ma20": vol_ma20,
            "vol_ratio_ma5": vol_ratio_ma5,
            "vol_ratio_ma20": vol_ratio_ma20,
        },
        "moving_averages": {
            "ma5": ma5,
            "ma10": ma10,
            "ma20": ma20,
            "ma60": ma60,
            "ma120": ma120,
            "ma240": ma240,
            "alignment": ma_alignment,
            "bias_ma20_pct": bias_ma20,
            "bias_ma60_pct": bias_ma60,
        },
        "indicators": {
            "rsi14": rsi14,
            "k9": k9,
            "d9": d9,
            "kd_signal": kd_signal,
            "macd_dif": macd_dif,
            "macd_dea": macd_dea,
            "macd_hist": macd_hist,
            "macd_signal": macd_signal,
            "bb_upper": bb_upper,
            "bb_mid": bb_mid,
            "bb_lower": bb_lower,
            "bb_pct_b": bb_pct_b,
            "bb_width_pct": bb_width_pct,
            "atr14": atr14,
            "atr_pct": atr_pct,
        },
        "patterns": patterns,
        "key_levels": {
            "high_20d": hi20,
            "low_20d": lo20,
            "high_60d": hi60,
            "low_60d": lo60,
            "high_120d": hi120,
            "low_120d": lo120,
            "supports": supports,
            "resistances": resistances,
        },
        "price_plan": {
            "pullback_entry_zone": [entry_low, entry_high],
            "pullback_stop_loss": stop_loss,
            "pullback_target_1": r1,
            "pullback_target_2": r2,
            "pullback_rr": rr_pullback,
            "breakout_trigger": r1,
            "breakout_stop_loss": breakout_stop,
            "breakout_target": r2,
            "breakout_rr": rr_breakout,
        },
        "score": {
            "technical_score": score,
            "traffic_light": traffic_light,
        },
        "chart_candles": chart_candles,
    }


def render_kline_svg(kline_data: dict[str, Any], width: int = 860, height: int = 410) -> str:
    """Render an offline inline SVG candlestick chart with MA5/20/60, Volume bars, and Support/Resistance lines."""
    bars = kline_data.get("chart_candles") or []
    if not bars:
        return ""

    pad_l, pad_r, pad_t, pad_b = 64, 78, 22, 28
    vol_h = 74
    gap = 16
    price_h = height - pad_t - pad_b - vol_h - gap
    plot_w = width - pad_l - pad_r

    plan = kline_data.get("price_plan") or {}
    ref_prices = [
        plan.get("pullback_stop_loss"),
        (plan.get("pullback_entry_zone") or [None])[0],
        plan.get("breakout_trigger"),
    ]
    all_highs = [b["high"] for b in bars] + [p for p in ref_prices if p]
    all_lows = [b["low"] for b in bars] + [p for p in ref_prices if p]
    p_max = max(all_highs) * 1.015
    p_min = min(all_lows) * 0.985
    p_span = max(p_max - p_min, 1.0)
    v_max = max([b["volume"] for b in bars] + [1])

    n = len(bars)
    step = plot_w / max(n, 1)
    candle_w = max(2.2, min(8.0, step * 0.64))

    def px_x(i: int) -> float:
        return pad_l + (i + 0.5) * step

    def py_p(val: float) -> float:
        return pad_t + ((p_max - val) / p_span) * price_h

    vol_top = pad_t + price_h + gap

    def py_v(v: int) -> float:
        return vol_top + vol_h - (v / v_max) * vol_h

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="K 線技術分析圖">',
        f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{price_h}" fill="none" stroke="#94a3b8" stroke-opacity="0.3" />',
        f'<rect x="{pad_l}" y="{vol_top}" width="{plot_w}" height="{vol_h}" fill="none" stroke="#94a3b8" stroke-opacity="0.25" />',
    ]

    # Price horizontal gridlines
    for k in range(5):
        pv = p_min + (p_span * k / 4.0)
        y = py_p(pv)
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{pad_l + plot_w}" y2="{y:.1f}" stroke="#94a3b8" stroke-opacity="0.18" />')
        parts.append(f'<text x="{pad_l - 6}" y="{y + 4:.1f}" text-anchor="end" font-size="10.5" fill="#64748b">{pv:,.1f}</text>')

    # Support / Resistance / Stop-Loss overlay lines
    overlays = [
        (plan.get("breakout_trigger"), "#d97706", "壓力/突破"),
        ((plan.get("pullback_entry_zone") or [None])[0], "#2563eb", "支撐低接"),
        (plan.get("pullback_stop_loss"), "#dc2626", "停損防守"),
    ]
    for lv, col, lbl in overlays:
        if lv and p_min <= lv <= p_max:
            y = py_p(lv)
            parts.append(
                f'<line x1="{pad_l}" y1="{y:.1f}" x2="{pad_l + plot_w}" y2="{y:.1f}" '
                f'stroke="{col}" stroke-width="1.3" stroke-dasharray="5 4" stroke-opacity="0.85" />'
            )
            parts.append(
                f'<text x="{pad_l + plot_w + 4}" y="{y + 3.5:.1f}" font-size="10" font-weight="700" fill="{col}">'
                f'{lbl} {lv:,.1f}</text>'
            )

    # Candles + Volume bars (TW convention: Red = up, Green = down)
    for i, b in enumerate(bars):
        x = px_x(i)
        up = b["close"] >= b["open"]
        col = "#dc2626" if up else "#16a34a"
        y_hi, y_lo = py_p(b["high"]), py_p(b["low"])
        y_top = py_p(max(b["open"], b["close"]))
        y_bot = py_p(min(b["open"], b["close"]))
        bh = max(1.2, y_bot - y_top)
        tip = html.escape(f"{b['date']}｜開 {b['open']} 高 {b['high']} 低 {b['low']} 收 {b['close']}｜量 {b['volume']:,}")
        parts.append(
            f'<g><title>{tip}</title>'
            f'<line x1="{x:.1f}" y1="{y_hi:.1f}" x2="{x:.1f}" y2="{y_lo:.1f}" stroke="{col}" stroke-width="1.2" />'
            f'<rect x="{x - candle_w / 2:.1f}" y="{y_top:.1f}" width="{candle_w:.1f}" height="{bh:.1f}" fill="{col}" />'
            f"</g>"
        )
        vy = py_v(b["volume"])
        parts.append(
            f'<rect x="{x - candle_w / 2:.1f}" y="{vy:.1f}" width="{candle_w:.1f}" '
            f'height="{max(1.0, vol_top + vol_h - vy):.1f}" fill="{col}" fill-opacity="0.45" />'
        )

    # MA lines (MA5 orange, MA20 blue, MA60 purple)
    for key, col in [("ma5", "#f59e0b"), ("ma20", "#2563eb"), ("ma60", "#7c3aed")]:
        pts = [f"{px_x(i):.1f},{py_p(b[key]):.1f}" for i, b in enumerate(bars) if b.get(key) is not None]
        if len(pts) >= 2:
            parts.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{col}" stroke-width="1.6" />')

    # Date ticks on X axis
    tick_indices = sorted({0, n // 4, n // 2, (3 * n) // 4, n - 1})
    for idx in tick_indices:
        parts.append(
            f'<text x="{px_x(idx):.1f}" y="{height - 8}" text-anchor="middle" font-size="10.5" fill="#64748b">'
            f'{bars[idx]["date"][5:]}</text>'
        )

    # Legend
    parts.append(f'<text x="{pad_l + 6}" y="{pad_t + 13}" font-size="11" font-weight="700" fill="#f59e0b">━ MA5</text>')
    parts.append(f'<text x="{pad_l + 58}" y="{pad_t + 13}" font-size="11" font-weight="700" fill="#2563eb">━ MA20</text>')
    parts.append(f'<text x="{pad_l + 116}" y="{pad_t + 13}" font-size="11" font-weight="700" fill="#7c3aed">━ MA60</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def render_standalone_kline_html(kline_data: dict[str, Any]) -> str:
    """Self-contained HTML view for standalone K-line analysis (0 LLM tokens)."""
    sym = html.escape(kline_data["symbol"])
    lt = kline_data["latest"]
    ma = kline_data["moving_averages"]
    ind = kline_data["indicators"]
    plan = kline_data["price_plan"]
    sc = kline_data["score"]
    svg = render_kline_svg(kline_data)
    pct_cls = "up" if lt["pct_change"] > 0 else "down" if lt["pct_change"] < 0 else ""

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{sym} 獨立 K 線技術分析｜{kline_data['as_of_date']}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", sans-serif; background: #f5f7fb; color: #152033; margin: 0; padding: 24px; }}
    .wrap {{ max-width: 1020px; margin: 0 auto; }}
    .card {{ background: #fff; border: 1px solid #dce4f0; border-radius: 14px; padding: 20px; margin-bottom: 16px; box-shadow: 0 6px 20px rgba(15,23,42,.05); }}
    h1 {{ margin: 0 0 8px; font-size: 24px; }}
    .up {{ color: #dc2626; }} .down {{ color: #16a34a; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin-top: 12px; }}
    .kpi {{ background: #f0f4fa; border-radius: 10px; padding: 10px 12px; }}
    .kpi .k {{ font-size: 11.5px; color: #5a6b82; font-weight: 700; }}
    .kpi .v {{ font-size: 17px; font-weight: 800; margin-top: 2px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>{sym} ({kline_data['yahoo_symbol']}) 獨立 K 線技術分析 · {kline_data['as_of_date']}</h1>
      <div>收盤 <strong class="{pct_cls}">{lt['close']:,.2f} ({lt['pct_change']:+.2f}%)</strong> ｜ 均線結構：<strong>{html.escape(ma['alignment'])}</strong> ｜ 技術評分：<strong>{sc['technical_score']}/100</strong></div>
      <div class="grid">
        <div class="kpi"><div class="k">RSI(14) / KD(9)</div><div class="v">{ind['rsi14']} / K{ind['k9']} D{ind['d9']}</div></div>
        <div class="kpi"><div class="k">MACD 訊號</div><div class="v">{html.escape(ind['macd_signal'])}</div></div>
        <div class="kpi"><div class="k">拉回支撐低接區</div><div class="v">{plan['pullback_entry_zone'][0]:,.1f} – {plan['pullback_entry_zone'][1]:,.1f}</div></div>
        <div class="kpi"><div class="k">突破觸發 / 停損防守</div><div class="v">{plan['breakout_trigger']:,.1f} / {plan['pullback_stop_loss']:,.1f}</div></div>
        <div class="kpi"><div class="k">預估風報比 (拉回 R:R)</div><div class="v">{plan['pullback_rr']}x</div></div>
      </div>
    </div>
    <div class="card">{svg}</div>
  </div>
</body>
</html>
"""
