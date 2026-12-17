"""Generate an interactive self-contained HTML report (with expandable raw transcript) for any analyzed episode."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.agents.analysts.html_renderer import render_html_report  # noqa: E402
from stock_platform.storage.gooaye_db import GooayeStore  # noqa: E402


def build_episode_html(episode_number: int) -> Path:
    store = GooayeStore(db_path=ROOT / "data" / "stock_platform.db")
    json_path = ROOT / "data" / "reports" / f"ep{episode_number}_analysis.json"
    if not json_path.exists():
        raise SystemExit(f"Analysis JSON not found: {json_path}")

    analysis = json.loads(json_path.read_text(encoding="utf-8"))
    section_paragraphs: dict[str, list[dict]] = {}
    for sec in analysis.get("sections", []):
        sid = sec["section_id"]
        section_paragraphs[sid] = store.get_paragraph_range(
            episode_number,
            sec["start_paragraph"],
            sec["end_paragraph"],
        )

    out_path = ROOT / "data" / "reports" / f"ep{episode_number}_report.html"
    out_path.write_text(
        render_html_report(analysis, section_paragraphs=section_paragraphs),
        encoding="utf-8",
    )
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Render interactive HTML report for an analyzed Gooaye episode.")
    parser.add_argument("--episode", type=int, required=True, help="Episode number (e.g. 710).")
    args = parser.parse_args()
    out = build_episode_html(args.episode)
    print(f"[OK] Generated interactive HTML report: {out}")


if __name__ == "__main__":
    main()
