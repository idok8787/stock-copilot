"""End-to-end automated Phase 1 Gooaye pipeline using host `agy.exe` (Approach B).

Examples:
  # Fetch & analyze latest episode automatically
  python scripts/run_gooaye_pipeline.py

  # Fetch & analyze a specific episode (e.g. EP710)
  python scripts/run_gooaye_pipeline.py --episode 710

  # Pull unedited original transcript for a specific section after reading summary
  python scripts/run_gooaye_pipeline.py --episode 710 --raw S2
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.agents.analysts.gooaye import GooayeAnalyst, render_markdown_report  # noqa: E402
from stock_platform.agents.analysts.html_renderer import render_html_report  # noqa: E402
from stock_platform.agents.model_policy import ModelPolicy  # noqa: E402
from stock_platform.agents.runner import AgyCliRunner  # noqa: E402
from stock_platform.collectors.whatmkreallysaid import (  # noqa: E402
    WhatMkReallySaidProvider,
    format_anchored_document,
)
from stock_platform.storage.gooaye_db import GooayeStore  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated Phase 1 Gooaye 4-layer pipeline (AgyCliRunner).")
    parser.add_argument("--episode", type=int, default=None, help="Episode number (default: latest from sitemap).")
    parser.add_argument("--raw", type=str, default=None, help="Print raw transcript for a section ID (e.g. S2) and exit.")
    parser.add_argument("--skip-community", action="store_true", help="Skip Turn 2 web/Threads community cross-check.")
    parser.add_argument("--turn1-model", default="text", help="Model tier/ID for Turn 1 transcript processing (default: text).")
    parser.add_argument("--turn2-model", default="text", help="Model tier/ID for Turn 2 community cross-check (default: text).")
    parser.add_argument("--effort", type=str, default="low", choices=["low", "medium", "high"], help="AGY reasoning effort.")
    parser.add_argument("--force", action="store_true", help="Force re-fetch and re-analyze even if already stored.")
    args = parser.parse_args()

    store = GooayeStore(db_path=ROOT / "data" / "stock_platform.db")

    # Quick raw section lookup mode (0 tokens!)
    if args.raw:
        if args.episode is None:
            raise SystemExit("Please specify --episode <N> when using --raw <SECTION_ID>.")
        sec_data = store.get_section_text(args.episode, args.raw)
        if not sec_data:
            raise SystemExit(f"Section {args.raw} not found for EP{args.episode}. Run analysis first.")
        sec = sec_data["section"]
        print(f"=== EP{args.episode} {sec['section_id']}: {sec['title']} ({sec['start_paragraph']}-{sec['end_paragraph']}) ===")
        print(f"Source: {sec_data['source_url']}\n")
        for p in sec_data["paragraphs"]:
            if p["heading"]:
                print(f"## {p['heading']}")
            print(f"[{p['paragraph_id']}] {p['content']}\n")
        return

    provider = WhatMkReallySaidProvider(glossary_path=ROOT / "config" / "glossary.yaml")
    refs = provider.list_available_episodes()
    if not refs:
        raise SystemExit("No episodes found in sitemap.xml.")

    target_ref = refs[-1] if args.episode is None else next((r for r in refs if r.episode_number == args.episode), None)
    if target_ref is None:
        raise SystemExit(f"EP{args.episode} not found in sitemap.xml (latest: EP{refs[-1].episode_number}).")

    ep_num = target_ref.episode_number
    transcript_dir = ROOT / "data" / "transcripts"
    transcript_dir.mkdir(parents=True, exist_ok=True)
    anchored_path = transcript_dir / f"ep{ep_num}_anchored.md"

    # Step 1: Fetch & persist transcript if needed
    if store.has_episode(ep_num) and anchored_path.exists() and not args.force:
        print(f"[CACHE] EP{ep_num} transcript already exists at {anchored_path}")
        with store._connect() as conn:
            row = conn.execute(
                "SELECT title, published_date, source_url, analysis_json FROM gooaye_episodes WHERE episode_number = ?",
                (ep_num,),
            ).fetchone()
        title = row["title"]
        published_date = row["published_date"]
        source_url = row["source_url"]
        if row["analysis_json"] and not args.force:
            print(f"[SKIP] EP{ep_num} already analyzed in SQLite (use --force to re-run).")
            return
    else:
        print(f"[1/3] Fetching EP{ep_num} from {target_ref.url} ...")
        ep = provider.fetch_episode(target_ref)
        store.upsert_episode(ep)
        anchored_path.write_text(format_anchored_document(ep, include_sponsor=False), encoding="utf-8")
        title = ep.title
        published_date = ep.published_date
        source_url = ep.source_url
        print(f"      Saved {len(ep.paragraphs)} paragraphs -> {anchored_path}")

    # Step 2: Run single-session 2-turn AGY CLI analysis (cheap text tier by default!)
    policy = ModelPolicy.from_env(ROOT)
    t1_model = policy.resolve(args.turn1_model)
    t2_model = policy.resolve(args.turn2_model)
    print(f"[2/3] Running single-session AGY analysis (turn1={t1_model}, turn2={t2_model}, community_check={not args.skip_community}) ...")
    runner = AgyCliRunner(default_cwd=ROOT, default_effort=args.effort, default_model=t1_model)
    ok, msg = runner.check_quota(model_name=t1_model, min_five_hour_pct=15, min_weekly_pct=10)
    if not ok:
        raise SystemExit(f"[QUOTA GUARD] Aborted Gooaye pipeline: {msg}")
    analyst = GooayeAnalyst(runner=runner, workspace_root=ROOT)
    analysis, meta = analyst.analyze_episode(
        episode_number=ep_num,
        title=title,
        published_date=published_date,
        source_url=source_url,
        anchored_transcript_path=anchored_path,
        include_community_check=not args.skip_community,
        effort=args.effort,
        turn1_model=t1_model,
        turn2_model=t2_model,
    )

    # Step 3: Persist into SQLite & export JSON + Markdown report
    print("[3/3] Persisting analysis into SQLite and exporting reports ...")
    store.save_analysis(ep_num, analysis)

    report_dir = ROOT / "data" / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    json_path = report_dir / f"ep{ep_num}_analysis.json"
    md_path = report_dir / f"ep{ep_num}_report.md"
    html_path = report_dir / f"ep{ep_num}_report.html"

    section_paragraphs = {
        sec["section_id"]: store.get_paragraph_range(ep_num, sec["start_paragraph"], sec["end_paragraph"])
        for sec in analysis.get("sections", [])
    }

    json_path.write_text(json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown_report(analysis, meta=meta), encoding="utf-8")
    html_path.write_text(render_html_report(analysis, section_paragraphs=section_paragraphs, meta=meta), encoding="utf-8")

    t1_cache = meta["turn1_usage"].get("cache_read_tokens", 0)
    t2_cache = (meta["turn2_usage"] or {}).get("cache_read_tokens", 0)
    print(f"\n[DONE] EP{ep_num} ({title}) complete!")
    print(f"       Session ID : {meta['conversation_id']}")
    print(f"       Turn 1     : {meta['turn1_seconds']}s | usage={meta['turn1_usage']}")
    if meta["turn2_seconds"] is not None:
        print(f"       Turn 2     : {meta['turn2_seconds']}s | usage={meta['turn2_usage']} (cache_read={t2_cache})")
    print(f"       JSON Report: {json_path}")
    print(f"       MD Report  : {md_path}")
    print(f"       HTML Report: {html_path}")
    print(f"       Sections   : {[s['section_id'] + ':' + s['start_paragraph'] + '-' + s['end_paragraph'] for s in analysis['sections']]}")
    print(f"       Stock Items: {len(analysis['stock_analyses'])} saved to SQLite")


if __name__ == "__main__":
    main()
