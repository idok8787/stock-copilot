"""CLI helper to fetch the latest Gooaye episode from whatmkreallysaid.com into SQLite."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.collectors.whatmkreallysaid import (  # noqa: E402
    WhatMkReallySaidProvider,
    format_anchored_document,
)
from stock_platform.storage.gooaye_db import GooayeStore  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch latest Gooaye episode(s) into local SQLite.")
    parser.add_argument("--episode", type=int, default=None, help="Specific episode number (default: latest).")
    parser.add_argument("--force", action="store_true", help="Refetch even if already stored in SQLite.")
    args = parser.parse_args()

    provider = WhatMkReallySaidProvider(glossary_path=ROOT / "config" / "glossary.yaml")
    store = GooayeStore(db_path=ROOT / "data" / "stock_platform.db")

    refs = provider.list_available_episodes()
    if not refs:
        raise SystemExit("No episodes found in sitemap.xml")

    target_ref = refs[-1] if args.episode is None else next((r for r in refs if r.episode_number == args.episode), None)
    if target_ref is None:
        raise SystemExit(f"Episode EP{args.episode} not found in sitemap.xml (latest is EP{refs[-1].episode_number})")

    if store.has_episode(target_ref.episode_number) and not args.force:
        print(f"[SKIP] EP{target_ref.episode_number} already in SQLite (use --force to refetch).")
    else:
        ep = provider.fetch_episode(target_ref)
        store.upsert_episode(ep)
        out_dir = ROOT / "data" / "transcripts"
        out_dir.mkdir(parents=True, exist_ok=True)
        anchored_path = out_dir / f"ep{ep.episode_number}_anchored.md"
        anchored_doc = format_anchored_document(ep, include_sponsor=False)
        anchored_path.write_text(anchored_doc, encoding="utf-8")

        non_sponsor = [p for p in ep.paragraphs if not p.is_sponsor]
        sponsor = [p for p in ep.paragraphs if p.is_sponsor]
        print(f"[OK] Fetched EP{ep.episode_number}: {ep.title} ({ep.published_date})")
        print(f"     Total chars (cleaned): {len(ep.cleaned_transcript)}")
        print(f"     Paragraph anchors: {len(ep.paragraphs)} total ({len(non_sponsor)} content, {len(sponsor)} sponsor skipped in prompt)")
        print(f"     Saved anchored file: {anchored_path}")
        print(f"     Saved SQLite DB: {ROOT / 'data' / 'stock_platform.db'}")


if __name__ == "__main__":
    main()
