"""Phase 4 CLI: Fetch Fed/financial RSS + macro pricing, verify & denoise via agy.exe, export HTML/MD/JSON."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.agents.analysts.macro_verifier import MacroNewsVerifier  # noqa: E402
from stock_platform.agents.model_policy import ModelPolicy  # noqa: E402
from stock_platform.agents.runner import AgyCliRunner  # noqa: E402
from stock_platform.analytics.macro_brief_html import render_macro_brief_html, render_macro_brief_markdown  # noqa: E402
from stock_platform.collectors.macro_news import fetch_and_prefilter_news, fetch_macro_market_snapshot  # noqa: E402
from stock_platform.storage.macro_db import MacroBriefStore  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 4 Daily Macro & Fed News Denoising Verifier.")
    parser.add_argument("--hours", type=int, default=72, help="Lookback hours for financial RSS (default: 72).")
    parser.add_argument("--model", default=None, help="Override model tier/ID (default: config/models.yaml macro_brief).")
    parser.add_argument("--effort", default=None, choices=["low", "medium", "high"], help="Override AGY reasoning effort.")
    args = parser.parse_args()

    brief_date = date.today().strftime("%Y-%m-%d")
    out_dir = ROOT / "data" / "reports" / "macro"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("[1/3] Fetching deterministic macro pricing snapshot & official/financial RSS feeds ...")
    market_snapshot = fetch_macro_market_snapshot()
    raw_feed = fetch_and_prefilter_news(lookback_hours=args.hours)

    raw_packet = {
        "brief_date": brief_date,
        "market_snapshot": market_snapshot,
        "raw_feed": raw_feed,
    }
    raw_packet_path = out_dir / f"macro_{brief_date}_raw_feed.json"
    raw_packet_path.write_text(json.dumps(raw_packet, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"      Macro tickers: {len(market_snapshot)} | RSS raw={raw_feed['raw_count']} -> "
        f"deduped={raw_feed['deduped_count']} (dropped {raw_feed['dropped_duplicates']} dups)"
    )

    policy = ModelPolicy.from_config(ROOT)
    task_cfg = policy.resolve_task("macro_brief", model_override=args.model, effort_override=args.effort)
    chosen_model, chosen_effort = task_cfg.model, task_cfg.effort
    print(f"[2/3] Checking AGY quota and running single-session fact-check & denoising (model={chosen_model}, effort={chosen_effort}) ...")
    runner = AgyCliRunner(default_cwd=ROOT, default_effort=chosen_effort, default_model=chosen_model)
    ok, msg = runner.check_quota(model_name=chosen_model, min_five_hour_pct=15, min_weekly_pct=10)
    if not ok:
        raise SystemExit(f"[QUOTA GUARD] Aborted macro verifier: {msg}")

    verifier = MacroNewsVerifier(runner=runner, workspace_root=ROOT)
    brief, meta = verifier.verify_daily_feed(
        brief_date=brief_date,
        raw_packet_path=raw_packet_path,
        effort=chosen_effort,
        model=chosen_model,
    )

    print("[3/3] Persisting into SQLite & exporting HTML/MD/JSON daily brief ...")
    store = MacroBriefStore(db_path=ROOT / "data" / "stock_platform.db")
    store.save_brief(
        brief_date=brief_date,
        market_snapshot=market_snapshot,
        raw_feed=raw_feed,
        verified_brief=brief,
        conversation_id=meta["conversation_id"],
    )

    json_path = out_dir / f"macro_{brief_date}_brief.json"
    md_path = out_dir / f"macro_{brief_date}_brief.md"
    html_path = out_dir / f"macro_{brief_date}_brief.html"

    json_path.write_text(
        json.dumps({"brief_date": brief_date, "market_snapshot": market_snapshot, "brief": brief, "meta": meta}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    md_path.write_text(
        render_macro_brief_markdown(brief_date=brief_date, market_snapshot=market_snapshot, brief=brief),
        encoding="utf-8",
    )
    html_path.write_text(
        render_macro_brief_html(
            brief_date=brief_date,
            market_snapshot=market_snapshot,
            raw_feed=raw_feed,
            brief=brief,
            meta=meta,
        ),
        encoding="utf-8",
    )
    (out_dir / "latest.html").write_text(html_path.read_text(encoding="utf-8"), encoding="utf-8")
    (out_dir / "latest.md").write_text(md_path.read_text(encoding="utf-8"), encoding="utf-8")

    grades = {g: sum(1 for e in brief["verified_events"] if e["grade"] == g) for g in ("A", "B", "C")}
    print(f"\n[DONE] Daily Macro & Fed Brief ({brief_date}) ready!")
    print(f"       Regime  : {brief['market_regime']} ({brief['regime_label']})")
    print(f"       Events  : {len(brief['verified_events'])} verified (A={grades['A']}, B={grades['B']}, C={grades['C']}) | Filtered noise={len(brief['filtered_noise'])}")
    print(f"       Session : {meta['conversation_id']} ({meta['duration_seconds']}s)")
    print(f"       HTML    : {html_path}")
    print(f"       MD      : {md_path}")


if __name__ == "__main__":
    main()
