"""Standalone K-Line Technical Analysis CLI (0 LLM tokens — directly callable externally)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.analytics.kline import analyze_kline, render_standalone_kline_html  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Standalone deterministic K-Line analysis (0 tokens).")
    parser.add_argument("symbol", help="Stock symbol (e.g. 2330, 5274, NVDA)")
    parser.add_argument("--period", default="1y", help="Lookback period (default: 1y)")
    parser.add_argument("--interval", default="1d", help="Bar interval (1d or 1wk)")
    parser.add_argument("--json-only", action="store_true", help="Print full JSON to stdout")
    parser.add_argument("--html", action="store_true", help="Also export standalone interactive K-line HTML")
    args = parser.parse_args()

    result = analyze_kline(args.symbol, period=args.period, interval=args.interval)

    if args.json_only:
        out = {k: v for k, v in result.items() if k != "chart_candles"}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    lt = result["latest"]
    ma = result["moving_averages"]
    ind = result["indicators"]
    plan = result["price_plan"]
    sc = result["score"]

    print(f"=== {result['symbol']} ({result['yahoo_symbol']}) K-Line Analysis ({result['as_of_date']}) ===")
    print(f"Close     : {lt['close']:,.2f} ({lt['change']:+.2f} / {lt['pct_change']:+.2f}%) | Vol Ratio(MA20): {lt['vol_ratio_ma20']}x")
    print(f"MA State  : {ma['alignment']} | MA5={ma['ma5']} MA20={ma['ma20']} MA60={ma['ma60']} (Bias20={ma['bias_ma20_pct']:+.2f}%)")
    print(f"Momentum  : RSI14={ind['rsi14']} | KD=({ind['k9']}, {ind['d9']}) {ind['kd_signal']} | MACD={ind['macd_signal']}")
    print(f"Patterns  : {', '.join(result['patterns'])}")
    print(f"Levels    : Supports={result['key_levels']['supports']} | Resistances={result['key_levels']['resistances']}")
    print(
        f"Price Plan: Pullback={plan['pullback_entry_zone']} | Stop={plan['pullback_stop_loss']} | "
        f"Breakout={plan['breakout_trigger']} | T1={plan['pullback_target_1']} | Pullback R:R={plan['pullback_rr']}x"
    )
    print(f"Tech Score: {sc['technical_score']}/100 ({sc['traffic_light']})")

    if args.html:
        out_dir = ROOT / "data" / "reports" / "stocks"
        out_dir.mkdir(parents=True, exist_ok=True)
        html_path = out_dir / f"{result['symbol']}_{result['as_of_date']}_kline.html"
        html_path.write_text(render_standalone_kline_html(result), encoding="utf-8")
        print(f"[OK] Standalone K-line HTML saved: {html_path}")


if __name__ == "__main__":
    main()
