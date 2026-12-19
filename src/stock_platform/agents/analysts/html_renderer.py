"""Interactive self-contained HTML report renderer for Phase 1 Gooaye 4-layer reports.

Embeds section-level unedited transcript paragraphs from SQLite so the reader can
read summaries first and expand any section's full original transcript with one click.
"""

from __future__ import annotations

import html
import json
from typing import Any


STANCE_META = {
    "bullish": ("偏多", "badge-bull"),
    "cautious_bullish": ("偏多謹慎", "badge-cbull"),
    "neutral": ("中性", "badge-neu"),
    "cautious_bearish": ("偏空謹慎", "badge-cbear"),
    "bearish": ("偏空", "badge-bear"),
    "mention_only": ("僅提及", "badge-neu"),
}

CATEGORY_META = {
    "macro": ("盤勢總經", "cat-macro"),
    "stock_industry": ("股票產業", "cat-stock"),
    "qa": ("QA雜談", "cat-qa"),
    "lifestyle": ("生活體悟", "cat-life"),
}


def _e(value: Any) -> str:
    return html.escape(str(value or ""))


def render_html_report(
    analysis: dict[str, Any],
    section_paragraphs: dict[str, list[dict[str, Any]]] | None = None,
    meta: dict[str, Any] | None = None,
) -> str:
    ep = analysis["episode_number"]
    title = _e(analysis.get("title", f"EP{ep}"))
    pub_date = _e(analysis.get("published_date", ""))
    source_url = _e(analysis.get("source_url", ""))
    summary = _e(analysis.get("executive_summary", ""))
    section_paragraphs = section_paragraphs or {}

    direct = [s for s in analysis.get("stock_analyses", []) if s.get("origin") == "direct_mention"]
    inferred = [s for s in analysis.get("stock_analyses", []) if s.get("origin") == "ai_inferred"]
    sections = analysis.get("sections", [])
    highlights = analysis.get("highlights", [])
    takeaways = analysis.get("investment_takeaways", [])
    cd = analysis.get("community_diff") or {}

    # Render Highlights
    highlights_html = "\n".join(f"<li>{_e(h)}</li>" for h in highlights)

    # Render Topic Sections with expandable raw transcript drawer
    section_cards: list[str] = []
    for sec in sections:
        sid = sec["section_id"]
        cat_label, cat_cls = CATEGORY_META.get(sec.get("category", ""), (sec.get("category", ""), "cat-qa"))
        bullets_html = "".join(f"<li>{_e(b)}</li>" for b in sec.get("summary_bullets", []))
        raw_paras = section_paragraphs.get(sid, [])
        raw_blocks: list[str] = []
        last_h = None
        for p in raw_paras:
            h = p.get("heading")
            if h and h != last_h:
                raw_blocks.append(f'<div class="raw-heading">{_e(h)}</div>')
                last_h = h
            body_html = _e(p.get("content", "")).replace("\n\n", "<br><br>").replace("\n", "<br>")
            raw_blocks.append(
                f'<div class="raw-para" id="para-{_e(p["paragraph_id"])}">'
                f'<span class="para-id">[{_e(p["paragraph_id"])}]</span> '
                f'<span class="para-text">{body_html}</span></div>'
            )

        raw_drawer = ""
        if raw_blocks:
            raw_drawer = f"""
            <details class="raw-drawer" id="drawer-{_e(sid)}">
              <summary>📖 展開完整原文（{_e(sec['start_paragraph'])}–{_e(sec['end_paragraph'])} · 共 {len(raw_paras)} 段）</summary>
              <div class="raw-content">
                {''.join(raw_blocks)}
              </div>
            </details>
            """

        section_cards.append(f"""
        <article class="section-card" id="sec-{_e(sid)}">
          <div class="sec-top">
            <div class="sec-title-group">
              <span class="sec-id">{_e(sid)}</span>
              <h3>{_e(sec['title'])}</h3>
            </div>
            <div class="sec-badges">
              <span class="cat-badge {cat_cls}">{_e(cat_label)}</span>
              <span class="range-badge">{_e(sec['start_paragraph'])}–{_e(sec['end_paragraph'])}</span>
            </div>
          </div>
          <ul class="sec-bullets">{bullets_html}</ul>
          {raw_drawer}
        </article>
        """)

    # Render Direct Stock Cards
    direct_rows: list[str] = []
    for item in direct:
        stance_label, stance_cls = STANCE_META.get(item.get("stance", ""), (item.get("stance", ""), "badge-neu"))
        ticker_html = f'<span class="ticker">{_e(item["ticker"])}</span>' if item.get("ticker") else ""
        triggers_html = "".join(f"<li>{_e(t)}</li>" for t in item.get("watch_triggers", []))
        sec_ref = _e(item.get("section_ref", ""))
        para_ref = _e(item.get("paragraph_ref", ""))
        quote = _e(item.get("evidence_quote", ""))
        direct_rows.append(f"""
        <div class="stock-card" data-stance="{_e(item.get('stance', ''))}">
          <div class="stock-head">
            <div>
              <h4>{_e(item['name'])} {ticker_html}</h4>
              <span class="market-tag">{_e(item.get('market', ''))}</span>
            </div>
            <div class="stock-right">
              <span class="stance-badge {stance_cls}">{_e(stance_label)}</span>
              <a class="ref-link" href="#sec-{sec_ref}" onclick="openSection('{sec_ref}')">{sec_ref} / {para_ref}</a>
            </div>
          </div>
          <p class="thesis">{_e(item['thesis'])}</p>
          {f'<blockquote class="quote">「{quote}」</blockquote>' if quote else ''}
          {f'<div class="triggers"><strong>觀察與風險：</strong><ul>{triggers_html}</ul></div>' if triggers_html else ''}
        </div>
        """)

    # Render AI-Inferred Candidate Cards
    inferred_cards: list[str] = []
    for item in inferred:
        stance_label, stance_cls = STANCE_META.get(item.get("stance", ""), (item.get("stance", ""), "badge-neu"))
        triggers_html = "".join(f"<li>{_e(t)}</li>" for t in item.get("watch_triggers", []))
        sec_ref = _e(item.get("section_ref", ""))
        para_ref = _e(item.get("paragraph_ref", ""))
        inferred_cards.append(f"""
        <div class="inferred-card">
          <div class="stock-head">
            <div>
              <span class="inferred-pill">AI 邏輯延伸 · 非主委原話點名</span>
              <h4>{_e(item['name'])}</h4>
            </div>
            <div class="stock-right">
              <span class="stance-badge {stance_cls}">{_e(stance_label)}</span>
              <a class="ref-link" href="#sec-{sec_ref}" onclick="openSection('{sec_ref}')">{sec_ref} / {para_ref}</a>
            </div>
          </div>
          <p class="thesis">{_e(item['thesis'])}</p>
          {f'<div class="triggers"><strong>驗證指標與風險：</strong><ul>{triggers_html}</ul></div>' if triggers_html else ''}
        </div>
        """)

    takeaways_html = "".join(f"<li>{_e(t)}</li>" for t in takeaways)

    # Render Layer 4 Community Diff
    agreements_html = "".join(f"<li>{_e(x)}</li>" for x in cd.get("agreements", []))
    additions_html = "".join(f"<li>{_e(x)}</li>" for x in cd.get("community_additions", []))
    discrepancies_html = "".join(f"<li>{_e(x)}</li>" for x in cd.get("discrepancies", []))
    sources_html = "".join(
        f'<li><span class="src-plat">{_e(s.get("platform", ""))}</span> '
        f'<a href="{_e(s.get("url", "#"))}" target="_blank" rel="noopener">{_e(s.get("title", ""))}</a></li>'
        for s in cd.get("sources", [])
    )

    # Render Layer 5: Turn 3 Theme-Matched Candidate Decision Recommendations
    cand_rec = analysis.get("candidate_recommendations") or {}
    layer5_html = ""
    if cand_rec.get("recommendations"):
        conv_labels = {"high": ("強共振", "stance-bullish"), "medium": ("部分驗證", "stance-cautious_bullish"), "watch": ("待觀察", "stance-neutral")}
        match_labels = {
            "direct_mention": "主委直接點名",
            "community_decoded": "社群解碼命中",
            "theme_resonance": "板塊量化共振",
        }
        rec_cards = []
        for rec in cand_rec["recommendations"]:
            cv_label, cv_cls = conv_labels.get(str(rec.get("conviction", "")), (str(rec.get("conviction", "")), "stance-neutral"))
            mt_label = match_labels.get(str(rec.get("match_type", "")), str(rec.get("match_type", "")))
            wt_html = "".join(f"<li>{_e(w)}</li>" for w in rec.get("watch_triggers") or [])
            rk_html = "".join(f"<li>{_e(r)}</li>" for r in rec.get("risks") or [])
            rec_cards.append(f"""
            <div class="stock-card">
              <div class="stock-head">
                <div>
                  <span class="inferred-pill">{_e(mt_label)} · {_e(rec.get('theme', ''))}</span>
                  <h4>{_e(rec.get('name', ''))} <span class="ticker-badge">{_e(rec.get('symbol', ''))}</span></h4>
                </div>
                <div class="stock-right">
                  <span class="stance-badge {cv_cls}">{_e(cv_label)}</span>
                  <span class="ref-link">{_e(rec.get('section_ref', ''))} / {_e(rec.get('paragraph_ref', ''))}</span>
                </div>
              </div>
              <p class="thesis"><strong>敘事邏輯：</strong>{_e(rec.get('rationale', ''))}</p>
              <p class="thesis"><strong>籌碼驗證：</strong>{_e(rec.get('chip_and_flow_check', ''))}</p>
              {f'<div class="triggers"><strong>觀察指標：</strong><ul>{wt_html}</ul></div>' if wt_html else ''}
              {f'<div class="triggers"><strong>風險提示：</strong><ul>{rk_html}</ul></div>' if rk_html else ''}
            </div>
            """)
        avoid_html = "".join(f"<li>{_e(x)}</li>" for x in cand_rec.get("avoid_or_wait") or [])
        avoid_block = f'<div class="takeaways-box" style="margin-top:16px;"><h3>⏳ 建議先觀望／籌碼尚未共振</h3><ul>{avoid_html}</ul></div>' if avoid_html else ""
        layer5_html = f"""
    <section id="layer5">
      <div class="sec-header">
        <div class="eyebrow">Layer 5 · Theme Resonance & Decision (Turn 3)</div>
        <h2>板塊共振與延伸標的精選</h2>
        <p>由 0-Token SQLite 籌碼初篩（外資／投信／融資／千張大戶）後，交由 <code>{_e(cand_rec.get('model') or 'decision')}</code>（effort: <code>{_e(cand_rec.get('effort') or 'medium')}</code>）綜合推薦。</p>
      </div>
      <div class="summary-box" style="margin-bottom:16px;">{_e(cand_rec.get('overview', ''))}</div>
      <div class="stock-grid">{"".join(rec_cards)}</div>
      {avoid_block}
    </section>
        """

    session_info = ""
    if meta:
        t3_part = f" · Turn 3: {_e(meta.get('turn3_seconds'))}s" if meta.get("turn3_seconds") is not None else ""
        session_info = (
            f"AGY Session: {_e(meta.get('conversation_id', ''))[:8]}... · "
            f"Turn 1: {_e(meta.get('turn1_seconds'))}s · Turn 2: {_e(meta.get('turn2_seconds'))}s{t3_part}"
        )

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>股癌 EP{ep} 四層深度情報報告｜{title}</title>
  <style>
    :root {{
      --bg: #f5f7fb;
      --surface: #ffffff;
      --surface-alt: #f0f4fa;
      --border: #dde5f0;
      --text: #152033;
      --muted: #5a6b82;
      --accent: #2563eb;
      --accent-soft: #dbeafe;
      --bull: #15803d;
      --bull-bg: #dcfce7;
      --cbull: #0f766e;
      --cbull-bg: #ccfbf1;
      --neu: #475569;
      --neu-bg: #e2e8f0;
      --cbear: #b45309;
      --cbear-bg: #fef3c7;
      --bear: #be123c;
      --bear-bg: #ffe4e6;
      --purple: #6d28d9;
      --purple-bg: #ede9fe;
      --shadow: 0 8px 24px rgba(15, 23, 42, 0.06);
    }}
    [data-theme="dark"] {{
      --bg: #0b1120;
      --surface: #111a2e;
      --surface-alt: #18233c;
      --border: #253453;
      --text: #e6edf7;
      --muted: #94a3b8;
      --accent: #60a5fa;
      --accent-soft: rgba(59, 130, 246, 0.2);
      --bull: #4ade80;
      --bull-bg: rgba(34, 197, 94, 0.18);
      --cbull: #2dd4bf;
      --cbull-bg: rgba(20, 184, 166, 0.18);
      --neu: #cbd5e1;
      --neu-bg: rgba(148, 163, 184, 0.2);
      --cbear: #fbbf24;
      --cbear-bg: rgba(245, 158, 11, 0.18);
      --bear: #fb7185;
      --bear-bg: rgba(244, 63, 94, 0.18);
      --purple: #c4b5fd;
      --purple-bg: rgba(139, 92, 246, 0.2);
      --shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", "Noto Sans TC", sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.7;
    }}
    .topbar {{
      position: sticky; top: 0; z-index: 40;
      backdrop-filter: blur(12px);
      background: color-mix(in srgb, var(--surface) 88%, transparent);
      border-bottom: 1px solid var(--border);
    }}
    .topbar-inner {{
      max-width: 1160px; margin: 0 auto; padding: 12px 24px;
      display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap;
    }}
    .brand {{ font-weight: 800; font-size: 15.5px; display: flex; align-items: center; gap: 8px; }}
    .ep-pill {{ background: var(--accent); color: #fff; font-size: 11.5px; padding: 2px 9px; border-radius: 999px; }}
    .nav {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .nav a {{
      color: var(--muted); text-decoration: none; font-size: 13.5px; font-weight: 600;
      padding: 6px 10px; border-radius: 8px;
    }}
    .nav a:hover {{ background: var(--surface-alt); color: var(--text); }}
    .btn {{
      border: 1px solid var(--border); background: var(--surface-alt); color: var(--text);
      padding: 6px 12px; border-radius: 8px; font-size: 13px; font-weight: 600; cursor: pointer;
    }}
    .container {{ max-width: 1160px; margin: 0 auto; padding: 28px 24px 80px; }}

    .hero {{
      background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 11%, var(--surface)), color-mix(in srgb, var(--purple) 9%, var(--surface)));
      border: 1px solid var(--border); border-radius: 20px; padding: 30px 32px; box-shadow: var(--shadow);
    }}
    .hero-meta {{ display: flex; gap: 12px; flex-wrap: wrap; font-size: 13px; color: var(--muted); margin-bottom: 10px; }}
    .hero-meta a {{ color: var(--accent); text-decoration: none; font-weight: 600; }}
    .hero h1 {{ font-size: clamp(24px, 3vw, 32px); line-height: 1.28; margin-bottom: 14px; }}
    .summary-box {{
      background: var(--surface); border-left: 4px solid var(--accent);
      border-radius: 10px; padding: 16px 18px; font-size: 14.8px; color: var(--text);
    }}
    .kpi-strip {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-top: 18px;
    }}
    .kpi {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px;
    }}
    .kpi .k {{ font-size: 11.5px; color: var(--muted); font-weight: 600; }}
    .kpi .v {{ font-size: 16px; font-weight: 800; margin-top: 2px; }}

    section {{ margin-top: 38px; scroll-margin-top: 76px; }}
    .sec-header {{ margin-bottom: 16px; }}
    .sec-header .eyebrow {{ font-size: 11.5px; font-weight: 800; letter-spacing: 0.08em; color: var(--accent); text-transform: uppercase; }}
    .sec-header h2 {{ font-size: 22px; margin-top: 2px; }}
    .sec-header p {{ color: var(--muted); font-size: 14px; margin-top: 3px; }}

    .card {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
      padding: 22px 24px; box-shadow: var(--shadow);
    }}
    .highlights-list {{ padding-left: 20px; }}
    .highlights-list li {{ margin-bottom: 10px; font-size: 14.8px; }}

    /* Layer 2: Topic Sections */
    .section-list {{ display: grid; gap: 16px; }}
    .section-card {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
      padding: 20px 22px; box-shadow: var(--shadow);
    }}
    .sec-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }}
    .sec-title-group {{ display: flex; align-items: center; gap: 10px; }}
    .sec-id {{
      background: var(--accent); color: #fff; font-weight: 800; font-size: 12.5px;
      padding: 3px 9px; border-radius: 8px;
    }}
    .sec-title-group h3 {{ font-size: 17px; }}
    .sec-badges {{ display: flex; gap: 8px; align-items: center; }}
    .cat-badge, .range-badge {{
      font-size: 12px; font-weight: 700; padding: 3px 9px; border-radius: 999px;
    }}
    .cat-macro {{ background: var(--accent-soft); color: var(--accent); }}
    .cat-stock {{ background: var(--bull-bg); color: var(--bull); }}
    .cat-qa {{ background: var(--purple-bg); color: var(--purple); }}
    .cat-life {{ background: var(--neu-bg); color: var(--neu); }}
    .range-badge {{ background: var(--surface-alt); border: 1px solid var(--border); color: var(--muted); font-family: Consolas, monospace; }}
    .sec-bullets {{ padding-left: 20px; font-size: 14.3px; color: var(--text); }}
    .sec-bullets li {{ margin-bottom: 6px; }}

    .raw-drawer {{
      margin-top: 14px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface-alt);
    }}
    .raw-drawer summary {{
      padding: 10px 14px; cursor: pointer; font-weight: 700; font-size: 13.5px; color: var(--accent);
      list-style: none; user-select: none;
    }}
    .raw-drawer[open] summary {{ border-bottom: 1px solid var(--border); }}
    .raw-content {{ padding: 14px 16px; max-height: 520px; overflow-y: auto; font-size: 14px; }}
    .raw-heading {{
      font-weight: 800; color: var(--accent); margin: 14px 0 8px; font-size: 14.5px;
      padding-bottom: 4px; border-bottom: 1px dashed var(--border);
    }}
    .raw-heading:first-child {{ margin-top: 0; }}
    .raw-para {{ margin-bottom: 12px; line-height: 1.75; }}
    .para-id {{
      font-family: Consolas, monospace; font-size: 12px; font-weight: 800;
      color: var(--purple); background: var(--purple-bg); padding: 1px 6px; border-radius: 5px; margin-right: 4px;
    }}

    /* Layer 3: Stock Analysis */
    .filter-bar {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }}
    .filter-btn {{
      border: 1px solid var(--border); background: var(--surface); color: var(--muted);
      padding: 6px 12px; border-radius: 999px; font-size: 13px; font-weight: 600; cursor: pointer;
    }}
    .filter-btn.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}

    .stock-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; }}
    .stock-card, .inferred-card {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
      padding: 18px 20px; box-shadow: var(--shadow);
    }}
    .inferred-card {{ border-left: 4px solid var(--purple); }}
    .inferred-pill {{
      display: inline-block; font-size: 11px; font-weight: 700;
      background: var(--purple-bg); color: var(--purple); padding: 2px 8px; border-radius: 999px; margin-bottom: 6px;
    }}
    .stock-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; margin-bottom: 10px; }}
    .stock-head h4 {{ font-size: 16.5px; }}
    .ticker {{
      font-family: Consolas, monospace; font-size: 12.5px; background: var(--surface-alt);
      border: 1px solid var(--border); padding: 1px 7px; border-radius: 6px; margin-left: 4px; color: var(--accent);
    }}
    .market-tag {{ font-size: 11.5px; color: var(--muted); font-weight: 700; }}
    .stock-right {{ display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }}
    .stance-badge {{ font-size: 12px; font-weight: 800; padding: 3px 10px; border-radius: 999px; white-space: nowrap; }}
    .badge-bull {{ background: var(--bull-bg); color: var(--bull); }}
    .badge-cbull {{ background: var(--cbull-bg); color: var(--cbull); }}
    .badge-neu {{ background: var(--neu-bg); color: var(--neu); }}
    .badge-cbear {{ background: var(--cbear-bg); color: var(--cbear); }}
    .badge-bear {{ background: var(--bear-bg); color: var(--bear); }}
    .ref-link {{ font-family: Consolas, monospace; font-size: 11.5px; color: var(--accent); text-decoration: none; }}
    .ref-link:hover {{ text-decoration: underline; }}
    .thesis {{ font-size: 14px; margin-bottom: 10px; }}
    .quote {{
      font-size: 13px; color: var(--muted); background: var(--surface-alt);
      border-left: 3px solid var(--border); padding: 8px 12px; border-radius: 6px; margin-bottom: 10px;
    }}
    .triggers {{ font-size: 13.2px; color: var(--muted); }}
    .triggers ul {{ padding-left: 18px; margin-top: 4px; }}
    .triggers li {{ margin-bottom: 3px; }}

    .takeaways-box {{
      margin-top: 20px; background: var(--surface); border: 1px solid var(--border);
      border-left: 4px solid var(--cbull); border-radius: 14px; padding: 18px 22px; box-shadow: var(--shadow);
    }}
    .takeaways-box h3 {{ font-size: 16.5px; margin-bottom: 10px; }}
    .takeaways-box ul {{ padding-left: 20px; font-size: 14.2px; }}
    .takeaways-box li {{ margin-bottom: 7px; }}

    /* Layer 4: Community Diff */
    .diff-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 16px; }}
    .diff-box {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
      padding: 18px 20px; box-shadow: var(--shadow);
    }}
    .diff-box.agree {{ border-top: 4px solid var(--bull); }}
    .diff-box.add {{ border-top: 4px solid var(--accent); }}
    .diff-box.warn {{ border-top: 4px solid var(--bear); }}
    .diff-box h3 {{ font-size: 16px; margin-bottom: 10px; }}
    .diff-box ul {{ padding-left: 18px; font-size: 13.8px; }}
    .diff-box li {{ margin-bottom: 8px; }}

    .sources-box {{ margin-top: 16px; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 16px 20px; }}
    .sources-box h4 {{ font-size: 14px; margin-bottom: 8px; color: var(--muted); }}
    .sources-box ul {{ list-style: none; font-size: 13.3px; }}
    .sources-box li {{ margin-bottom: 6px; }}
    .sources-box a {{ color: var(--accent); text-decoration: none; }}
    .sources-box a:hover {{ text-decoration: underline; }}
    .src-plat {{
      display: inline-block; font-size: 11px; font-weight: 700; text-transform: uppercase;
      background: var(--surface-alt); border: 1px solid var(--border); padding: 1px 7px; border-radius: 6px; margin-right: 6px;
    }}

    .footer {{ margin-top: 52px; text-align: center; font-size: 12.5px; color: var(--muted); }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <span class="ep-pill">EP{ep}</span>
        <span>股癌四層深度情報報告</span>
      </div>
      <nav class="nav">
        <a href="#layer1">1. 摘要 Highlight</a>
        <a href="#layer2">2. 分段與原文</a>
        <a href="#layer3">3. 股票與標的</a>
        <a href="#layer4">4. 社群比對勘誤</a>
      </nav>
      <button class="btn" id="themeBtn" type="button">切換深色模式</button>
    </div>
  </header>

  <main class="container">
    <div class="hero">
      <div class="hero-meta">
        <span>📅 日期：{pub_date}</span>
        <span>🔗 <a href="{source_url}" target="_blank" rel="noopener">whatmkreallysaid.com 原文頁</a></span>
        {f'<span>🤖 {session_info}</span>' if session_info else ''}
      </div>
      <h1>{title}</h1>
      <div class="summary-box">{summary}</div>
      <div class="kpi-strip">
        <div class="kpi"><div class="k">主題分段</div><div class="v">{len(sections)} 段（可展開原文）</div></div>
        <div class="kpi"><div class="k">主委直接點名</div><div class="v">{len(direct)} 檔／族群</div></div>
        <div class="kpi"><div class="k">AI 邏輯延伸方向</div><div class="v">{len(inferred)} 組研究方向</div></div>
        <div class="kpi"><div class="k">社群覆蓋 / Threads</div><div class="v">{_e(cd.get('coverage', 'n/a'))} / {_e(cd.get('threads_coverage', 'n/a'))}</div></div>
      </div>
    </div>

    <section id="layer1">
      <div class="sec-header">
        <div class="eyebrow">Layer 1 · Executive Highlights</div>
        <h2>重點 Highlight（30 秒掃描）</h2>
      </div>
      <div class="card">
        <ul class="highlights-list">{highlights_html}</ul>
      </div>
    </section>

    <section id="layer2">
      <div class="sec-header">
        <div class="eyebrow">Layer 2 · Topic Sections ↔ Original Transcript</div>
        <h2>主題分段導覽（點擊「展開完整原文」直接看未改寫逐字稿）</h2>
        <p>每段已綁定 SQLite 段落錨點 <code>[Pxx–Pyy]</code>，看完摘要想查證原話一秒展開。</p>
      </div>
      <div class="section-list">
        {''.join(section_cards)}
      </div>
    </section>

    <section id="layer3">
      <div class="sec-header">
        <div class="eyebrow">Layer 3 · Stock &amp; Thesis Deep Dive</div>
        <h2>股票重點分析與潛在投資標的整理</h2>
        <p>嚴格區分「主委直接點名」與「依逐字稿邏輯延伸研究」，點擊右側段落編號可直接跳回對應原文。</p>
      </div>

      <h3 style="font-size:17px; margin-bottom:10px;">A. 主委直接點名標的（{len(direct)}）</h3>
      <div class="filter-bar" id="stanceFilter">
        <button class="filter-btn active" data-filter="all" type="button">全部 ({len(direct)})</button>
        <button class="filter-btn" data-filter="bullish" type="button">偏多</button>
        <button class="filter-btn" data-filter="cautious_bullish" type="button">偏多謹慎</button>
        <button class="filter-btn" data-filter="neutral" type="button">中性</button>
        <button class="filter-btn" data-filter="cautious_bearish" type="button">偏空謹慎</button>
      </div>
      <div class="stock-grid" id="directGrid">
        {''.join(direct_rows)}
      </div>

      <h3 style="font-size:17px; margin:26px 0 12px;">B. 依邏輯延伸之潛在候選方向（⚠️ 非主委原話點名）</h3>
      <div class="stock-grid">
        {''.join(inferred_cards)}
      </div>

      <div class="takeaways-box">
        <h3>C. 研究筆記與觀察清單（個人研究參考，非投資建議）</h3>
        <ul>{takeaways_html}</ul>
      </div>
    </section>

    <section id="layer4">
      <div class="sec-header">
        <div class="eyebrow">Layer 4 · Community Cross-Check</div>
        <h2>網路社群討論一致性比對與原文勘誤</h2>
        <p>由同一個 AGY Session 於 Turn 2 搜尋外部討論，對照層面 3 與逐字稿 <code>[Pxx]</code> 抓出共識、補充與勘誤。</p>
      </div>

      <div class="diff-grid">
        <div class="diff-box agree">
          <h3>✅ 一致共識</h3>
          <ul>{agreements_html}</ul>
        </div>
        <div class="diff-box add">
          <h3>🔍 社群額外補充／解碼</h3>
          <ul>{additions_html}</ul>
        </div>
        <div class="diff-box warn">
          <h3>⚠️ 分歧與原文勘誤</h3>
          <ul>{discrepancies_html}</ul>
        </div>
      </div>

      <div class="sources-box">
        <h4>查核參考來源（查核時間：{_e(cd.get('checked_at', ''))}）</h4>
        <ul>{sources_html}</ul>
      </div>
    </section>
    {layer5_html}

    <div class="footer">
      本報告由本地 Stock Platform × AGY Single-Session Pipeline 自動生成 · 僅供個人學習研究，不構成任何投資建議。
    </div>
  </main>

  <script>
    const themeBtn = document.getElementById("themeBtn");
    const savedTheme = localStorage.getItem("sp_theme") || "light";
    document.documentElement.setAttribute("data-theme", savedTheme);
    themeBtn.textContent = savedTheme === "dark" ? "切換淺色模式" : "切換深色模式";
    themeBtn.addEventListener("click", () => {{
      const dark = document.documentElement.getAttribute("data-theme") === "dark";
      const next = dark ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("sp_theme", next);
      themeBtn.textContent = dark ? "切換深色模式" : "切換淺色模式";
    }});

    function openSection(sid) {{
      const drawer = document.getElementById("drawer-" + sid);
      if (drawer) drawer.open = true;
    }}

    const filterBtns = document.querySelectorAll(".filter-btn");
    const stockCards = document.querySelectorAll("#directGrid .stock-card");
    filterBtns.forEach(btn => {{
      btn.addEventListener("click", () => {{
        filterBtns.forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        const f = btn.dataset.filter;
        stockCards.forEach(card => {{
          card.style.display = (f === "all" || card.dataset.stance === f) ? "" : "none";
        }});
      }});
    }});
  </script>
</body>
</html>
"""
