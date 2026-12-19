"""Phase 3 CLI: Run complete 5-Dimension Taiwan Stock Deep Dive & Entry/Exit Decision Report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.agents.analysts.stock_decision import StockDecisionAnalyst  # noqa: E402
from stock_platform.agents.model_policy import ModelPolicy  # noqa: E402
from stock_platform.agents.runner import AgyCliRunner  # noqa: E402
from stock_platform.analytics.stock_aggregator import build_stock_research_packet  # noqa: E402
from stock_platform.analytics.stock_decision_html import (  # noqa: E402
    render_stock_decision_html,
    render_stock_decision_markdown,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 3 5-Dimension Stock Decision pipeline.")
    parser.add_argument("symbol", help="Taiwan stock symbol (e.g. 2330, 3653, 5274)")
    parser.add_argument("--period", default="1y", help="K-line lookback period (default: 1y)")
    parser.add_argument("--model", default=None, help="Override model tier/ID (default: config/models.yaml stock_decision)")
    parser.add_argument("--effort", default=None, choices=["low", "medium", "high"], help="Override AGY reasoning effort")
    args = parser.parse_args()

    print(f"[1/3] Gathering deterministic 3A(K-Line) + 3B(Fundamentals) + 3C(Chips & Gooaye) for {args.symbol} ...")
    packet = build_stock_research_packet(
        args.symbol,
        db_path=ROOT / "data" / "stock_platform.db",
        themes_path=ROOT / "config" / "tw_themes.yaml",
        period=args.period,
    )
    sym = packet["symbol"]
    name = packet["stock_name"]
    as_of = packet["as_of_date"]

    out_dir = ROOT / "data" / "reports" / "stocks"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Save compact packet (excluding 90-bar chart_candles) for AGY read_file
    compact_packet = {
        **packet,
        "kline": {k: v for k, v in packet["kline"].items() if k != "chart_candles"},
    }
    packet_path = out_dir / f"{sym}_{as_of}_packet.json"
    packet_path.write_text(json.dumps(compact_packet, ensure_ascii=False, indent=2), encoding="utf-8")

    lt = packet["kline"]["latest"]
    plan = packet["kline"]["price_plan"]
    print(
        f"      {sym} {name} | Close {lt['close']:,.2f} ({lt['pct_change']:+.2f}%) | "
        f"Tech {packet['kline']['score']['technical_score']}/100 | "
        f"Fund {packet['fundamentals']['score']['fundamental_score']}/100 | "
        f"Pullback={plan['pullback_entry_zone']} Stop={plan['pullback_stop_loss']}"
    )

    policy = ModelPolicy.from_config(ROOT)
    task_cfg = policy.resolve_task("stock_decision", model_override=args.model, effort_override=args.effort)
    chosen_model, chosen_effort = task_cfg.model, task_cfg.effort
    print(f"[2/3] Checking AGY quota and running single-session 5D decision synthesis (model={chosen_model}, effort={chosen_effort}) ...")
    runner = AgyCliRunner(default_cwd=ROOT, default_effort=chosen_effort, default_model=chosen_model)
    ok, msg = runner.check_quota(model_name=chosen_model, min_five_hour_pct=15, min_weekly_pct=10)
    if not ok:
        raise SystemExit(f"[QUOTA GUARD] Aborted AGY synthesis: {msg}")

    analyst = StockDecisionAnalyst(runner=runner, workspace_root=ROOT)
    decision, meta = analyst.synthesize(
        symbol=sym,
        stock_name=name,
        packet_summary_path=packet_path,
        effort=chosen_effort,
        model=chosen_model,
    )

    print("[3/3] Exporting structured JSON, Markdown & interactive HTML dashboard ...")
    full_out = {"packet": compact_packet, "decision": decision, "meta": meta}
    json_path = out_dir / f"{sym}_{as_of}_decision.json"
    md_path = out_dir / f"{sym}_{as_of}_decision.md"
    html_path = out_dir / f"{sym}_{as_of}_decision.html"

    json_path.write_text(json.dumps(full_out, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_stock_decision_markdown(packet, decision), encoding="utf-8")
    html_path.write_text(render_stock_decision_html(packet, decision, meta=meta), encoding="utf-8")

    print(f"\n[DONE] {sym} {name} Decision Report ({as_of}) ready!")
    print(f"       Verdict : {decision['verdict']} ({decision['verdict_label']})")
    print(f"       Session : {meta['conversation_id']} ({meta['duration_seconds']}s)")
    print(f"       JSON    : {json_path}")
    print(f"       MD      : {md_path}")
    print(f"       HTML    : {html_path}")


if __name__ == "__main__":
    main()
