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
from stock_platform.analytics.gooaye_screener import screen_gooaye_candidates  # noqa: E402
from stock_platform.analytics.tw_money_flow import load_tw_themes  # noqa: E402
from stock_platform.collectors.gooaye_rss import GooayeRssWhisperProvider  # noqa: E402
from stock_platform.collectors.whatmkreallysaid import (  # noqa: E402
    WhatMkReallySaidProvider,
    format_anchored_document,
)
from stock_platform.storage.gooaye_db import GooayeStore  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated Phase 1 Gooaye 4-layer pipeline (AgyCliRunner).")
    parser.add_argument("--episode", type=int, default=None, help="Episode number (default: latest available).")
    parser.add_argument("--source", default="auto", choices=["auto", "soundon", "whatmk"], help="Transcript source (default: auto = whatmk if available, else official SoundOn RSS + faster-whisper).")
    parser.add_argument("--whisper-model", default="small", help="faster-whisper model size for SoundOn audio (default: small; e.g. base/small/medium).")
    parser.add_argument("--keep-audio", action="store_true", help="Keep downloaded SoundOn MP3 in data/audio/ after transcription.")
    parser.add_argument("--raw", type=str, default=None, help="Print raw transcript for a section ID (e.g. S2) and exit.")
    parser.add_argument("--skip-community", action="store_true", help="Skip Turn 2 web/Threads community cross-check.")
    parser.add_argument("--skip-candidates", action="store_true", help="Skip Turn 3 theme-matched candidate stock decision synthesis.")
    parser.add_argument("--turn1-model", default=None, help="Override model tier/ID for Turn 1 (default: config/models.yaml gooaye.turn1).")
    parser.add_argument("--turn2-model", default=None, help="Override model tier/ID for Turn 2 (default: config/models.yaml gooaye.turn2).")
    parser.add_argument("--turn3-model", default=None, help="Override model tier/ID for Turn 3 (default: config/models.yaml gooaye.turn3).")
    parser.add_argument("--effort", type=str, default=None, choices=["low", "medium", "high"], help="Override AGY reasoning effort for Turn 1/2.")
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

    glossary_path = ROOT / "config" / "glossary.yaml"
    whatmk_provider = WhatMkReallySaidProvider(glossary_path=glossary_path)
    rss_provider = GooayeRssWhisperProvider(
        glossary_path=glossary_path,
        audio_dir=ROOT / "data" / "audio",
        whisper_model=args.whisper_model,
    )

    whatmk_refs = []
    rss_refs = []
    if args.source in ("auto", "whatmk"):
        try:
            whatmk_refs = whatmk_provider.list_available_episodes()
        except Exception as exc:
            if args.source == "whatmk":
                raise
            print(f"[WARN] whatmkreallysaid unavailable ({exc}); falling back to official SoundOn RSS.")
    if args.source in ("auto", "soundon"):
        rss_refs = rss_provider.list_available_episodes(limit=60)

    selected_provider: str
    target_ref = None
    if args.episode is None:
        latest_w = whatmk_refs[-1] if whatmk_refs else None
        latest_r = rss_refs[-1] if rss_refs else None
        if args.source == "whatmk":
            target_ref, selected_provider = latest_w, "whatmk"
        elif args.source == "soundon":
            target_ref, selected_provider = latest_r, "soundon"
        else:
            # Prefer whichever source has the newest episode; tie-break to instant whatmk text
            if latest_r and (not latest_w or latest_r.episode_number > latest_w.episode_number):
                target_ref, selected_provider = latest_r, "soundon"
            else:
                target_ref, selected_provider = latest_w, "whatmk"
    else:
        w_match = next((r for r in whatmk_refs if r.episode_number == args.episode), None)
        r_match = next((r for r in rss_refs if r.episode_number == args.episode), None)
        if args.source == "whatmk":
            target_ref, selected_provider = w_match, "whatmk"
        elif args.source == "soundon":
            target_ref, selected_provider = r_match, "soundon"
        else:
            if w_match is not None:
                target_ref, selected_provider = w_match, "whatmk"
            else:
                target_ref, selected_provider = r_match, "soundon"

    if target_ref is None:
        latest_avail = max(
            [r.episode_number for r in whatmk_refs] + [r.episode_number for r in rss_refs],
            default=0,
        )
        raise SystemExit(f"EP{args.episode or '?'} not found in selected source='{args.source}' (latest available: EP{latest_avail}).")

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
        if selected_provider == "soundon":
            print(f"[1/4] Fetching EP{ep_num} ({target_ref.title}) from official SoundOn RSS + faster-whisper ({args.whisper_model}) ...")
            ep = rss_provider.fetch_episode(target_ref, force_download=args.force, keep_audio=args.keep_audio)
        else:
            print(f"[1/4] Fetching EP{ep_num} from {target_ref.url} ...")
            ep = whatmk_provider.fetch_episode(target_ref)
        store.upsert_episode(ep)
        anchored_path.write_text(format_anchored_document(ep, include_sponsor=False), encoding="utf-8")
        title = ep.title
        published_date = ep.published_date
        source_url = ep.source_url
        print(f"      Saved {len(ep.paragraphs)} paragraphs ({ep.source_provider}) -> {anchored_path}")

    # Step 2: Run single-session AGY CLI analysis (resolved from config/models.yaml -> .env)
    policy = ModelPolicy.from_config(ROOT)
    t1_cfg = policy.resolve_task("gooaye.turn1", model_override=args.turn1_model, effort_override=args.effort)
    t2_cfg = policy.resolve_task("gooaye.turn2", model_override=args.turn2_model, effort_override=args.effort)
    t3_cfg = policy.resolve_task("gooaye.turn3", model_override=args.turn3_model)
    t1_model, t2_model, t3_model = t1_cfg.model, t2_cfg.model, t3_cfg.model
    themes_path = ROOT / "config" / "tw_themes.yaml"
    available_theme_names = [str(t["name"]) for t in load_tw_themes(themes_path)]

    print(
        f"[2/4] Running single-session AGY analysis "
        f"(turn1={t1_model}/{t1_cfg.effort}, turn2={t2_model}/{t2_cfg.effort}, community_check={not args.skip_community}) ..."
    )
    runner = AgyCliRunner(default_cwd=ROOT, default_effort=t1_cfg.effort, default_model=t1_model)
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
        effort=t1_cfg.effort,
        turn1_model=t1_model,
        turn2_model=t2_model,
        turn1_effort=t1_cfg.effort,
        turn2_effort=t2_cfg.effort,
        available_themes=available_theme_names,
    )

    # Step 3: 0-Token deterministic theme screening + Turn 3 decision-grade recommendations
    screening = screen_gooaye_candidates(
        analysis,
        db_path=ROOT / "data" / "stock_platform.db",
        themes_path=themes_path,
    )
    analysis["candidate_screening"] = screening
    report_dir = ROOT / "data" / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    if not args.skip_candidates and screening.get("candidates"):
        cand_packet_path = report_dir / f"ep{ep_num}_candidates_packet.json"
        cand_packet_path.write_text(json.dumps(screening, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"[3/4] Running Turn 3 candidate decision synthesis "
            f"(model={t3_model}/{t3_cfg.effort}, screened={len(screening['candidates'])} stocks across {len(screening['matched_themes'])} themes) ..."
        )
        ok3, msg3 = runner.check_quota(model_name=t3_model, min_five_hour_pct=10, min_weekly_pct=5)
        if ok3:
            cand_rec, t3_meta = analyst.run_candidate_turn(
                conversation_id=meta["conversation_id"],
                episode_number=ep_num,
                title=title,
                candidate_packet_path=cand_packet_path,
                model=t3_model,
                effort=t3_cfg.effort,
            )
            analysis["candidate_recommendations"] = cand_rec
            meta.update(t3_meta)
        else:
            print(f"      [QUOTA GUARD] Skipped Turn 3 candidate recommendations: {msg3}")
    elif not args.skip_candidates:
        print("[3/4] No matched Taiwan theme candidates found in SQLite; skipping Turn 3.")
    else:
        print("[3/4] Skipped Turn 3 (--skip-candidates).")

    # Step 4: Persist into SQLite & export JSON + Markdown + HTML report
    print("[4/4] Persisting analysis into SQLite and exporting reports ...")
    store.save_analysis(ep_num, analysis)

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
    if meta.get("turn3_seconds") is not None:
        t3_cache = (meta.get("turn3_usage") or {}).get("cache_read_tokens", 0)
        print(f"       Turn 3     : {meta['turn3_seconds']}s | model={meta.get('turn3_model')}/{meta.get('turn3_effort')} | cache_read={t3_cache}")
    print(f"       JSON Report: {json_path}")
    print(f"       MD Report  : {md_path}")
    print(f"       HTML Report: {html_path}")
    print(f"       Sections   : {[s['section_id'] + ':' + s['start_paragraph'] + '-' + s['end_paragraph'] for s in analysis['sections']]}")
    print(f"       Stock Items: {len(analysis['stock_analyses'])} saved to SQLite")


if __name__ == "__main__":
    main()
