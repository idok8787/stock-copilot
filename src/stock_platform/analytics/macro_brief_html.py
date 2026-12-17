"""Interactive self-contained HTML & Markdown dashboard for Phase 4 Daily Macro & Fed Brief."""

from __future__ import annotations

import html
from typing import Any


REGIME_META = {
    "risk_on": ("🟢 Risk-On（偏多進攻環境）", "reg-on"),
    "cautious_mixed": ("🟡 Cautious（多空分歧・嚴控部位）", "reg-mid"),
    "risk_off": ("🔴 Risk-Off（避險防禦優先）", "reg-off"),
}

GRADE_META = {
    "A": ("Grade A · 官方證實", "g-A"),
    "B": ("Grade B · 多源交叉", "g-B"),
    "C": ("Grade C · 未證實傳聞", "g-C"),
}

IMPACT_META = {
    "bullish": ("偏多利多", "imp-bull"),
    "bearish": ("偏空利空", "imp-bear"),
    "mixed": ("多空交錯", "imp-mix"),
    "neutral": ("中性觀察", "imp-neu"),
}

CAT_LABELS = {
    "fed_policy": "Fed 政策",
    "macro_data": "總經數據",
    "ai_semi": "AI / 半導體",
    "geopolitics": "地緣政治",
    "taiwan_market": "台股焦點",
}


def _e(v: Any) -> str:
    return html.escape(str(v or ""))


def _fmt_s(v: float | None, sfx: str = "", d: int = 2) -> str:
    if v is None:
        return "-"
    return f"{'+' if v > 0 else ''}{v:.{d}f}{sfx}"


def _chg_cls(v: float, invert: bool = False) -> str:
    """Taiwan convention: red=up, green=down. For VIX/Yield, up is visually amber/risk."""
    if v == 0:
        return "flat"
    if invert:
        return "warn-up" if v > 0 else "cool-down"
    return "tw-up" if v > 0 else "tw-down"


def render_macro_brief_html(
    *,
    brief_date: str,
    market_snapshot: list[dict[str, Any]],
    raw_feed: dict[str, Any],
    brief: dict[str, Any],
    meta: dict[str, Any] | None = None,
) -> str:
    reg_lbl, reg_cls = REGIME_META.get(brief.get("market_regime", ""), ("🟡 觀察", "reg-mid"))

    # Macro Market KPI cards
    kpi_cards = []
    for m in market_snapshot:
        inv = m["kind"] in ("vol", "yield")
        cls = _chg_cls(m["pct_change"], invert=inv)
        val_str = f"{m['close']:,.3f}" if m["kind"] in ("yield", "fx") else f"{m['close']:,.2f}"
        kpi_cards.append(f"""
        <div class="kpi-card">
          <div class="k">{_e(m['label'])}</div>
          <div class="v {cls}">{val_str}</div>
          <div class="sub {cls}">1日 {_fmt_s(m['pct_change'], '%')} ｜ 5日 {_fmt_s(m['pct_5d'], '%')}</div>
        </div>
        """)

    # Event cards
    events = brief.get("verified_events", [])
    ev_cards = []
    for ev in events:
        g_lbl, g_cls = GRADE_META.get(ev["grade"], ("Grade ?", "g-C"))
        i_lbl, i_cls = IMPACT_META.get(ev["impact"], (ev["impact"], "imp-neu"))
        cat_lbl = CAT_LABELS.get(ev["category"], ev["category"])
        themes_html = "".join(f'<span class="theme-chip">{_e(t)}</span>' for t in ev.get("affected_tw_themes", []))
        srcs_html = "".join(
            f'<a class="src-link" href="{_e(s["url"])}" target="_blank" rel="noopener">{_e(s["name"])} ↗</a>'
            for s in ev.get("sources", [])
        )
        ev_cards.append(f"""
        <article class="event-card" data-grade="{_e(ev['grade'])}">
          <div class="ev-top">
            <div class="ev-badges">
              <span class="grade-pill {g_cls}">{g_lbl}</span>
              <span class="cat-pill">{_e(cat_lbl)}</span>
              <span class="imp-pill {i_cls}">{i_lbl}</span>
            </div>
            <span class="ev-id">{_e(ev['event_id'])}</span>
          </div>
          <h3>{_e(ev['title'])}</h3>
          <div class="ev-row"><strong>核心事實</strong><p>{_e(ev['verified_fact'])}</p></div>
          <div class="ev-row"><strong>預期落差</strong><p>{_e(ev['expectation_gap'])}</p></div>
          <div class="ev-row"><strong>查核依據</strong><p class="muted">{_e(ev['verification_note'])}</p></div>
          <div class="ev-foot">
            <div class="themes-wrap">{themes_html}</div>
            <div class="srcs-wrap">{srcs_html}</div>
          </div>
        </article>
        """)

    # Filtered Noise drawer rows
    noise_rows = "".join(
        f'<tr><td><code>{_e(n["item_id"])}</code></td><td>{_e(n["headline"])}</td><td class="muted">{_e(n["reason"])}</td></tr>'
        for n in brief.get("filtered_noise", [])
    )

    # TW Sector Impacts
    tw_imp_cards = []
    for t in brief.get("tw_sector_impacts", []):
        d = t.get("direction", "watch")
        d_lbl = {"positive": "🔴 偏多受惠", "negative": "🟢 偏空承壓", "watch": "🟡 觀察分化"}.get(d, d)
        tw_imp_cards.append(f"""
        <div class="imp-card dir-{_e(d)}">
          <div class="imp-top"><strong>{_e(t['theme'])}</strong><span>{d_lbl}</span></div>
          <p>{_e(t['reason'])}</p>
        </div>
        """)

    # Calendar rows
    cal_rows = "".join(
        f'<tr><td><strong>{_e(c["date"])}</strong></td>'
        f'<td><span class="cal-imp cal-{_e(c["importance"])}">{"🔥 重磅" if c["importance"]=="high" else "留意"}</span> {_e(c["event"])}</td>'
        f'<td>{_e(c["watch_focus"])}</td></tr>'
        for c in brief.get("upcoming_calendar", [])
    )

    sess_txt = f"AGY Session: {_e(meta['conversation_id'][:8])}... ({meta['duration_seconds']}s)" if meta else ""

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>每日總經與 Fed 去雜訊早報｜{_e(brief_date)}</title>
  <style>
    :root {{
      --bg: #f4f7fb; --surface: #ffffff; --surface-alt: #eef3fa; --border: #dce4f0;
      --text: #152033; --muted: #5a6b82; --accent: #2563eb; --accent-soft: #dbeafe;
      --tw-up: #dc2626; --tw-up-bg: #fee2e2; --tw-down: #15803d; --tw-down-bg: #dcfce7;
      --amber: #b45309; --amber-bg: #fef3c7; --purple: #6d28d9; --purple-bg: #ede9fe;
      --shadow: 0 8px 24px rgba(15,23,42,.06);
    }}
    [data-theme="dark"] {{
      --bg: #0a101f; --surface: #111a2e; --surface-alt: #17233b; --border: #243352;
      --text: #e6edf7; --muted: #94a3b8; --accent: #60a5fa; --accent-soft: rgba(59,130,246,.2);
      --tw-up: #f87171; --tw-up-bg: rgba(239,68,68,.18); --tw-down: #4ade80; --tw-down-bg: rgba(34,197,94,.18);
      --amber: #fbbf24; --amber-bg: rgba(245,158,11,.18); --purple: #c4b5fd; --purple-bg: rgba(139,92,246,.2);
      --shadow: 0 10px 28px rgba(0,0,0,.35);
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", "Noto Sans TC", sans-serif; background: var(--bg); color: var(--text); line-height: 1.66; }}
    .topbar {{ position: sticky; top: 0; z-index: 40; backdrop-filter: blur(12px); background: color-mix(in srgb, var(--surface) 90%, transparent); border-bottom: 1px solid var(--border); }}
    .topbar-inner {{ max-width: 1220px; margin: 0 auto; padding: 12px 24px; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }}
    .brand {{ font-weight: 800; font-size: 15.5px; display: flex; align-items: center; gap: 8px; }}
    .pill-head {{ background: var(--accent); color: #fff; font-size: 11.5px; padding: 2px 9px; border-radius: 999px; }}
    .nav {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .nav a {{ color: var(--muted); text-decoration: none; font-size: 13.5px; font-weight: 600; padding: 6px 10px; border-radius: 8px; }}
    .nav a:hover {{ background: var(--surface-alt); color: var(--text); }}
    .btn {{ border: 1px solid var(--border); background: var(--surface-alt); color: var(--text); padding: 6px 12px; border-radius: 8px; font-size: 13px; font-weight: 700; cursor: pointer; }}
    .container {{ max-width: 1220px; margin: 0 auto; padding: 24px 24px 80px; }}

    .tw-up {{ color: var(--tw-up); }} .tw-down {{ color: var(--tw-down); }}
    .warn-up {{ color: var(--amber); }} .cool-down {{ color: var(--accent); }}
    .flat, .muted {{ color: var(--muted); }}

    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 20px; }}
    .kpi-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; box-shadow: var(--shadow); }}
    .kpi-card .k {{ font-size: 11.5px; color: var(--muted); font-weight: 700; }}
    .kpi-card .v {{ font-size: 18px; font-weight: 800; margin-top: 2px; font-variant-numeric: tabular-nums; }}
    .kpi-card .sub {{ font-size: 11.5px; margin-top: 2px; font-variant-numeric: tabular-nums; }}

    .hero {{ background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 11%, var(--surface)), color-mix(in srgb, var(--purple) 9%, var(--surface))); border: 1px solid var(--border); border-radius: 18px; padding: 24px 28px; box-shadow: var(--shadow); }}
    .regime-pill {{ display: inline-block; font-size: 12.5px; font-weight: 800; padding: 4px 12px; border-radius: 999px; margin-bottom: 10px; }}
    .reg-on {{ background: var(--tw-up-bg); color: var(--tw-up); }}
    .reg-mid {{ background: var(--amber-bg); color: var(--amber); }}
    .reg-off {{ background: var(--tw-down-bg); color: var(--tw-down); }}
    .hero h1 {{ font-size: 24px; margin-bottom: 10px; }}
    .summary-box {{ background: var(--surface); border-left: 4px solid var(--accent); border-radius: 10px; padding: 14px 16px; font-size: 14.6px; }}
    .funnel-strip {{ display: flex; gap: 16px; flex-wrap: wrap; margin-top: 12px; font-size: 12.8px; color: var(--muted); }}

    section {{ margin-top: 34px; scroll-margin-top: 76px; }}
    .sec-header {{ margin-bottom: 14px; }}
    .sec-header .eyebrow {{ font-size: 11.5px; font-weight: 800; letter-spacing: 0.08em; color: var(--accent); text-transform: uppercase; }}
    .sec-header h2 {{ font-size: 21px; margin-top: 2px; }}

    .filter-bar {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }}
    .filter-btn {{ border: 1px solid var(--border); background: var(--surface); color: var(--muted); padding: 6px 13px; border-radius: 999px; font-size: 13px; font-weight: 700; cursor: pointer; }}
    .filter-btn.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}

    .event-list {{ display: grid; gap: 16px; }}
    .event-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 18px 22px; box-shadow: var(--shadow); }}
    .ev-top {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }}
    .ev-badges {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .ev-id {{ font-family: Consolas, monospace; font-size: 12px; color: var(--muted); }}
    .grade-pill, .cat-pill, .imp-pill {{ font-size: 11.5px; font-weight: 800; padding: 2px 9px; border-radius: 999px; }}
    .g-A {{ background: var(--tw-down-bg); color: var(--tw-down); }}
    .g-B {{ background: var(--accent-soft); color: var(--accent); }}
    .g-C {{ background: var(--amber-bg); color: var(--amber); }}
    .cat-pill {{ background: var(--surface-alt); color: var(--muted); border: 1px solid var(--border); }}
    .imp-bull {{ background: var(--tw-up-bg); color: var(--tw-up); }}
    .imp-bear {{ background: var(--tw-down-bg); color: var(--tw-down); }}
    .imp-mix {{ background: var(--purple-bg); color: var(--purple); }}
    .imp-neu {{ background: var(--surface-alt); color: var(--muted); }}
    .event-card h3 {{ font-size: 17.5px; margin-bottom: 10px; }}
    .ev-row {{ display: grid; grid-template-columns: 76px 1fr; gap: 10px; margin-bottom: 7px; font-size: 14px; }}
    .ev-row strong {{ font-size: 12.5px; color: var(--muted); padding-top: 2px; }}
    .ev-foot {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-top: 12px; padding-top: 10px; border-top: 1px dashed var(--border); }}
    .theme-chip {{ display: inline-block; font-size: 11.8px; font-weight: 700; background: var(--accent-soft); color: var(--accent); padding: 2px 9px; border-radius: 999px; margin-right: 5px; }}
    .src-link {{ font-size: 12.2px; color: var(--accent); text-decoration: none; margin-left: 10px; font-weight: 600; }}
    .src-link:hover {{ text-decoration: underline; }}

    .imp-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 14px; }}
    .imp-card {{ background: var(--surface); border: 1px solid var(--border); border-left: 4px solid var(--border); border-radius: 12px; padding: 14px 16px; box-shadow: var(--shadow); font-size: 13.6px; }}
    .dir-positive {{ border-left-color: var(--tw-up); }}
    .dir-negative {{ border-left-color: var(--tw-down); }}
    .dir-watch {{ border-left-color: var(--amber); }}
    .imp-top {{ display: flex; justify-content: space-between; margin-bottom: 6px; }}

    .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; box-shadow: var(--shadow); }}
    details.noise-box {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; box-shadow: var(--shadow); }}
    details.noise-box summary {{ padding: 15px 20px; cursor: pointer; font-weight: 800; font-size: 15px; color: var(--muted); }}
    .table-wrap {{ overflow-x: auto; padding: 0 18px 16px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; }}
    th, td {{ padding: 9px 10px; border-bottom: 1px solid var(--border); text-align: left; }}
    th {{ font-size: 12px; color: var(--muted); background: var(--surface-alt); }}
    .cal-imp {{ font-size: 11px; font-weight: 800; padding: 2px 7px; border-radius: 6px; margin-right: 6px; }}
    .cal-high {{ background: var(--tw-up-bg); color: var(--tw-up); }}
    .cal-medium {{ background: var(--surface-alt); color: var(--muted); }}
    .footer {{ margin-top: 48px; text-align: center; font-size: 12.5px; color: var(--muted); }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <span class="pill-head">{_e(brief_date)}</span>
        <span>每日總經與 Fed 去雜訊查證早報</span>
      </div>
      <nav class="nav">
        <a href="#events">查證事件 ({len(events)})</a>
        <a href="#tw-impact">台股板塊連動</a>
        <a href="#calendar">未來行事曆</a>
        <a href="#noise">已過濾雜訊</a>
      </nav>
      <button class="btn" id="themeBtn" type="button">切換深色模式</button>
    </div>
  </header>

  <main class="container">
    <div class="kpi-grid">{''.join(kpi_cards)}</div>

    <div class="hero">
      <span class="regime-pill {reg_cls}">{reg_lbl} · {_e(brief.get('regime_label', ''))}</span>
      <h1>今日總經與市場定調</h1>
      <div class="summary-box">{_e(brief.get('executive_summary', ''))}</div>
      <div class="funnel-strip">
        <span>📥 原始採集：{raw_feed.get('raw_count', 0)} 篇</span>
        <span>🧹 規則初篩去重後：{raw_feed.get('deduped_count', 0)} 篇（濾除 {raw_feed.get('dropped_duplicates', 0)} 篇重複）</span>
        <span>✅ 濃縮查證事件：{len(events)} 件</span>
        <span>🗑️ 明確剔除雜訊：{len(brief.get('filtered_noise', []))} 則</span>
        <span>{sess_txt}</span>
      </div>
    </div>

    <section id="events">
      <div class="sec-header">
        <div class="eyebrow">01 · Fact-Checked Event Clusters</div>
        <h2>去雜訊與可信度分級事件（Grade A / B / C）</h2>
      </div>
      <div class="filter-bar" id="gradeFilter">
        <button class="filter-btn active" data-g="all" type="button">全部 ({len(events)})</button>
        <button class="filter-btn" data-g="A" type="button">🟢 Grade A 官方證實</button>
        <button class="filter-btn" data-g="B" type="button">🔵 Grade B 多源交叉</button>
        <button class="filter-btn" data-g="C" type="button">🟠 Grade C 傳聞警戒</button>
      </div>
      <div class="event-list">{''.join(ev_cards)}</div>
    </section>

    <section id="tw-impact">
      <div class="sec-header">
        <div class="eyebrow">02 · Taiwan Sector Impact Map</div>
        <h2>對台股細分板塊的連動影響</h2>
      </div>
      <div class="imp-grid">{''.join(tw_imp_cards)}</div>
    </section>

    <section id="calendar">
      <div class="sec-header">
        <div class="eyebrow">03 · Upcoming Macro Calendar</div>
        <h2>未來 7–14 天重大總經與市場事件提醒</h2>
      </div>
      <div class="card">
        <div class="table-wrap" style="padding:0;">
          <table>
            <thead><tr><th>日期</th><th>事件</th><th>觀察重點</th></tr></thead>
            <tbody>{cal_rows}</tbody>
          </table>
        </div>
      </div>
    </section>

    <section id="noise">
      <details class="noise-box">
        <summary>🗑️ 今日已主動過濾的雜訊、重複炒作與標題黨（點擊展開 {len(brief.get('filtered_noise', []))} 則）</summary>
        <div class="table-wrap">
          <table>
            <thead><tr><th>ID</th><th>原始標題</th><th>系統剔除原因</th></tr></thead>
            <tbody>{noise_rows}</tbody>
          </table>
        </div>
      </details>
    </section>

    <div class="footer">
      資料來源：Federal Reserve Official RSS · CNBC · Google News · Yahoo 奇摩財經 · Yahoo Finance Macro Pricing · 僅供個人研究參考。
    </div>
  </main>

  <script>
    const themeBtn = document.getElementById("themeBtn");
    themeBtn.addEventListener("click", () => {{
      const dark = document.documentElement.getAttribute("data-theme") === "dark";
      document.documentElement.setAttribute("data-theme", dark ? "light" : "dark");
      themeBtn.textContent = dark ? "切換深色模式" : "切換淺色模式";
    }});
    document.querySelectorAll("#gradeFilter .filter-btn").forEach(btn => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll("#gradeFilter .filter-btn").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        const g = btn.dataset.g;
        document.querySelectorAll(".event-card").forEach(card => {{
          card.style.display = (g === "all" || card.dataset.grade === g) ? "" : "none";
        }});
      }});
    }});
  </script>
</body>
</html>
"""


def render_macro_brief_markdown(
    *,
    brief_date: str,
    market_snapshot: list[dict[str, Any]],
    brief: dict[str, Any],
) -> str:
    lines = [
        f"# 🌐 每日總經與 Fed 去雜訊查證早報｜{brief_date}",
        "",
        f"- **市場定調**：**{brief.get('regime_label', '')}**（`{brief.get('market_regime')}`）",
        "",
        "## 全球總經即時定價",
        "| 指標 | 最新值 | 1日變化 | 5日變化 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for m in market_snapshot:
        lines.append(f"| {m['label']} | {m['close']} | {_fmt_s(m['pct_change'], '%')} | {_fmt_s(m['pct_5d'], '%')} |")

    lines.extend(["", f"> {brief.get('executive_summary', '')}", "", "## ✅ 查證後核心事件（Grade A / B / C）"])
    for ev in brief.get("verified_events", []):
        lines.extend(
            [
                f"### [{ev['event_id']} · Grade {ev['grade']}] {ev['title']}（{ev['impact']}）",
                f"- **核心事實**：{ev['verified_fact']}",
                f"- **預期落差**：{ev['expectation_gap']}",
                f"- **查核依據**：{ev['verification_note']}",
                f"- **台股連動板塊**：{', '.join(ev.get('affected_tw_themes', []))}",
                "",
            ]
        )

    lines.append("## 🗓️ 未來重大總經行事曆")
    for c in brief.get("upcoming_calendar", []):
        lines.append(f"- **{c['date']}**｜{c['event']}（{c['importance']}）：{c['watch_focus']}")

    lines.extend(["", "## 🗑️ 已過濾雜訊記錄"])
    for n in brief.get("filtered_noise", []):
        lines.append(f"- `{n['item_id']}` {n['headline']} → *{n['reason']}*")

    return "\n".join(lines).strip() + "\n"
