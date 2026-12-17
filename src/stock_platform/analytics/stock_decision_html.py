"""Interactive self-contained HTML & Markdown dashboard for Phase 3 5-Dimension Stock Decision."""

from __future__ import annotations

import html
from typing import Any

from stock_platform.analytics.kline import render_kline_svg


VERDICT_META = {
    "aggressive_buy": ("積極偏多佈局", "v-bull"),
    "scale_in_pullback": ("拉回支撐分批佈局", "v-cbull"),
    "hold_watch": ("觀望等待確認訊號", "v-watch"),
    "trim_or_avoid": ("偏空警戒／逢高減碼", "v-bear"),
}

LIGHT_META = {
    "green": ("🟢 偏多優勢", "l-green"),
    "yellow": ("🟡 中性觀察", "l-yellow"),
    "red": ("🔴 警戒弱勢", "l-red"),
}


def _e(v: Any) -> str:
    return html.escape(str(v or ""))


def _tw_cls(v: float | None) -> str:
    if v is None or v == 0:
        return "tw-flat"
    return "tw-up" if v > 0 else "tw-down"


def _fmt_s(v: float | None, sfx: str = "", d: int = 2) -> str:
    if v is None:
        return "-"
    return f"{'+' if v > 0 else ''}{v:.{d}f}{sfx}"


def _build_revenue_svg(months: list[dict[str, Any]]) -> str:
    if not months:
        return '<p class="muted">尚無月營收資料</p>'
    w, h = 680, 220
    pad_l, pad_r, pad_t, pad_b = 54, 18, 24, 34
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    max_rev = max(m["revenue_yi"] for m in months) * 1.15 or 1.0
    n = len(months)
    step = pw / n
    bw = max(12.0, min(32.0, step * 0.62))

    parts = [
        f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="近12月營收趨勢圖">',
        f'<line x1="{pad_l}" y1="{pad_t + ph}" x2="{pad_l + pw}" y2="{pad_t + ph}" stroke="#94a3b8" stroke-opacity="0.4" />',
    ]
    for i, m in enumerate(months):
        x = pad_l + (i + 0.5) * step
        bh = (m["revenue_yi"] / max_rev) * ph
        y = pad_t + ph - bh
        yoy = m.get("yoy_pct")
        col = "#dc2626" if (yoy is not None and yoy >= 0) else "#16a34a"
        tip = _e(f"{m['ym']}｜營收 {m['revenue_yi']:,.1f} 億｜YoY {_fmt_s(yoy, '%')}｜MoM {_fmt_s(m.get('mom_pct'), '%')}")
        parts.append(
            f'<g><title>{tip}</title>'
            f'<rect x="{x - bw / 2:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{max(2.0, bh):.1f}" rx="4" fill="{col}" fill-opacity="0.78" />'
            f'<text x="{x:.1f}" y="{y - 5:.1f}" text-anchor="middle" font-size="9.8" font-weight="700" fill="{col}">{_fmt_s(yoy, "%", 0)}</text>'
            f'<text x="{x:.1f}" y="{h - 12}" text-anchor="middle" font-size="10" fill="#64748b">{m["ym"][2:]}</text>'
            f"</g>"
        )
    parts.append(f'<text x="{pad_l}" y="14" font-size="11" font-weight="700" fill="#64748b">柱高＝單月營收（億元），柱頂標註年增率 YoY%</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def render_stock_decision_html(
    packet: dict[str, Any],
    decision: dict[str, Any],
    meta: dict[str, Any] | None = None,
) -> str:
    sym = _e(packet["symbol"])
    name = _e(packet["stock_name"])
    as_of = _e(packet["as_of_date"])
    kl = packet["kline"]
    lt = kl["latest"]
    ma = kl["moving_averages"]
    ind = kl["indicators"]
    plan = kl["price_plan"]
    fund = packet["fundamentals"]
    mrev = fund.get("monthly_revenue") or {}
    qfs = fund.get("quarterly_financials") or {}
    val = fund.get("valuation") or {}
    chips = packet.get("chips_and_tide") or {}
    goo = packet.get("gooaye_sentiment") or {}

    v_text, v_cls = VERDICT_META.get(decision.get("verdict", ""), (decision.get("verdict_label", ""), "v-watch"))
    kline_svg = render_kline_svg(kl)
    rev_svg = _build_revenue_svg(mrev.get("months") or [])

    # 5-Dimension traffic light cards
    dim_cards = []
    for d in decision.get("dimension_ratings", []):
        l_lbl, l_cls = LIGHT_META.get(d.get("light", "yellow"), ("🟡 觀察", "l-yellow"))
        dim_cards.append(f"""
        <div class="dim-card {l_cls}">
          <div class="dim-top"><strong>{_e(d['label'])}</strong><span class="light-pill">{l_lbl}</span></div>
          <p>{_e(d['summary'])}</p>
        </div>
        """)

    # Scenarios
    sc = decision.get("scenarios") or {}
    pb = sc.get("pullback_buy") or {}
    bo = sc.get("breakout_buy") or {}
    ex = sc.get("exit_invalidation") or {}

    # Quarterly table
    q_rows = "".join(
        f"<tr><td><strong>{_e(q['quarter_end'])}</strong></td>"
        f'<td class="num">{q["revenue_yi"]:,.1f}</td>'
        f'<td class="num">{q["gross_margin_pct"] if q["gross_margin_pct"] is not None else "-"}%</td>'
        f'<td class="num">{q["op_margin_pct"] if q["op_margin_pct"] is not None else "-"}%</td>'
        f'<td class="num">{q["net_margin_pct"] if q["net_margin_pct"] is not None else "-"}%</td>'
        f'<td class="num"><strong>{q["eps"] if q["eps"] is not None else "-"}</strong></td></tr>'
        for q in reversed(qfs.get("quarters") or [])
    )

    # Chips daily table
    chip_rows = "".join(
        f"<tr><td><strong>{_e(r['trade_date'])}</strong></td>"
        f'<td class="num">{r["close"]:,.1f} <span class="{_tw_cls(r.get("pct"))}">({_fmt_s(r.get("pct"), "%")})</span></td>'
        f'<td class="num {_tw_cls(r["foreign_yi"])}">{_fmt_s(r["foreign_yi"])}</td>'
        f'<td class="num {_tw_cls(r["trust_yi"])}">{_fmt_s(r["trust_yi"])}</td>'
        f'<td class="num {_tw_cls(r["dealer_yi"])}">{_fmt_s(r["dealer_yi"])}</td>'
        f'<td class="num {_tw_cls(r["total_yi"])}"><strong>{_fmt_s(r["total_yi"])}</strong></td></tr>'
        for r in reversed(chips.get("daily_flows") or [])
    )
    theme_pills = "".join(
        f'<span class="theme-pill">{_e(t["name"])} · {_e(t["tide_label"])}（今日 {_fmt_s(t["total_yi"], "億")}）</span>'
        for t in (chips.get("themes") or [])
    )

    deep = chips.get("deep_chips") or {}
    lm = deep.get("latest_margin") or {}
    ltdcc = deep.get("latest_tdcc") or {}
    deep_chips_html = ""
    if deep.get("margin_available") or deep.get("tdcc_available"):
        m_str = (
            f"餘額 {lm['margin_bal_lots']:,d} 張（日 {lm['margin_chg_lots']:+,d} / 5日 {deep.get('margin_5d_chg_lots', 0):+,d} 張）｜使用率 {lm['margin_usage_pct']:.1f}%｜借券賣出 {lm['sbl_short_bal_lots']:,d} 張（日 {lm['sbl_short_chg_lots']:+,d}）"
            if lm else "無信用交易資料"
        )
        t_str = (
            f"週別 {ltdcc['week_date']}｜千張大戶 {ltdcc['whale_1000_pct']:.2f}%（{ltdcc['whale_1000_holders']}人）｜400張以上 {ltdcc['whale_400_pct']:.2f}%｜50張以下散戶 {ltdcc['retail_under50_pct']:.2f}%（總股東 {ltdcc['total_holders']:,d}人）"
            if ltdcc else "無集保大戶資料"
        )
        deep_chips_html = f"""
        <div class="goo-item" style="margin-top:12px;">
          <div class="goo-head"><strong>🏦 個股深層籌碼（融資融券／借券 ＋ 集保 TDCC 千張大戶）</strong></div>
          <p><strong>融資/借券：</strong>{_e(m_str)}</p>
          <p style="margin-top:4px;"><strong>集保大戶：</strong>{_e(t_str)}</p>
        </div>
        """

    # Gooaye mentions
    if goo.get("mentions"):
        goo_html = "".join(
            f'<div class="goo-item">'
            f'<div class="goo-head"><strong>🎙️ EP{m["episode_number"]}</strong>（{_e(m["published_date"])}）· '
            f'<span class="stance-pill">{_e(m["stance"])}</span> · <code>[{_e(m["section_ref"])}/{_e(m["paragraph_ref"])}]</code></div>'
            f'<p>{_e(m["thesis"])}</p>'
            f'<blockquote>「{_e(m["evidence_quote"])}」</blockquote></div>'
            for m in goo["mentions"]
        )
    else:
        goo_html = '<p class="muted">目前資料庫已分析集數中尚無直接提及此標的。</p>'

    # Recent Catalysts
    cat_html = "".join(
        f'<div class="cat-item">'
        f'<div class="cat-head"><span class="grade-pill g-{_e(c["grade"])}">Grade {_e(c["grade"])}</span> '
        f'<span class="imp-pill imp-{_e(c["impact"])}">{_e(c["impact"])}</span> '
        f'<span class="muted">{_e(c["date_hint"])}</span> '
        f'<strong>{_e(c["headline"])}</strong></div>'
        f'<p>{_e(c["detail"])}</p>'
        f'<a href="{_e(c["source_url"])}" target="_blank" rel="noopener">來源連結 ↗</a></div>'
        for c in decision.get("recent_catalysts", [])
    ) or '<p class="muted">近期無重大外部催化劑。</p>'

    risks_html = "".join(f"<li>{_e(r)}</li>" for r in decision.get("devils_advocate_risks", []))
    sess_note = f"AGY Session: {_e(meta['conversation_id'][:8])}... ({meta['duration_seconds']}s)" if meta else ""

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{sym} {name} 五維個股決策報告｜{as_of}</title>
  <style>
    :root {{
      --bg: #f4f7fb; --surface: #ffffff; --surface-alt: #eef3fa; --border: #dce4f0;
      --text: #152033; --muted: #5a6b82; --accent: #2563eb; --accent-soft: #dbeafe;
      --tw-up: #dc2626; --tw-up-bg: #fee2e2; --tw-down: #15803d; --tw-down-bg: #dcfce7;
      --amber: #b45309; --amber-bg: #fef3c7; --purple: #6d28d9; --purple-bg: #ede9fe;
      --shadow: 0 8px 24px rgba(15, 23, 42, 0.06);
    }}
    [data-theme="dark"] {{
      --bg: #0a101f; --surface: #111a2e; --surface-alt: #17233b; --border: #243352;
      --text: #e6edf7; --muted: #94a3b8; --accent: #60a5fa; --accent-soft: rgba(59,130,246,.2);
      --tw-up: #f87171; --tw-up-bg: rgba(239,68,68,.18); --tw-down: #4ade80; --tw-down-bg: rgba(34,197,94,.18);
      --amber: #fbbf24; --amber-bg: rgba(245,158,11,.18); --purple: #c4b5fd; --purple-bg: rgba(139,92,246,.2);
      --shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", "Noto Sans TC", sans-serif; background: var(--bg); color: var(--text); line-height: 1.68; }}
    .topbar {{ position: sticky; top: 0; z-index: 40; backdrop-filter: blur(12px); background: color-mix(in srgb, var(--surface) 90%, transparent); border-bottom: 1px solid var(--border); }}
    .topbar-inner {{ max-width: 1220px; margin: 0 auto; padding: 12px 24px; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }}
    .brand {{ font-weight: 800; font-size: 16px; display: flex; align-items: center; gap: 8px; }}
    .sym-pill {{ background: var(--accent); color: #fff; font-size: 12px; padding: 2px 10px; border-radius: 999px; font-family: Consolas, monospace; }}
    .nav {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .nav a {{ color: var(--muted); text-decoration: none; font-size: 13.5px; font-weight: 600; padding: 6px 10px; border-radius: 8px; }}
    .nav a:hover {{ background: var(--surface-alt); color: var(--text); }}
    .btn {{ border: 1px solid var(--border); background: var(--surface-alt); color: var(--text); padding: 6px 12px; border-radius: 8px; font-size: 13px; font-weight: 700; cursor: pointer; }}
    .container {{ max-width: 1220px; margin: 0 auto; padding: 26px 24px 80px; }}

    .tw-up {{ color: var(--tw-up); }} .tw-down {{ color: var(--tw-down); }} .tw-flat, .muted {{ color: var(--muted); }}

    .hero {{ background: linear-gradient(135deg, color-mix(in srgb, var(--accent) 11%, var(--surface)), color-mix(in srgb, var(--purple) 9%, var(--surface))); border: 1px solid var(--border); border-radius: 20px; padding: 28px 30px; box-shadow: var(--shadow); }}
    .hero-top {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; margin-bottom: 14px; }}
    .hero h1 {{ font-size: clamp(24px, 3vw, 32px); line-height: 1.25; }}
    .price-big {{ font-size: 28px; font-weight: 800; font-variant-numeric: tabular-nums; text-align: right; }}
    .verdict-badge {{ display: inline-block; font-size: 13px; font-weight: 800; padding: 4px 12px; border-radius: 999px; margin-bottom: 8px; }}
    .v-bull {{ background: var(--tw-up-bg); color: var(--tw-up); }}
    .v-cbull {{ background: var(--accent-soft); color: var(--accent); }}
    .v-watch {{ background: var(--amber-bg); color: var(--amber); }}
    .v-bear {{ background: var(--tw-down-bg); color: var(--tw-down); }}
    .summary-box {{ background: var(--surface); border-left: 4px solid var(--accent); border-radius: 10px; padding: 14px 18px; font-size: 14.8px; }}

    .dim-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; margin-top: 18px; }}
    .dim-card {{ background: var(--surface); border: 1px solid var(--border); border-top: 4px solid var(--border); border-radius: 12px; padding: 13px 15px; font-size: 13.3px; }}
    .dim-card.l-green {{ border-top-color: #16a34a; }}
    .dim-card.l-yellow {{ border-top-color: #d97706; }}
    .dim-card.l-red {{ border-top-color: #dc2626; }}
    .dim-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }}
    .light-pill {{ font-size: 11.5px; font-weight: 700; }}

    section {{ margin-top: 34px; scroll-margin-top: 76px; }}
    .sec-header {{ margin-bottom: 14px; }}
    .sec-header .eyebrow {{ font-size: 11.5px; font-weight: 800; letter-spacing: 0.08em; color: var(--accent); text-transform: uppercase; }}
    .sec-header h2 {{ font-size: 22px; margin-top: 2px; }}
    .sec-header p {{ color: var(--muted); font-size: 13.8px; margin-top: 2px; }}

    .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 20px 22px; box-shadow: var(--shadow); }}
    .two-col {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 18px; }}
    .three-col {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(310px, 1fr)); gap: 16px; }}

    .playbook {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; box-shadow: var(--shadow); }}
    .playbook.pb {{ border-top: 4px solid var(--accent); }}
    .playbook.bo {{ border-top: 4px solid var(--tw-up); }}
    .playbook.ex {{ border-top: 4px solid var(--tw-down); }}
    .playbook h3 {{ font-size: 16.5px; margin-bottom: 10px; }}
    .pb-row {{ font-size: 13.6px; margin-bottom: 6px; }}
    .pb-row strong {{ color: var(--muted); font-size: 12.5px; display: inline-block; min-width: 78px; }}

    .kpi-strip {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px; }}
    .kpi {{ background: var(--surface-alt); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }}
    .kpi .k {{ font-size: 11px; color: var(--muted); font-weight: 700; }}
    .kpi .v {{ font-size: 15.5px; font-weight: 800; margin-top: 2px; font-variant-numeric: tabular-nums; }}

    .svg-box {{ background: var(--surface-alt); border: 1px solid var(--border); border-radius: 12px; padding: 10px; overflow-x: auto; }}
    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13.2px; font-variant-numeric: tabular-nums; }}
    th, td {{ padding: 8px 9px; border-bottom: 1px solid var(--border); text-align: left; white-space: nowrap; }}
    th {{ font-size: 11.8px; color: var(--muted); font-weight: 700; background: var(--surface-alt); }}
    th.num, td.num {{ text-align: right; }}

    .theme-pill {{ display: inline-block; font-size: 12px; font-weight: 700; background: var(--accent-soft); color: var(--accent); padding: 3px 10px; border-radius: 999px; margin: 0 6px 10px 0; }}
    .goo-item {{ background: var(--surface-alt); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; margin-bottom: 10px; font-size: 13.6px; }}
    .goo-head {{ margin-bottom: 6px; }}
    .stance-pill {{ background: var(--purple-bg); color: var(--purple); font-size: 11.5px; font-weight: 700; padding: 1px 8px; border-radius: 999px; }}
    .goo-item blockquote {{ margin-top: 6px; padding-left: 10px; border-left: 3px solid var(--border); color: var(--muted); font-size: 12.8px; }}

    .cat-item {{ border-bottom: 1px solid var(--border); padding: 10px 0; font-size: 13.8px; }}
    .cat-item:last-child {{ border-bottom: none; }}
    .cat-head {{ margin-bottom: 4px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
    .grade-pill {{ font-size: 11px; font-weight: 800; padding: 2px 7px; border-radius: 6px; }}
    .g-A {{ background: var(--tw-down-bg); color: var(--tw-down); }}
    .g-B {{ background: var(--accent-soft); color: var(--accent); }}
    .g-C {{ background: var(--amber-bg); color: var(--amber); }}
    .imp-pill {{ font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 6px; background: var(--surface-alt); }}
    .cat-item a {{ font-size: 12.2px; color: var(--accent); text-decoration: none; }}

    .risk-box {{ background: var(--surface); border: 1px solid var(--border); border-left: 4px solid var(--tw-up); border-radius: 14px; padding: 18px 22px; box-shadow: var(--shadow); }}
    .risk-box ul {{ padding-left: 20px; font-size: 14px; }}
    .risk-box li {{ margin-bottom: 8px; }}
    .footer {{ margin-top: 48px; text-align: center; font-size: 12.5px; color: var(--muted); }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <span class="sym-pill">{sym}</span>
        <span>{name} 五維個股深度決策報告</span>
      </div>
      <nav class="nav">
        <a href="#playbooks">進出場劇本</a>
        <a href="#kline">K 線技術面</a>
        <a href="#fundamentals">營收財報估值</a>
        <a href="#chips">籌碼與股癌</a>
        <a href="#catalysts">近期消息與風險</a>
      </nav>
      <button class="btn" id="themeBtn" type="button">切換深色模式</button>
    </div>
  </header>

  <main class="container">
    <div class="hero">
      <div class="hero-top">
        <div>
          <span class="verdict-badge {v_cls}">{v_text} · {_e(decision.get('verdict_label', ''))}</span>
          <h1>{sym} {name}（資料日：{as_of}）</h1>
          <div class="muted" style="font-size:13px;">{sess_note}</div>
        </div>
        <div class="price-big">
          <div class="{_tw_cls(lt['pct_change'])}">{lt['close']:,.2f}</div>
          <div style="font-size:14px;" class="{_tw_cls(lt['pct_change'])}">{_fmt_s(lt['change'])}（{_fmt_s(lt['pct_change'], '%')}）</div>
        </div>
      </div>
      <div class="summary-box">{_e(decision.get('executive_summary', ''))}</div>
      <div class="dim-grid">{''.join(dim_cards)}</div>
    </div>

    <!-- Playbooks -->
    <section id="playbooks">
      <div class="sec-header">
        <div class="eyebrow">01 · If-Then Entry / Exit Playbook</div>
        <h2>進出場時機評估與三情境操作劇本</h2>
        <p>所有價位皆錨定獨立 K 線引擎算出的真實支撐／壓力／ATR 停損（拉回預估風報比 R:R = <strong>{plan['pullback_rr']}x</strong>），嚴禁空泛喊價。</p>
      </div>
      <div class="three-col">
        <div class="playbook pb">
          <h3>📉 {_e(pb.get('title', '情境 A：拉回低接劇本'))}</h3>
          <div class="pb-row"><strong>觸發條件</strong>{_e(pb.get('trigger_condition'))}</div>
          <div class="pb-row"><strong>進場區間</strong><code>{_e(pb.get('entry_zone'))}</code></div>
          <div class="pb-row"><strong>停損防守</strong><code class="tw-down">{_e(pb.get('stop_loss'))}</code></div>
          <div class="pb-row"><strong>目標區間</strong><code class="tw-up">{_e(pb.get('target_zone'))}</code></div>
          <div class="pb-row"><strong>倉位節奏</strong>{_e(pb.get('position_sizing'))}</div>
          <div class="pb-row"><strong>邏輯依據</strong>{_e(pb.get('rationale'))}</div>
        </div>
        <div class="playbook bo">
          <h3>🚀 {_e(bo.get('title', '情境 B：右側突破劇本'))}</h3>
          <div class="pb-row"><strong>觸發條件</strong>{_e(bo.get('trigger_condition'))}</div>
          <div class="pb-row"><strong>進場區間</strong><code>{_e(bo.get('entry_zone'))}</code></div>
          <div class="pb-row"><strong>停損防守</strong><code class="tw-down">{_e(bo.get('stop_loss'))}</code></div>
          <div class="pb-row"><strong>目標區間</strong><code class="tw-up">{_e(bo.get('target_zone'))}</code></div>
          <div class="pb-row"><strong>倉位節奏</strong>{_e(bo.get('position_sizing'))}</div>
          <div class="pb-row"><strong>邏輯依據</strong>{_e(bo.get('rationale'))}</div>
        </div>
        <div class="playbook ex">
          <h3>🛑 {_e(ex.get('title', '情境 C：撤退與失效條件'))}</h3>
          <div class="pb-row"><strong>價位失效</strong>{_e(ex.get('price_invalidation'))}</div>
          <div class="pb-row"><strong>籌碼/基本面</strong>{_e(ex.get('chips_or_fundamental_invalidation'))}</div>
          <div class="pb-row"><strong>執行動作</strong>{_e(ex.get('action_plan'))}</div>
        </div>
      </div>
    </section>

    <!-- K-Line Section -->
    <section id="kline">
      <div class="sec-header">
        <div class="eyebrow">02 · Standalone K-Line Engine (0 Token Deterministic)</div>
        <h2>K 線技術結構與關鍵價位（技術評分 {kl['score']['technical_score']}/100）</h2>
        <p>均線排列：<strong>{_e(ma['alignment'])}</strong> ｜ K 棒型態：<strong>{_e('、'.join(kl['patterns']))}</strong></p>
      </div>
      <div class="card">
        <div class="kpi-strip">
          <div class="kpi"><div class="k">MA5 / MA20 / MA60</div><div class="v">{ma['ma5']} / {ma['ma20']} / {ma['ma60']}</div></div>
          <div class="kpi"><div class="k">月線 / 季線乖離</div><div class="v">{_fmt_s(ma['bias_ma20_pct'], '%')} / {_fmt_s(ma['bias_ma60_pct'], '%')}</div></div>
          <div class="kpi"><div class="k">RSI(14) / KD(9)</div><div class="v">{ind['rsi14']} / K{ind['k9']} D{ind['d9']}</div></div>
          <div class="kpi"><div class="k">MACD 訊號</div><div class="v">{_e(ind['macd_signal'])}</div></div>
          <div class="kpi"><div class="k">量比(MA20) / ATR14</div><div class="v">{lt['vol_ratio_ma20']}x / {ind['atr14']} ({ind['atr_pct']}%)</div></div>
        </div>
        <div class="svg-box">{kline_svg}</div>
      </div>
    </section>

    <!-- Fundamentals Section -->
    <section id="fundamentals">
      <div class="sec-header">
        <div class="eyebrow">03 · Revenue, Quarterly Financials &amp; Valuation</div>
        <h2>基本面：月營收動能、季度三率與估值位階（評分 {fund['score']['fundamental_score']}/100）</h2>
      </div>
      <div class="two-col">
        <div class="card">
          <h3 style="font-size:16px;margin-bottom:10px;">近 12 個月營收與 YoY%（近3月累計 YoY：{_fmt_s(mrev.get('rolling_3m_yoy_pct'), '%')}）</h3>
          <div class="svg-box">{rev_svg}</div>
        </div>
        <div class="card">
          <h3 style="font-size:16px;margin-bottom:10px;">估值與季度三率（{_e(qfs.get('margin_trend', ''))}）</h3>
          <div class="kpi-strip">
            <div class="kpi"><div class="k">本益比 PE</div><div class="v">{val.get('pe_ratio', '-')}x</div></div>
            <div class="kpi"><div class="k">股價淨值比 PB</div><div class="v">{val.get('pb_ratio', '-')}x</div></div>
            <div class="kpi"><div class="k">殖利率</div><div class="v">{val.get('dividend_yield_pct', '-')}%</div></div>
            <div class="kpi"><div class="k">TTM EPS</div><div class="v">{qfs.get('ttm_eps', '-')} 元</div></div>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>季度</th><th class="num">營收(億)</th><th class="num">毛利率</th><th class="num">營益率</th><th class="num">淨利率</th><th class="num">EPS</th></tr></thead>
              <tbody>{q_rows}</tbody>
            </table>
          </div>
        </div>
      </div>
    </section>

    <!-- Chips & Gooaye -->
    <section id="chips">
      <div class="sec-header">
        <div class="eyebrow">04 · Phase 2 Institutional Chips &amp; Phase 1 Gooaye Sentiment</div>
        <h2>法人籌碼、細分板塊潮汐與股癌歷史觀點</h2>
      </div>
      <div class="two-col">
        <div class="card">
          <h3 style="font-size:16px;margin-bottom:8px;">近期三大法人進出（單位：億元）</h3>
          <div>{theme_pills}</div>
          <div class="kpi-strip">
            <div class="kpi"><div class="k">近5日外資</div><div class="v {_tw_cls(chips.get('cum5_foreign_yi'))}">{_fmt_s(chips.get('cum5_foreign_yi'), '億')}</div></div>
            <div class="kpi"><div class="k">近5日投信</div><div class="v {_tw_cls(chips.get('cum5_trust_yi'))}">{_fmt_s(chips.get('cum5_trust_yi'), '億')}</div></div>
            <div class="kpi"><div class="k">外/投連買賣</div><div class="v">外{chips.get('foreign_streak', 0):+d}日 / 投{chips.get('trust_streak', 0):+d}日</div></div>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>日期</th><th class="num">收盤</th><th class="num">外資</th><th class="num">投信</th><th class="num">自營</th><th class="num">合計</th></tr></thead>
              <tbody>{chip_rows}</tbody>
            </table>
          </div>
          {deep_chips_html}
        </div>
        <div class="card">
          <h3 style="font-size:16px;margin-bottom:10px;">🎙️ 股癌資料庫歷史觀點（Phase 1 聯動）</h3>
          {goo_html}
        </div>
      </div>
    </section>

    <!-- Catalysts & Risks -->
    <section id="catalysts">
      <div class="sec-header">
        <div class="eyebrow">05 · Recent 14-Day Catalysts &amp; Devil's Advocate</div>
        <h2>近期消息催化劑（A/B/C 分級）與反面風險檢核</h2>
      </div>
      <div class="two-col">
        <div class="card">
          <h3 style="font-size:16px;margin-bottom:8px;">📰 近 14 天重要消息與法說動態</h3>
          {cat_html}
        </div>
        <div class="risk-box">
          <h3 style="font-size:16px;margin-bottom:10px;">⚠️ 反面風險檢核（最可能看錯的點）</h3>
          <ul>{risks_html}</ul>
        </div>
      </div>
    </section>

    <div class="footer">
      本報告由本地 Stock Platform（Phase 1–3）自動整合產出 · 僅供個人投資研究參考，不構成任何買賣建議。
    </div>
  </main>

  <script>
    const themeBtn = document.getElementById("themeBtn");
    themeBtn.addEventListener("click", () => {{
      const dark = document.documentElement.getAttribute("data-theme") === "dark";
      document.documentElement.setAttribute("data-theme", dark ? "light" : "dark");
      themeBtn.textContent = dark ? "切換深色模式" : "切換淺色模式";
    }});
  </script>
</body>
</html>
"""


def render_stock_decision_markdown(packet: dict[str, Any], decision: dict[str, Any]) -> str:
    kl = packet["kline"]
    lt = kl["latest"]
    plan = kl["price_plan"]
    sc = decision.get("scenarios") or {}
    pb, bo, ex = sc.get("pullback_buy") or {}, sc.get("breakout_buy") or {}, sc.get("exit_invalidation") or {}

    lines = [
        f"# 🎯 {packet['symbol']} {packet['stock_name']} 五維個股決策報告｜{packet['as_of_date']}",
        "",
        f"- **收盤價**：`{lt['close']:,.2f}`（`{_fmt_s(lt['pct_change'], '%')}`）｜**綜合定調**：**{decision.get('verdict_label', '')}**（`{decision.get('verdict')}`）",
        f"- **確定性價位框**：拉回區 `{plan['pullback_entry_zone']}`｜停損 `{plan['pullback_stop_loss']}`｜突破 `{plan['breakout_trigger']}`｜第一目標 `{plan['pullback_target_1']}`｜R:R `{plan['pullback_rr']}x`",
        "",
        f"> {decision.get('executive_summary', '')}",
        "",
        "## 五維度評估",
    ]
    for d in decision.get("dimension_ratings", []):
        icon = {"green": "🟢", "yellow": "🟡", "red": "🔴"}.get(d.get("light"), "⚪")
        lines.append(f"- {icon} **{d['label']}**：{d['summary']}")

    lines.extend(
        [
            "",
            "## 進出場操作劇本",
            f"### 1. {pb.get('title', '拉回低接劇本')}",
            f"- 觸發：{pb.get('trigger_condition')}｜進場：`{pb.get('entry_zone')}`｜停損：`{pb.get('stop_loss')}`｜目標：`{pb.get('target_zone')}`",
            f"- 倉位：{pb.get('position_sizing')}｜理由：{pb.get('rationale')}",
            "",
            f"### 2. {bo.get('title', '右側突破劇本')}",
            f"- 觸發：{bo.get('trigger_condition')}｜進場：`{bo.get('entry_zone')}`｜停損：`{bo.get('stop_loss')}`｜目標：`{bo.get('target_zone')}`",
            f"- 倉位：{bo.get('position_sizing')}｜理由：{bo.get('rationale')}",
            "",
            f"### 3. {ex.get('title', '撤退與失效條件')}",
            f"- 價位失效：{ex.get('price_invalidation')}",
            f"- 籌碼/基本面失效：{ex.get('chips_or_fundamental_invalidation')}",
            f"- 動作：{ex.get('action_plan')}",
            "",
            "## ⚠️ 反面風險檢核",
        ]
    )
    for r in decision.get("devils_advocate_risks", []):
        lines.append(f"- {r}")
    return "\n".join(lines).strip() + "\n"
