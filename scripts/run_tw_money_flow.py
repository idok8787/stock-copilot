"""Phase 2 CLI: Sync recent Taiwan trading days from TWSE, compute sector rotation & generate HTML/MD/JSON."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.agents.model_policy import ModelPolicy  # noqa: E402
from stock_platform.agents.runner import AgyCliRunner  # noqa: E402
from stock_platform.analytics.tw_breadth import compute_market_breadth  # noqa: E402
from stock_platform.analytics.tw_flow_html import render_tw_flow_html, render_tw_flow_markdown  # noqa: E402
from stock_platform.analytics.tw_money_flow import analyze_tw_money_flow  # noqa: E402
from stock_platform.collectors.tw_deep_chips import TwDeepChipsCollector, TwDeepChipsStore  # noqa: E402
from stock_platform.collectors.tw_derivatives import TwDerivativesStore, analyze_derivatives, sync_derivatives  # noqa: E402
from stock_platform.collectors.twse_flow import TwseFlowCollector  # noqa: E402
from stock_platform.storage.tw_flow_db import TwFlowStore  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync Taiwan market money flow & render sector rotation dashboard.")
    parser.add_argument("--days", type=int, default=8, help="Number of recent trading days to ensure in SQLite (default: 8).")
    parser.add_argument("--end-date", type=str, default=None, help="End calendar date YYYY-MM-DD (default: today).")
    parser.add_argument("--with-ai", action="store_true", help="Also generate a concise post-market briefing via local agy.exe.")
    parser.add_argument("--model", default=None, help="Override model tier/ID for --with-ai (default: config/models.yaml tw_flow_commentary).")
    parser.add_argument("--effort", default=None, choices=["low", "medium", "high"], help="Override AGY reasoning effort for --with-ai.")
    parser.add_argument("--force", action="store_true", help="Refetch dates even if already in SQLite.")
    args = parser.parse_args()

    end_day = datetime.strptime(args.end_date, "%Y-%m-%d").date() if args.end_date else date.today()
    db_path = ROOT / "data" / "stock_platform.db"
    store = TwFlowStore(db_path=db_path)
    deriv_store = TwDerivativesStore(db_path=db_path)
    deep_store = TwDeepChipsStore(db_path=db_path)
    collector = TwseFlowCollector()
    deep_collector = TwDeepChipsCollector()

    print(f"[1/4] Ensuring last {args.days} Taiwan trading days (TWSE + TPEX v2) up to {end_day} ...")
    collected = 0
    synced_dates: list[date] = []
    for cand in collector.iter_recent_weekdays(end_day, max_lookback_days=max(35, args.days * 3)):
        if collected >= args.days:
            break
        iso = cand.strftime("%Y-%m-%d")
        if store.has_v2_date(iso) and not args.force:
            print(f"      [CACHE] {iso}")
            synced_dates.append(cand)
            collected += 1
            continue
        snap = collector.fetch_day(cand)
        if snap is None:
            print(f"      [SKIP ] {iso} (non-trading day / not yet published)")
            continue
        store.upsert_day(snap)
        synced_dates.append(cand)
        print(
            f"      [FETCH] {iso} | TAIEX {snap.taiex_close:,.2f} ({snap.taiex_pct:+.2f}%) | "
            f"Elec {snap.electronic_share_pct:.1f}% | Foreign {snap.foreign_net_ntd/1e8:+.1f}億 | "
            f"Margin {snap.margin_change_k_ntd*1000/1e8:+.1f}億"
        )
        collected += 1

    print("[2/4] Syncing TAIFEX derivatives, per-stock margin/SBL & weekly TDCC whale holdings ...")
    if synced_dates:
        start_sync = min(synced_dates)
        end_sync = max(synced_dates)
        try:
            d_rows = sync_derivatives(deriv_store, start_day=start_sync, end_day=end_sync)
            print(f"      [TAIFEX] Synced {len(d_rows)} derivative trading days ({start_sync} ~ {end_sync})")
        except Exception as exc:
            print(f"      [WARN] Derivatives sync failed: {exc}")

        # Ensure per-stock margin/short/SBL for the most recent 5 trading days
        for cand in sorted(synced_dates, reverse=True)[:5]:
            iso = cand.strftime("%Y-%m-%d")
            if deep_store.has_margin_date(iso) and not args.force:
                continue
            try:
                m_rows = deep_collector.fetch_margin_day(cand)
                if m_rows:
                    deep_store.upsert_margin_day(iso, m_rows)
                    print(f"      [MARGIN] {iso}: {len(m_rows)} TWSE+TPEX stocks saved")
            except Exception as exc:
                print(f"      [WARN] Margin fetch failed for {iso}: {exc}")

    # Sync latest weekly TDCC whale holdings (once per week cached)
    try:
        wk, tdcc_rows = deep_collector.fetch_latest_tdcc_weekly()
        if wk and tdcc_rows:
            if not deep_store.has_tdcc_week(wk) or args.force:
                deep_store.upsert_tdcc_week(wk, tdcc_rows)
                print(f"      [TDCC ] Week {wk}: {len(tdcc_rows)} stocks whale holdings saved")
            else:
                print(f"      [TDCC ] Week {wk} already cached")
    except Exception as exc:
        print(f"      [WARN] TDCC weekly fetch failed: {exc}")

    print("[3/4] Computing deterministic Tide themes, 7-day Replay, derivatives, deep chips & breadth ...")
    report = analyze_tw_money_flow(
        store,
        lookback_days=max(args.days, 10),
        themes_path=ROOT / "config" / "tw_themes.yaml",
    )
    latest_date = report["latest_date"]
    report["derivatives"] = analyze_derivatives(deriv_store, limit=max(args.days, 12))
    report["breadth"] = compute_market_breadth(store, max_days=65)
    report["deep_margin"] = deep_store.get_market_margin_highlights(latest_date)

    # Merge top derivative & breadth alerts into headline signals
    report["signals"].extend(report["derivatives"].get("signals", []))
    report["signals"].extend(report["breadth"].get("signals", []))

    out_dir = ROOT / "data" / "reports" / "tw_flow"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"tw_flow_{latest_date}.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    ai_commentary: str | None = None
    if args.with_ai:
        policy = ModelPolicy.from_config(ROOT)
        task_cfg = policy.resolve_task("tw_flow_commentary", model_override=args.model, effort_override=args.effort)
        text_model, text_effort = task_cfg.model, task_cfg.effort
        runner = AgyCliRunner(default_cwd=ROOT, default_effort=text_effort, default_model=text_model)
        ok, msg = runner.check_quota(model_name=text_model, min_five_hour_pct=20, min_weekly_pct=10)
        if not ok:
            print(f"      [QUOTA GUARD] Skipped AI commentary: {msg}")
        else:
            print(f"      [AGY] Generating concise post-market flow commentary via {text_model} (effort={text_effort}) ...")
            res = runner.run_turn(
                f"你是台股籌碼與板塊資金流分析師。請使用 read_file 讀取 {json_path}，"
                "嚴格只根據檔案內的真實數據（禁止自己編造數字），用繁體中文寫一段 250-350 字的盤後資金流簡評："
                "1) 今日大盤量價、外資/投信與融資動向定調；2) 資金最明顯湧入與撤出哪幾個板塊；"
                "3) 土洋同買與土洋對作透露的選股線索；4) 明日觀察重點（註明非投資建議）。",
                model=text_model,
                effort=text_effort,
                timeout_seconds=120,
                cwd=ROOT,
            )
            ai_commentary = res.response_text.strip()

    print("[4/4] Rendering HTML dashboard & Markdown report ...")
    md_path = out_dir / f"tw_flow_{latest_date}.md"
    html_path = out_dir / f"tw_flow_{latest_date}.html"
    md_path.write_text(render_tw_flow_markdown(report, ai_commentary=ai_commentary), encoding="utf-8")
    html_path.write_text(render_tw_flow_html(report, ai_commentary=ai_commentary), encoding="utf-8")

    # Also update "latest" copies for quick opening
    (out_dir / "latest.html").write_text(html_path.read_text(encoding="utf-8"), encoding="utf-8")
    (out_dir / "latest.md").write_text(md_path.read_text(encoding="utf-8"), encoding="utf-8")

    print(f"\n[DONE] Taiwan Money Flow Report ({latest_date}) ready!")
    print(f"       JSON : {json_path}")
    print(f"       MD   : {md_path}")
    print(f"       HTML : {html_path}")
    print("       Signals:")
    for sig in report["signals"]:
        print(f"         - {sig}")


if __name__ == "__main__":
    main()
