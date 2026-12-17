"""Phase 2 v2 Interactive HTML Dashboard: Tide-style Fine-Grained Sector Bubble Chart + 7-Day Replay Animation."""

from __future__ import annotations

import html
import json
from typing import Any


def _e(v: Any) -> str:
    return html.escape(str(v or ""))


def _tw_cls(val: float | None) -> str:
    if val is None or val == 0:
        return "tw-flat"
    return "tw-up" if val > 0 else "tw-down"


def _fmt_signed(val: float | None, suffix: str = "", decimals: int = 2) -> str:
    if val is None:
        return "-"
    sign = "+" if val > 0 else ""
    return f"{sign}{val:.{decimals}f}{suffix}"


def _fmt_streak(streak: int) -> str:
    if streak > 0:
        return f'<span class="streak-up">連買{streak}日</span>'
    if streak < 0:
        return f'<span class="streak-down">連賣{abs(streak)}日</span>'
    return '<span class="muted-num">-</span>'


def _render_gooaye_pills(items: list[dict[str, Any]]) -> str:
    if not items:
        return ""
    return "".join(
        f'<span class="gooaye-pill" title="股癌 EP{g["ep"]} ({_e(g["stance"])})">🎙️ EP{g["ep"]}</span>'
        for g in items
    )


def _render_stock_table_yi(rows: list[dict[str, Any]], empty_msg: str = "當日無符合條件個股") -> str:
    if not rows:
        return f'<p class="muted-note">{_e(empty_msg)}</p>'
    trs: list[str] = []
    for idx, s in enumerate(rows, start=1):
        mkt_cls = "mkt-otc" if s.get("market") == "TPEX" else "mkt-twse"
        mkt_lbl = "上櫃" if s.get("market") == "TPEX" else "上市"
        pct_str = _fmt_signed(s.get("pct"), "%")
        trs.append(
            f"<tr>"
            f"<td>{idx}</td>"
            f'<td><span class="mkt-pill {mkt_cls}">{mkt_lbl}</span> <strong>{_e(s["symbol"])}</strong> {_e(s["name"])} {_render_gooaye_pills(s.get("gooaye", []))}</td>'
            f'<td class="num">{s["close"]:,.2f} <span class="{_tw_cls(s.get("pct"))}">({pct_str})</span></td>'
            f'<td class="num {_tw_cls(s["foreign_yi"])}"><strong>{_fmt_signed(s["foreign_yi"])}</strong></td>'
            f'<td class="num">{_fmt_streak(s["foreign_streak"])}</td>'
            f'<td class="num {_tw_cls(s["trust_yi"])}"><strong>{_fmt_signed(s["trust_yi"])}</strong></td>'
            f'<td class="num">{_fmt_streak(s["trust_streak"])}</td>'
            f'<td class="num {_tw_cls(s["total_yi"])}"><strong>{_fmt_signed(s["total_yi"])}</strong></td>'
            f'<td class="num muted-num">{_fmt_signed(s["foreign_5d_yi"])} / {_fmt_signed(s["trust_5d_yi"])}</td>'
            f"</tr>"
        )
    return f"""
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>標的（上市/上櫃 + 股癌連動）</th>
            <th class="num">收盤 (漲跌)</th>
            <th class="num">外資(億)</th>
            <th class="num">外資連買賣</th>
            <th class="num">投信(億)</th>
            <th class="num">投信連買賣</th>
            <th class="num">三大合計(億)</th>
            <th class="num">近5日 外/投(億)</th>
          </tr>
        </thead>
        <tbody>{''.join(trs)}</tbody>
      </table>
    </div>
    """


def _render_margin_table(rows: list[dict[str, Any]], empty_msg: str = "當日無資料") -> str:
    if not rows:
        return f'<p class="muted-note">{_e(empty_msg)}</p>'
    trs: list[str] = []
    for idx, s in enumerate(rows, start=1):
        mkt_cls = "mkt-otc" if s.get("market") == "TPEX" else "mkt-twse"
        mkt_lbl = "上櫃" if s.get("market") == "TPEX" else "上市"
        px = s.get("close_price")
        px_str = f"{px:,.1f}" if px else "-"
        pct_str = _fmt_signed(s.get("pct_change"), "%")
        w1000 = f"{s['whale_1000_pct']:.1f}%" if s.get("whale_1000_pct") is not None else "-"
        trs.append(
            f"<tr>"
            f"<td>{idx}</td>"
            f'<td><span class="mkt-pill {mkt_cls}">{mkt_lbl}</span> <strong>{_e(s["symbol"])}</strong> {_e(s["name"])}</td>'
            f'<td class="num">{px_str} <span class="{_tw_cls(s.get("pct_change"))}">({pct_str})</span></td>'
            f'<td class="num {_tw_cls(s["margin_chg_lots"])}"><strong>{s["margin_chg_lots"]:+,d}</strong></td>'
            f'<td class="num {_tw_cls(s["margin_chg_yi"])}">{_fmt_signed(s["margin_chg_yi"])}</td>'
            f'<td class="num">{s["margin_bal_lots"]:,d}</td>'
            f'<td class="num"><strong>{s["margin_usage_pct"]:.1f}%</strong></td>'
            f'<td class="num">{s["short_margin_ratio_pct"]:.1f}%</td>'
            f'<td class="num {_tw_cls(-s["sbl_short_chg_lots"])}">{s["sbl_short_chg_lots"]:+,d} ({s["sbl_short_bal_lots"]:,d})</td>'
            f'<td class="num">{w1000}</td>'
            f"</tr>"
        )
    return f"""
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>標的</th>
            <th class="num">收盤 (漲跌)</th>
            <th class="num">融資增減(張)</th>
            <th class="num">約當金額(億)</th>
            <th class="num">融資餘額(張)</th>
            <th class="num">資使用率</th>
            <th class="num">券資比</th>
            <th class="num">借券賣出增減(餘額)</th>
            <th class="num">千張大戶%</th>
          </tr>
        </thead>
        <tbody>{''.join(trs)}</tbody>
      </table>
    </div>
    """


def render_tw_flow_html(report: dict[str, Any], ai_commentary: str | None = None) -> str:
    latest = report["latest_market"]
    cum5 = report["cum5"]
    dates = report["dates"]
    inst = report["institutional"]

    signals_html = "".join(f"<li>{_e(s)}</li>" for s in report.get("signals", []))
    if not signals_html:
        signals_html = "<li>今日各板塊與籌碼指標位於近 5 日常態區間。</li>"

    # Collect unique theme groups for filter bar
    groups: list[str] = []
    for t in report.get("latest_themes", []):
        g = t.get("group", "")
        if g and g not in groups:
            groups.append(g)
    group_btns = "".join(
        f'<button class="filter-btn" data-grp="{_e(g)}" type="button">{_e(g)}</button>' for g in groups
    )

    # Multi-day official 32-sector heatmap
    rot_headers = "".join(f'<th class="num">{_e(dt[5:])}</th>' for dt in dates)
    rot_rows: list[str] = []
    for sec in report["rotation_matrix_sectors"]:
        series = sec["share_series"]
        mx = max(series) or 1.0
        cells = [
            f'<td class="num heat-cell" style="background:rgba(37,99,235,{0.08 + 0.42 * (v / mx):.2f});">{v:.2f}%</td>'
            for v in series
        ]
        rot_rows.append(
            f"<tr>"
            f'<td><strong>{_e(sec["sector_name"])}</strong></td>'
            f"{''.join(cells)}"
            f'<td class="num {_tw_cls(sec["delta_ma5_pp"])}"><strong>{_fmt_signed(sec["delta_ma5_pp"], " pp")}</strong></td>'
            f'<td class="num {_tw_cls(sec["relative_strength_vs_taiex"])}">{_fmt_signed(sec["relative_strength_vs_taiex"], "%")}</td>'
            f"</tr>"
        )

    # Market trend rows
    trend_trs: list[str] = []
    for m in reversed(report["market_trend"]):
        trend_trs.append(
            f"<tr>"
            f'<td><strong>{_e(m["trade_date"])}</strong></td>'
            f'<td class="num">{m["taiex_close"]:,.2f}</td>'
            f'<td class="num {_tw_cls(m["taiex_pct"])}"><strong>{_fmt_signed(m["taiex_pct"], "%")}</strong></td>'
            f'<td class="num">{m["total_turnover_yi"]:,.1f}</td>'
            f'<td class="num">{m["electronic_share_pct"]:.2f}%</td>'
            f'<td class="num {_tw_cls(m["foreign_net_yi"])}">{_fmt_signed(m["foreign_net_yi"])}</td>'
            f'<td class="num {_tw_cls(m["trust_net_yi"])}">{_fmt_signed(m["trust_net_yi"])}</td>'
            f'<td class="num {_tw_cls(m["dealer_net_yi"])}">{_fmt_signed(m["dealer_net_yi"])}</td>'
            f'<td class="num {_tw_cls(m["margin_change_yi"])}"><strong>{_fmt_signed(m["margin_change_yi"])}</strong></td>'
            f"</tr>"
        )

    ai_block = ""
    if ai_commentary:
        ai_html = _e(ai_commentary).replace("\n\n", "</p><p>").replace("\n", "<br>")
        ai_block = f"""
        <section id="ai-brief">
          <div class="sec-header">
            <div class="eyebrow">AGY Synthesis</div>
            <h2>AGY 盤後資金流簡評</h2>
          </div>
          <div class="card ai-card"><p>{ai_html}</p></div>
        </section>
        """

    # Derivatives & Breadth HTML blocks (Phase 2.5)
    deriv = report.get("derivatives") or {}
    breadth = report.get("breadth") or {}
    dmargin = report.get("deep_margin") or {}

    deriv_latest = deriv.get("latest") or {}
    breadth_latest = breadth.get("latest") or {}

    deriv_kpis = ""
    if deriv.get("available"):
        pc_str = f"{deriv_latest['pc_oi_ratio_pct']:.2f}%" if deriv_latest.get("pc_oi_ratio_pct") is not None else "-"
        deriv_kpis = f"""
      <div class="kpi-card">
        <div class="label">外資台指期淨未平倉 (TX)</div>
        <div class="val {_tw_cls(deriv_latest['foreign_tx_net_oi'])}">{deriv_latest['foreign_tx_net_oi']:+,d} 口</div>
        <div class="sub {_tw_cls(deriv_latest['foreign_tx_oi_change'])}">單日變化：{deriv_latest['foreign_tx_oi_change']:+,d} 口</div>
      </div>
      <div class="kpi-card">
        <div class="label">散戶小台多空比 (反向指標)</div>
        <div class="val {_tw_cls(-deriv_latest['retail_mtx_ratio_pct'])}">{_fmt_signed(deriv_latest['retail_mtx_ratio_pct'], '%')}</div>
        <div class="sub">散戶淨部位 {deriv_latest['retail_mtx_net_oi']:+,d} 口 · P/C {pc_str}</div>
      </div>
        """

    breadth_kpis = ""
    if breadth.get("available"):
        m20_str = f"{breadth_latest['above_ma20_pct']}%" if breadth_latest.get("above_ma20_pct") is not None else f"5MA: {breadth_latest.get('above_ma5_pct', '-')}%"
        breadth_kpis = f"""
      <div class="kpi-card">
        <div class="label">全市場廣度（漲／跌 · 漲跌停）</div>
        <div class="val"><span class="tw-up">{breadth_latest['advancers']}</span> / <span class="tw-down">{breadth_latest['decliners']}</span></div>
        <div class="sub">漲停 {breadth_latest['limit_up']} · 跌停 {breadth_latest['limit_down']} · 站上月線 {m20_str}</div>
      </div>
        """

    deriv_rows = "".join(
        f"<tr>"
        f'<td><strong>{_e(r["trade_date"])}</strong></td>'
        f'<td class="num {_tw_cls(r["foreign_tx_net_oi"])}"><strong>{r["foreign_tx_net_oi"]:+,d}</strong></td>'
        f'<td class="num {_tw_cls(r["foreign_tx_oi_change"])}">{r["foreign_tx_oi_change"]:+,d}</td>'
        f'<td class="num {_tw_cls(-r["retail_mtx_ratio_pct"])}"><strong>{_fmt_signed(r["retail_mtx_ratio_pct"], "%")}</strong></td>'
        f'<td class="num muted-num">{r["retail_mtx_net_oi"]:+,d} / {r["mtx_total_oi"]:,d}</td>'
        f'<td class="num">{("%.2f%%" % r["pc_oi_ratio_pct"]) if r.get("pc_oi_ratio_pct") is not None else "-"}</td>'
        f"</tr>"
        for r in reversed(deriv.get("history") or [])
    )

    breadth_rows = "".join(
        f"<tr>"
        f'<td><strong>{_e(b["trade_date"])}</strong></td>'
        f'<td class="num {_tw_cls(b["taiex_pct"])}">{_fmt_signed(b["taiex_pct"], "%")}</td>'
        f'<td class="num tw-up">{b["advancers"]}</td>'
        f'<td class="num tw-down">{b["decliners"]}</td>'
        f'<td class="num"><span class="tw-up">{b["limit_up"]}</span> / <span class="tw-down">{b["limit_down"]}</span></td>'
        f'<td class="num">{("%.1f%%" % b["above_ma5_pct"]) if b.get("above_ma5_pct") is not None else "-"}</td>'
        f'<td class="num"><strong>{("%.1f%%" % b["above_ma20_pct"]) if b.get("above_ma20_pct") is not None else "-"}</strong></td>'
        f'<td class="num {_tw_cls(b["adl"])}">{b["adl"]:+,d}</td>'
        f"</tr>"
        for b in reversed(breadth.get("history") or [])
    )

    deriv_breadth_section = f"""
    <section id="deriv-breadth">
      <div class="sec-header">
        <div class="eyebrow">03B · TAIFEX Derivatives &amp; Full-Market Breadth</div>
        <h2>期權籌碼（外資台指期 / 散戶小台 / P/C Ratio）與全市場廣度</h2>
        <p>期貨空單變化與散戶小台反向指標常領先現貨轉折；市場廣度可識破台積電「拉積盤」背離。</p>
      </div>
      <div class="tide-grid" style="grid-template-columns: repeat(auto-fit, minmax(420px, 1fr));">
        <div class="card">
          <h3 style="font-size:16px;margin-bottom:10px;">📈 期權籌碼日報（TAIFEX）</h3>
          <div class="table-wrap">
            <table>
              <thead><tr><th>日期</th><th class="num">外資TX淨口數</th><th class="num">日增減</th><th class="num">散戶小台比</th><th class="num">散戶淨/總OI</th><th class="num">P/C未平倉</th></tr></thead>
              <tbody>{deriv_rows}</tbody>
            </table>
          </div>
        </div>
        <div class="card">
          <h3 style="font-size:16px;margin-bottom:10px;">🌡️ 全市場廣度（上市＋上櫃普通股 · 累積 {breadth.get('stored_days', 0)} 日）</h3>
          <div class="table-wrap">
            <table>
              <thead><tr><th>日期</th><th class="num">加權%</th><th class="num">上漲</th><th class="num">下跌</th><th class="num">漲停/跌停</th><th class="num">站上5MA</th><th class="num">站上20MA</th><th class="num">ADL騰落</th></tr></thead>
              <tbody>{breadth_rows}</tbody>
            </table>
          </div>
        </div>
      </div>
    </section>

    <section id="deep-margin">
      <div class="sec-header">
        <div class="eyebrow">03C · Per-Stock Margin Flush, Usage &amp; TDCC Whale Holdings</div>
        <h2>個股融資斷頭清洗、高資使用率、借券賣出與集保千張大戶（融資日：{_e(dmargin.get('trade_date', '-'))} · TDCC 週別：{_e(dmargin.get('tdcc_week_date', '-'))}）</h2>
        <p>涵蓋上市＋上櫃 {dmargin.get('total_stocks', 0)} 檔信用交易標的，一眼抓出融資斷頭清倉股與籌碼過熱股。</p>
      </div>
      <div class="card">
        <div class="tabs" id="marginTabs">
          <button class="tab-btn active" data-mtab="flush" type="button">💥 融資大減斷頭 Top 15</button>
          <button class="tab-btn" data-mtab="surge" type="button">⚠️ 融資急增搶短 Top 15</button>
          <button class="tab-btn" data-mtab="usage" type="button">🚨 高融資使用率警戒 Top 15</button>
          <button class="tab-btn" data-mtab="sbl" type="button">🐻 借券賣出激增 Top 15</button>
        </div>
        <div class="tab-panel active" id="mpanel-flush">{_render_margin_table(dmargin.get('margin_flush_top') or [])}</div>
        <div class="tab-panel" id="mpanel-surge">{_render_margin_table(dmargin.get('margin_surge_top') or [])}</div>
        <div class="tab-panel" id="mpanel-usage">{_render_margin_table(dmargin.get('high_usage_top') or [])}</div>
        <div class="tab-panel" id="mpanel-sbl">{_render_margin_table(dmargin.get('sbl_surge_top') or [])}</div>
      </div>
    </section>
    """

    # Embed replay_frames safely for client-side smooth animation + drill-down
    replay_json = json.dumps(report.get("replay_frames", []), ensure_ascii=False).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>台股資金潮汐 v2｜細分板塊輪動與 {len(dates)} 日動態回放（{_e(report['latest_date'])}）</title>
  <style>
    :root {{
      --bg: #f4f7fb;
      --surface: #ffffff;
      --surface-alt: #eef3fa;
      --border: #dce4f0;
      --text: #152033;
      --muted: #5a6b82;
      --accent: #2563eb;
      --accent-soft: #dbeafe;
      --tw-up: #dc2626;
      --tw-up-bg: #fee2e2;
      --tw-down: #15803d;
      --tw-down-bg: #dcfce7;
      --amber: #b45309;
      --amber-bg: #fef3c7;
      --purple: #6d28d9;
      --purple-bg: #ede9fe;
      --shadow: 0 8px 24px rgba(15, 23, 42, 0.06);
    }}
    [data-theme="dark"] {{
      --bg: #0a101f;
      --surface: #111a2e;
      --surface-alt: #17233b;
      --border: #243352;
      --text: #e6edf7;
      --muted: #94a3b8;
      --accent: #60a5fa;
      --accent-soft: rgba(59, 130, 246, 0.2);
      --tw-up: #f87171;
      --tw-up-bg: rgba(239, 68, 68, 0.18);
      --tw-down: #4ade80;
      --tw-down-bg: rgba(34, 197, 94, 0.18);
      --amber: #fbbf24;
      --amber-bg: rgba(245, 158, 11, 0.18);
      --purple: #c4b5fd;
      --purple-bg: rgba(139, 92, 246, 0.2);
      --shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", "Noto Sans TC", sans-serif;
      background: var(--bg); color: var(--text); line-height: 1.65;
    }}
    .topbar {{
      position: sticky; top: 0; z-index: 40; backdrop-filter: blur(12px);
      background: color-mix(in srgb, var(--surface) 90%, transparent);
      border-bottom: 1px solid var(--border);
    }}
    .topbar-inner {{
      max-width: 1280px; margin: 0 auto; padding: 12px 24px;
      display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    }}
    .brand {{ font-weight: 800; font-size: 15.5px; display: flex; align-items: center; gap: 8px; }}
    .date-pill {{ background: var(--accent); color: #fff; font-size: 11.5px; padding: 2px 9px; border-radius: 999px; }}
    .nav {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .nav a {{ color: var(--muted); text-decoration: none; font-size: 13.5px; font-weight: 600; padding: 6px 10px; border-radius: 8px; }}
    .nav a:hover {{ background: var(--surface-alt); color: var(--text); }}
    .btn {{
      border: 1px solid var(--border); background: var(--surface-alt); color: var(--text);
      padding: 6px 12px; border-radius: 8px; font-size: 13px; font-weight: 700; cursor: pointer;
    }}
    .btn-primary {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
    .container {{ max-width: 1280px; margin: 0 auto; padding: 24px 24px 80px; }}

    .tw-up {{ color: var(--tw-up); }}
    .tw-down {{ color: var(--tw-down); }}
    .tw-flat, .muted-num {{ color: var(--muted); }}

    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(185px, 1fr)); gap: 12px; margin-bottom: 20px; }}
    .kpi-card {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
      padding: 14px 16px; box-shadow: var(--shadow);
    }}
    .kpi-card .label {{ font-size: 11.8px; color: var(--muted); font-weight: 700; }}
    .kpi-card .val {{ font-size: 21px; font-weight: 800; margin-top: 3px; font-variant-numeric: tabular-nums; }}
    .kpi-card .sub {{ font-size: 12px; color: var(--muted); margin-top: 3px; }}

    .signal-box {{
      background: var(--surface); border: 1px solid var(--border); border-left: 4px solid var(--accent);
      border-radius: 14px; padding: 16px 20px; box-shadow: var(--shadow);
    }}
    .signal-box h2 {{ font-size: 16px; margin-bottom: 6px; }}
    .signal-box ul {{ padding-left: 20px; font-size: 14px; }}
    .signal-box li {{ margin-bottom: 5px; }}

    section {{ margin-top: 34px; scroll-margin-top: 76px; }}
    .sec-header {{ margin-bottom: 14px; }}
    .sec-header .eyebrow {{ font-size: 11.5px; font-weight: 800; letter-spacing: 0.08em; color: var(--accent); text-transform: uppercase; }}
    .sec-header h2 {{ font-size: 22px; margin-top: 2px; }}
    .sec-header p {{ color: var(--muted); font-size: 13.8px; margin-top: 2px; }}

    .card {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
      padding: 20px 22px; box-shadow: var(--shadow);
    }}
    .ai-card {{ border-left: 4px solid var(--purple); font-size: 14.5px; }}

    /* Tide Replay Stage */
    .replay-controls {{
      display: flex; align-items: center; gap: 12px; flex-wrap: wrap;
      background: var(--surface-alt); border: 1px solid var(--border);
      border-radius: 12px; padding: 12px 14px; margin-bottom: 14px;
    }}
    .date-pills {{ display: flex; gap: 6px; flex-wrap: wrap; flex: 1; }}
    .day-chip {{
      border: 1px solid var(--border); background: var(--surface); color: var(--muted);
      padding: 5px 10px; border-radius: 8px; font-size: 12.5px; font-weight: 700; cursor: pointer;
      font-variant-numeric: tabular-nums;
    }}
    .day-chip.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
    .toggle-lbl {{ font-size: 12.8px; font-weight: 600; color: var(--muted); display: flex; align-items: center; gap: 5px; cursor: pointer; }}

    .tide-grid {{
      display: grid; grid-template-columns: minmax(0, 1.55fr) minmax(320px, 1fr); gap: 18px; align-items: start;
    }}
    @media (max-width: 980px) {{ .tide-grid {{ grid-template-columns: 1fr; }} }}

    .svg-stage {{
      background: var(--surface-alt); border: 1px solid var(--border); border-radius: 14px; padding: 12px;
    }}
    .day-banner {{
      display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;
      font-size: 13px; padding: 0 6px 8px; color: var(--muted); font-variant-numeric: tabular-nums;
    }}
    .day-banner strong {{ color: var(--text); font-size: 15px; }}

    svg .tide-node {{ cursor: pointer; transition: transform 0.65s cubic-bezier(0.22, 1, 0.36, 1); }}
    svg .tide-node circle {{ transition: r 0.55s ease, fill-opacity 0.2s ease, stroke-width 0.2s ease; }}
    svg .tide-node:hover circle {{ fill-opacity: 0.45 !important; }}
    svg .tide-node.selected circle {{ stroke-width: 3.4px !important; fill-opacity: 0.42 !important; }}

    .inspector {{
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 18px;
      max-height: 590px; overflow-y: auto;
    }}
    .insp-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 10px; }}
    .insp-head h3 {{ font-size: 18px; }}
    .insp-kpis {{
      display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin: 10px 0 14px;
    }}
    .insp-kpi {{
      background: var(--surface-alt); border: 1px solid var(--border); border-radius: 10px; padding: 8px 10px;
    }}
    .insp-kpi .k {{ font-size: 11px; color: var(--muted); font-weight: 700; }}
    .insp-kpi .v {{ font-size: 15px; font-weight: 800; font-variant-numeric: tabular-nums; }}

    .stock-mini {{ width: 100%; border-collapse: collapse; font-size: 12.5px; font-variant-numeric: tabular-nums; }}
    .stock-mini th, .stock-mini td {{ padding: 6px 6px; border-bottom: 1px solid var(--border); text-align: left; }}
    .stock-mini th.num, .stock-mini td.num {{ text-align: right; }}

    .tabs {{ display: flex; gap: 7px; flex-wrap: wrap; margin-bottom: 12px; }}
    .tab-btn, .filter-btn {{
      border: 1px solid var(--border); background: var(--surface-alt); color: var(--muted);
      padding: 6px 12px; border-radius: 8px; font-size: 12.8px; font-weight: 700; cursor: pointer;
    }}
    .tab-btn.active, .filter-btn.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
    .tab-panel {{ display: none; }}
    .tab-panel.active {{ display: block; }}

    .table-wrap {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13.3px; font-variant-numeric: tabular-nums; }}
    th, td {{ padding: 8px 10px; border-bottom: 1px solid var(--border); text-align: left; white-space: nowrap; }}
    th {{ font-size: 12px; color: var(--muted); font-weight: 700; background: var(--surface-alt); }}
    th.num, td.num {{ text-align: right; }}
    tbody tr.clickable {{ cursor: pointer; }}
    tbody tr:hover {{ background: color-mix(in srgb, var(--accent) 6%, transparent); }}
    .heat-cell {{ font-size: 12px; font-weight: 600; }}

    .tide-pill {{ display: inline-block; font-size: 11.5px; font-weight: 700; padding: 2px 9px; border-radius: 999px; }}
    .t-rising_tide {{ background: var(--tw-up-bg); color: var(--tw-up); }}
    .t-turning {{ background: var(--accent-soft); color: var(--accent); }}
    .t-cooling {{ background: var(--amber-bg); color: var(--amber); }}
    .t-ebbing {{ background: var(--tw-down-bg); color: var(--tw-down); }}

    .mkt-pill {{ font-size: 10.5px; font-weight: 800; padding: 1px 6px; border-radius: 5px; margin-right: 4px; }}
    .mkt-twse {{ background: var(--accent-soft); color: var(--accent); }}
    .mkt-otc {{ background: var(--purple-bg); color: var(--purple); }}
    .gooaye-pill {{
      font-size: 10.5px; font-weight: 700; background: var(--amber-bg); color: var(--amber);
      padding: 1px 6px; border-radius: 999px; margin-left: 4px;
    }}
    .streak-up {{ font-size: 11px; font-weight: 700; background: var(--tw-up-bg); color: var(--tw-up); padding: 1px 6px; border-radius: 999px; }}
    .streak-down {{ font-size: 11px; font-weight: 700; background: var(--tw-down-bg); color: var(--tw-down); padding: 1px 6px; border-radius: 999px; }}
    .muted-note {{ color: var(--muted); font-size: 14px; padding: 12px 4px; }}
    .footer {{ margin-top: 48px; text-align: center; font-size: 12.5px; color: var(--muted); }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <span class="date-pill">v2 · {_e(report['latest_date'])}</span>
        <span>台股資金潮汐儀表板（上市＋上櫃 · {len(dates)} 日動態回放）</span>
      </div>
      <nav class="nav">
        <a href="#tide-replay">🌊 潮汐回放</a>
        <a href="#theme-rank">細分板塊</a>
        <a href="#deriv-breadth">期權與廣度</a>
        <a href="#deep-margin">個股融資大戶</a>
        <a href="#inst">法人金額</a>
        <a href="#trend">大盤趨勢</a>
      </nav>
      <button class="btn" id="themeBtn" type="button">切換深色模式</button>
    </div>
  </header>

  <main class="container">
    <!-- Top KPIs -->
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="label">加權指數 TAIEX</div>
        <div class="val {_tw_cls(latest['taiex_pct'])}">{latest['taiex_close']:,.2f}</div>
        <div class="sub {_tw_cls(latest['taiex_pct'])}">{_fmt_signed(latest['taiex_change'])} 點（{_fmt_signed(latest['taiex_pct'], '%')}）</div>
      </div>
      <div class="kpi-card">
        <div class="label">集中市場類股成交值</div>
        <div class="val">{latest['total_turnover_yi']:,.1f} 億</div>
        <div class="sub">電子比重 {latest['electronic_share_pct']:.2f}%（5日均 {cum5['avg_electronic_share_pct']:.2f}%）</div>
      </div>
      <div class="kpi-card">
        <div class="label">外資買賣超（單日 / 5日）</div>
        <div class="val {_tw_cls(latest['foreign_net_yi'])}">{_fmt_signed(latest['foreign_net_yi'])} 億</div>
        <div class="sub">5 日累計：{_fmt_signed(cum5['foreign_net_yi'])} 億</div>
      </div>
      <div class="kpi-card">
        <div class="label">投信買賣超（單日 / 5日）</div>
        <div class="val {_tw_cls(latest['trust_net_yi'])}">{_fmt_signed(latest['trust_net_yi'])} 億</div>
        <div class="sub">5 日累計：{_fmt_signed(cum5['trust_net_yi'])} 億</div>
      </div>
      <div class="kpi-card">
        <div class="label">大盤融資金額增減</div>
        <div class="val {_tw_cls(latest['margin_change_yi'])}">{_fmt_signed(latest['margin_change_yi'])} 億</div>
        <div class="sub">餘額 {latest['margin_balance_yi']:,.1f} 億（5日 {_fmt_signed(cum5['margin_change_yi'])} 億）</div>
      </div>
      {deriv_kpis}
      {breadth_kpis}
    </div>

    <div class="signal-box">
      <h2>⚡ 確定性資金流與細分板塊訊號（TWSE + TPEX · 0 Token）</h2>
      <ul>{signals_html}</ul>
    </div>

    {ai_block}

    <!-- Section 1: Tide Bubble Chart + 7-Day Replay Animation -->
    <section id="tide-replay">
      <div class="sec-header">
        <div class="eyebrow">01 · Tide Sector Replay (30 Fine-Grained Themes · TWSE + TPEX)</div>
        <h2>細分板塊法人潮汐四象限 ＋ {len(dates)} 日動態回放</h2>
        <p>以<strong>上市＋上櫃個股「三大法人買賣超股數 × 收盤價」</strong>加總計算各細分板塊真實法人資金（億元）。按 <strong>▶ 播放</strong> 觀察近 {len(dates)} 日板塊移動軌跡，<strong>點擊任一泡泡</strong>立即展開成分股與股癌連動！</p>
      </div>

      <div class="card">
        <div class="replay-controls">
          <button class="btn btn-primary" id="playBtn" type="button">▶ 播放 {len(dates)} 日動畫</button>
          <div class="date-pills" id="datePills"></div>
          <label class="toggle-lbl"><input type="checkbox" id="trailToggle" checked /> 顯示移動軌跡尾線</label>
        </div>

        <div class="tabs" id="groupFilter">
          <button class="filter-btn active" data-grp="all" type="button">全部板塊</button>
          {group_btns}
        </div>

        <div class="tide-grid">
          <div class="svg-stage">
            <div class="day-banner" id="dayBanner"></div>
            <svg id="tideSvg" viewBox="0 0 740 460" width="100%" role="img" aria-label="細分板塊法人潮汐動態四象限圖"></svg>
          </div>
          <aside class="inspector" id="themeInspector">
            <p class="muted-note">點擊左側任一板塊泡泡，展開該板塊今日外資／投信／自營金額（億）與成分股明細。</p>
          </aside>
        </div>
      </div>
    </section>

    <!-- Section 2: Fine-Grained Theme Table (synced with Replay date!) -->
    <section id="theme-rank">
      <div class="sec-header">
        <div class="eyebrow">02 · Theme Leaderboard (Synced with Replay Date)</div>
        <h2>細分實戰板塊法人金額排行（點擊任一列可聯動上方泡泡與成分股）</h2>
      </div>
      <div class="card">
        <div class="table-wrap">
          <table id="themeTable">
            <thead>
              <tr>
                <th>板塊</th>
                <th>分類</th>
                <th class="num">三大合計(億)</th>
                <th class="num">外資(億)</th>
                <th class="num">投信(億)</th>
                <th class="num">自營(億)</th>
                <th class="num">近3日累計(億)</th>
                <th class="num">均漲跌</th>
                <th>潮汐狀態</th>
              </tr>
            </thead>
            <tbody id="themeTbody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- Section 3: Market-wide Institutional Stock Movers (by NTD 億, TWSE + TPEX) -->
    {deriv_breadth_section}

    <section id="inst">
      <div class="sec-header">
        <div class="eyebrow">03 · Institutional Stock Movers (TWSE + TPEX · Ranked by NTD 億元)</div>
        <h2>全市場三大法人買賣超金額排行（上市＋上櫃 · 附股癌 EP 連動）</h2>
      </div>
      <div class="card">
        <div class="tabs" id="instTabs">
          <button class="tab-btn active" data-tab="both-buy" type="button">🤝 土洋同買 Top 15</button>
          <button class="tab-btn" data-tab="trust-vs-foreign" type="button">⚔️ 投信買・外資賣</button>
          <button class="tab-btn" data-tab="foreign-vs-trust" type="button">⚔️ 外資買・投信賣</button>
          <button class="tab-btn" data-tab="foreign-buy" type="button">🌍 外資買超 Top 15</button>
          <button class="tab-btn" data-tab="trust-buy" type="button">🏦 投信買超 Top 15</button>
          <button class="tab-btn" data-tab="both-sell" type="button">📉 土洋同賣 Top 15</button>
        </div>
        <div class="tab-panel active" id="panel-both-buy">{_render_stock_table_yi(inst['both_buy'])}</div>
        <div class="tab-panel" id="panel-trust-vs-foreign">{_render_stock_table_yi(inst['trust_buy_foreign_sell'])}</div>
        <div class="tab-panel" id="panel-foreign-vs-trust">{_render_stock_table_yi(inst['foreign_buy_trust_sell'])}</div>
        <div class="tab-panel" id="panel-foreign-buy">{_render_stock_table_yi(inst['top_foreign_buy'])}</div>
        <div class="tab-panel" id="panel-trust-buy">{_render_stock_table_yi(inst['top_trust_buy'])}</div>
        <div class="tab-panel" id="panel-both-sell">{_render_stock_table_yi(inst['both_sell'])}</div>
      </div>
    </section>

    <!-- Section 4: Official 32-Sector Heatmap -->
    <section id="heatmap">
      <div class="sec-header">
        <div class="eyebrow">04 · TWSE Official Sector Turnover Migration</div>
        <h2>證交所官方前 10 大活躍類股・近 {len(dates)} 日成交比重熱力遷移</h2>
      </div>
      <div class="card">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>官方類股</th>
                {rot_headers}
                <th class="num">今日 vs MA5</th>
                <th class="num">相對大盤</th>
              </tr>
            </thead>
            <tbody>{''.join(rot_rows)}</tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- Section 5: Market Trend -->
    <section id="trend">
      <div class="sec-header">
        <div class="eyebrow">05 · Market Flow History</div>
        <h2>近 {len(dates)} 交易日大盤籌碼與融資趨勢</h2>
      </div>
      <div class="card">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>日期</th>
                <th class="num">加權指數</th>
                <th class="num">漲跌幅</th>
                <th class="num">成交值(億)</th>
                <th class="num">電子比重</th>
                <th class="num">外資(億)</th>
                <th class="num">投信(億)</th>
                <th class="num">自營(億)</th>
                <th class="num">融資增減(億)</th>
              </tr>
            </thead>
            <tbody>{''.join(trend_trs)}</tbody>
          </table>
        </div>
      </div>
    </section>

    <div class="footer">
      資料來源：臺灣證券交易所（TWSE）＋ 證券櫃檯買賣中心（TPEX）公開盤後 API · 細分板塊設定檔 <code>config/tw_themes.yaml</code> · 僅供個人研究參考，不構成投資建議。
    </div>
  </main>

  <script>
    const FRAMES = {replay_json};
    let currentIdx = Math.max(0, FRAMES.length - 1);
    let selectedTheme = FRAMES.length && FRAMES[currentIdx].themes.length ? FRAMES[currentIdx].themes[0].name : null;
    let activeGroup = "all";
    let showTrails = true;
    let playTimer = null;

    const W = 740, H = 460, PAD_L = 56, PAD_R = 28, PAD_T = 34, PAD_B = 46;
    const PW = W - PAD_L - PAD_R, PH = H - PAD_T - PAD_B;

    // Fixed global symmetric bounds across all frames so animation movement is honest and smooth!
    let MAX_X = 12, MAX_Y = 12;
    FRAMES.forEach(f => f.themes.forEach(t => {{
      MAX_X = Math.max(MAX_X, Math.abs(t.flow_intensity));
      MAX_Y = Math.max(MAX_Y, Math.abs(t.flow_momentum));
    }}));
    MAX_X = Math.min(38, MAX_X * 1.15);
    MAX_Y = Math.min(38, MAX_Y * 1.15);

    const sx = v => PAD_L + ((v + MAX_X) / (2 * MAX_X)) * PW;
    const sy = v => PAD_T + ((MAX_Y - v) / (2 * MAX_Y)) * PH;
    const CX = sx(0), CY = sy(0);

    const TIDE_COLORS = {{
      rising_tide: "#dc2626",
      turning: "#2563eb",
      cooling: "#d97706",
      ebbing: "#16a34a"
    }};

    const fmtS = (v, sfx = "") => (v === null || v === undefined) ? "-" : ((v > 0 ? "+" : "") + Number(v).toFixed(2) + sfx);
    const twCls = v => (v > 0 ? "tw-up" : v < 0 ? "tw-down" : "tw-flat");

    // Build static SVG backdrop + reusable bubble nodes for smooth CSS transform animation!
    const svg = document.getElementById("tideSvg");
    const NS = "http://www.w3.org/2000/svg";
    function el(tag, attrs = {{}}, text = null) {{
      const n = document.createElementNS(NS, tag);
      for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
      if (text !== null) n.textContent = text;
      return n;
    }}

    function initSvg() {{
      svg.innerHTML = "";
      // Quadrant tints
      svg.appendChild(el("rect", {{ x: CX, y: PAD_T, width: PAD_L + PW - CX, height: CY - PAD_T, fill: "#dc2626", "fill-opacity": "0.06" }}));
      svg.appendChild(el("rect", {{ x: PAD_L, y: PAD_T, width: CX - PAD_L, height: CY - PAD_T, fill: "#2563eb", "fill-opacity": "0.04" }}));
      svg.appendChild(el("rect", {{ x: PAD_L, y: CY, width: CX - PAD_L, height: PAD_T + PH - CY, fill: "#16a34a", "fill-opacity": "0.06" }}));
      svg.appendChild(el("rect", {{ x: PAD_L, y: PAD_T, width: PW, height: PH, fill: "none", stroke: "#94a3b8", "stroke-opacity": "0.35" }}));
      // Zero axes
      svg.appendChild(el("line", {{ x1: CX, y1: PAD_T, x2: CX, y2: PAD_T + PH, stroke: "#64748b", "stroke-dasharray": "4 4", "stroke-width": "1.3" }}));
      svg.appendChild(el("line", {{ x1: PAD_L, y1: CY, x2: PAD_L + PW, y2: CY, stroke: "#64748b", "stroke-dasharray": "4 4", "stroke-width": "1.3" }}));
      // Corner titles
      svg.appendChild(el("text", {{ x: PAD_L + PW - 8, y: PAD_T + 18, "text-anchor": "end", "font-size": "12", "font-weight": "800", fill: "#dc2626" }}, "🌊 漲潮（法人買超且加速）"));
      svg.appendChild(el("text", {{ x: PAD_L + 8, y: PAD_T + 18, "text-anchor": "start", "font-size": "12", "font-weight": "800", fill: "#2563eb" }}, "🔄 轉折（賣壓收斂回流）"));
      svg.appendChild(el("text", {{ x: PAD_L + PW - 8, y: PAD_T + PH - 10, "text-anchor": "end", "font-size": "12", "font-weight": "800", fill: "#d97706" }}, "⏸️ 降溫（買超力道放緩）"));
      svg.appendChild(el("text", {{ x: PAD_L + 8, y: PAD_T + PH - 10, "text-anchor": "start", "font-size": "12", "font-weight": "800", fill: "#16a34a" }}, "🏖️ 退潮（賣壓加速）"));
      // Axis labels
      svg.appendChild(el("text", {{ x: PAD_L + PW / 2, y: H - 10, "text-anchor": "middle", "font-size": "11.5", "font-weight": "700", fill: "#64748b" }}, "法人資金強度（淨買賣超 ÷ 板塊成交 %）→ 越右買盤越強"));
      const yLbl = el("text", {{ x: 16, y: PAD_T + PH / 2, "text-anchor": "middle", "font-size": "11.5", "font-weight": "700", fill: "#64748b", transform: `rotate(-90 16 ${{PAD_T + PH / 2}})` }}, "潮汐動能（相對近3日加速）→ 越上越升溫");
      svg.appendChild(yLbl);

      svg.appendChild(el("g", {{ id: "trailsLayer" }}));
      svg.appendChild(el("g", {{ id: "bubblesLayer" }}));

      // Create persistent node group per theme so CSS transform animates smoothly!
      if (!FRAMES.length) return;
      const bLayer = document.getElementById("bubblesLayer");
      FRAMES[0].themes.forEach(t => {{
        const g = el("g", {{ class: "tide-node", "data-theme-name": t.name }});
        g.appendChild(el("title", {{}}, t.name));
        g.appendChild(el("circle", {{ cx: 0, cy: 0, r: 10, "stroke-width": 2 }}));
        g.appendChild(el("text", {{ x: 0, y: -14, "text-anchor": "middle", "font-size": "11", "font-weight": "700", fill: "currentColor" }}, t.name));
        g.addEventListener("click", () => {{
          selectedTheme = t.name;
          renderFrame(currentIdx);
        }});
        bLayer.appendChild(g);
      }});
    }}

    function buildDatePills() {{
      const wrap = document.getElementById("datePills");
      wrap.innerHTML = "";
      FRAMES.forEach((f, idx) => {{
        const b = document.createElement("button");
        b.type = "button";
        b.className = "day-chip" + (idx === currentIdx ? " active" : "");
        b.textContent = f.trade_date.slice(5);
        b.addEventListener("click", () => {{
          stopPlay();
          currentIdx = idx;
          renderFrame(currentIdx);
        }});
        wrap.appendChild(b);
      }});
    }}

    function renderInspector(themeObj, tradeDate) {{
      const box = document.getElementById("themeInspector");
      if (!themeObj) {{
        box.innerHTML = '<p class="muted-note">請選擇一個板塊泡泡。</p>';
        return;
      }}
      const rows = (themeObj.stocks || []).map(st => {{
        const mkt = st.market === "TPEX" ? '<span class="mkt-pill mkt-otc">櫃</span>' : '<span class="mkt-pill mkt-twse">市</span>';
        const goo = (st.gooaye || []).map(g => `<span class="gooaye-pill">🎙️EP${{g.ep}}</span>`).join("");
        const streak = st.foreign_streak > 0 ? `<span class="streak-up">外+${{st.foreign_streak}}</span>` :
                       st.foreign_streak < 0 ? `<span class="streak-down">外${{st.foreign_streak}}</span>` : "";
        return `
          <tr>
            <td>${{mkt}}<strong>${{st.symbol}}</strong> ${{st.name}}${{goo}}</td>
            <td class="num ${{twCls(st.pct)}}">${{fmtS(st.pct, "%")}}</td>
            <td class="num ${{twCls(st.foreign_yi)}}">${{fmtS(st.foreign_yi)}}</td>
            <td class="num ${{twCls(st.trust_yi)}}">${{fmtS(st.trust_yi)}}</td>
            <td class="num ${{twCls(st.total_yi)}}"><strong>${{fmtS(st.total_yi)}}</strong> ${{streak}}</td>
          </tr>`;
      }}).join("");

      box.innerHTML = `
        <div class="insp-head">
          <div>
            <span class="tide-pill t-${{themeObj.tide_code}}">${{themeObj.tide_label}}</span>
            <h3 style="margin-top:6px;">${{themeObj.name}} <span style="font-size:12.5px;color:var(--muted);">(${{themeObj.group}} · ${{tradeDate}})</span></h3>
          </div>
        </div>
        <div class="insp-kpis">
          <div class="insp-kpi"><div class="k">三大法人合計</div><div class="v ${{twCls(themeObj.total_yi)}}">${{fmtS(themeObj.total_yi, " 億")}}</div></div>
          <div class="insp-kpi"><div class="k">近 3 日累計</div><div class="v ${{twCls(themeObj.cum3_yi)}}">${{fmtS(themeObj.cum3_yi, " 億")}}</div></div>
          <div class="insp-kpi"><div class="k">外資 / 投信</div><div class="v"><span class="${{twCls(themeObj.foreign_yi)}}">${{fmtS(themeObj.foreign_yi)}}</span> / <span class="${{twCls(themeObj.trust_yi)}}">${{fmtS(themeObj.trust_yi)}}</span></div></div>
          <div class="insp-kpi"><div class="k">成分股均漲跌 / 成交</div><div class="v"><span class="${{twCls(themeObj.avg_pct)}}">${{fmtS(themeObj.avg_pct, "%")}}</span> · ${{themeObj.turnover_yi.toFixed(0)}}億</div></div>
        </div>
        <h4 style="font-size:12.5px;color:var(--muted);margin-bottom:6px;">成分股法人進出明細（單位：億元）</h4>
        <table class="stock-mini">
          <thead><tr><th>標的</th><th class="num">漲跌</th><th class="num">外資</th><th class="num">投信</th><th class="num">合計</th></tr></thead>
          <tbody>${{rows}}</tbody>
        </table>
      `;
    }}

    function renderFrame(idx) {{
      if (!FRAMES.length) return;
      const frame = FRAMES[idx];
      const m = frame.market;
      document.querySelectorAll("#datePills .day-chip").forEach((b, i) => b.classList.toggle("active", i === idx));

      document.getElementById("dayBanner").innerHTML = `
        <span><strong>${{frame.trade_date}}</strong>（第 ${{idx + 1}} / ${{FRAMES.length}} 交易日）</span>
        <span>加權 <span class="${{twCls(m.taiex_pct)}}"><strong>${{m.taiex_close.toLocaleString()}} (${{fmtS(m.taiex_pct, "%")}})</strong></span> ｜ 外資 <span class="${{twCls(m.foreign_net_yi)}}">${{fmtS(m.foreign_net_yi, "億")}}</span> ｜ 融資 <span class="${{twCls(m.margin_change_yi)}}">${{fmtS(m.margin_change_yi, "億")}}</span></span>
      `;

      const themeMap = Object.fromEntries(frame.themes.map(t => [t.name, t]));
      const trailsLayer = document.getElementById("trailsLayer");
      trailsLayer.innerHTML = "";

      document.querySelectorAll("#bubblesLayer .tide-node").forEach(node => {{
        const name = node.getAttribute("data-theme-name");
        const t = themeMap[name];
        const visible = t && (activeGroup === "all" || t.group === activeGroup);
        node.style.display = visible ? "" : "none";
        if (!visible) return;

        const x = sx(t.flow_intensity);
        const y = sy(t.flow_momentum);
        const r = Math.max(7, Math.min(26, 6.5 + Math.pow(Math.abs(t.total_yi), 0.48) * 2.1));
        const col = TIDE_COLORS[t.tide_code] || "#64748b";
        const isSel = (name === selectedTheme);

        node.style.transform = `translate(${{x.toFixed(1)}}px, ${{y.toFixed(1)}}px)`;
        node.classList.toggle("selected", isSel);
        const c = node.querySelector("circle");
        c.setAttribute("r", r.toFixed(1));
        c.setAttribute("fill", col);
        c.setAttribute("fill-opacity", isSel ? "0.42" : "0.22");
        c.setAttribute("stroke", col);
        const lbl = node.querySelector("text");
        lbl.setAttribute("y", (-(r + 4)).toFixed(1));
        lbl.textContent = (t.gooaye_hits > 0 ? "🎙️" : "") + t.name;
        node.querySelector("title").textContent =
          `${{t.name}} (${{t.tide_label}})｜三大 ${{fmtS(t.total_yi, "億")}}｜外資 ${{fmtS(t.foreign_yi, "億")}}｜投信 ${{fmtS(t.trust_yi, "億")}}｜強度 ${{fmtS(t.flow_intensity, "%")}}｜動能 ${{fmtS(t.flow_momentum)}}`;

        // Draw 3-day trail polyline for selected theme (or all visible themes faintly)
        if (showTrails && idx > 0) {{
          const startI = Math.max(0, idx - 3);
          const pts = [];
          for (let k = startI; k <= idx; k++) {{
            const tk = FRAMES[k].themes.find(z => z.name === name);
            if (tk) pts.push(`${{sx(tk.flow_intensity).toFixed(1)}},${{sy(tk.flow_momentum).toFixed(1)}}`);
          }}
          if (pts.length >= 2) {{
            trailsLayer.appendChild(el("polyline", {{
              points: pts.join(" "),
              fill: "none",
              stroke: col,
              "stroke-width": isSel ? "2.6" : "1.2",
              "stroke-opacity": isSel ? "0.85" : "0.28",
              "stroke-dasharray": isSel ? "none" : "3 3"
            }}));
          }}
        }}
      }});

      // Render theme leaderboard table synced with current Replay date
      const tbody = document.getElementById("themeTbody");
      const filteredThemes = frame.themes.filter(t => activeGroup === "all" || t.group === activeGroup);
      tbody.innerHTML = filteredThemes.map(t => `
        <tr class="clickable" data-tname="${{t.name}}" style="${{t.name === selectedTheme ? 'background:color-mix(in srgb, var(--accent) 12%, transparent);' : ''}}">
          <td><strong>${{t.name}}</strong> ${{t.gooaye_hits > 0 ? `<span class="gooaye-pill">🎙️${{t.gooaye_hits}}</span>` : ""}}</td>
          <td class="muted-num">${{t.group}}</td>
          <td class="num ${{twCls(t.total_yi)}}"><strong>${{fmtS(t.total_yi)}}</strong></td>
          <td class="num ${{twCls(t.foreign_yi)}}">${{fmtS(t.foreign_yi)}}</td>
          <td class="num ${{twCls(t.trust_yi)}}">${{fmtS(t.trust_yi)}}</td>
          <td class="num ${{twCls(t.dealer_yi)}}">${{fmtS(t.dealer_yi)}}</td>
          <td class="num ${{twCls(t.cum3_yi)}}">${{fmtS(t.cum3_yi)}}</td>
          <td class="num ${{twCls(t.avg_pct)}}">${{fmtS(t.avg_pct, "%")}}</td>
          <td><span class="tide-pill t-${{t.tide_code}}">${{t.tide_label}}</span></td>
        </tr>
      `).join("");
      tbody.querySelectorAll("tr").forEach(tr => tr.addEventListener("click", () => {{
        selectedTheme = tr.dataset.tname;
        renderFrame(currentIdx);
        document.getElementById("tide-replay").scrollIntoView({{ behavior: "smooth", block: "nearest" }});
      }}));

      renderInspector(themeMap[selectedTheme] || filteredThemes[0], frame.trade_date);
    }}

    function stopPlay() {{
      if (playTimer) {{
        clearInterval(playTimer);
        playTimer = null;
        document.getElementById("playBtn").textContent = `▶ 播放 ${{FRAMES.length}} 日動畫`;
      }}
    }}

    document.getElementById("playBtn").addEventListener("click", () => {{
      if (playTimer) {{ stopPlay(); return; }}
      currentIdx = 0;
      renderFrame(currentIdx);
      document.getElementById("playBtn").textContent = "⏸ 暫停回放";
      playTimer = setInterval(() => {{
        currentIdx++;
        if (currentIdx >= FRAMES.length) {{
          stopPlay();
          currentIdx = FRAMES.length - 1;
          return;
        }}
        renderFrame(currentIdx);
      }}, 1150);
    }});

    document.getElementById("trailToggle").addEventListener("change", e => {{
      showTrails = e.target.checked;
      renderFrame(currentIdx);
    }});

    document.querySelectorAll("#groupFilter .filter-btn").forEach(btn => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll("#groupFilter .filter-btn").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        activeGroup = btn.dataset.grp;
        renderFrame(currentIdx);
      }});
    }});

    document.querySelectorAll("#instTabs .tab-btn").forEach(btn => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll("#instTabs .tab-btn").forEach(b => b.classList.remove("active"));
        document.querySelectorAll("#inst .tab-panel").forEach(p => p.classList.remove("active"));
        btn.classList.add("active");
        document.getElementById("panel-" + btn.dataset.tab).classList.add("active");
      }});
    }});

    document.querySelectorAll("#marginTabs .tab-btn").forEach(btn => {{
      btn.addEventListener("click", () => {{
        document.querySelectorAll("#marginTabs .tab-btn").forEach(b => b.classList.remove("active"));
        document.querySelectorAll("#deep-margin .tab-panel").forEach(p => p.classList.remove("active"));
        btn.classList.add("active");
        document.getElementById("mpanel-" + btn.dataset.mtab).classList.add("active");
      }});
    }});

    const themeBtn = document.getElementById("themeBtn");
    themeBtn.addEventListener("click", () => {{
      const dark = document.documentElement.getAttribute("data-theme") === "dark";
      document.documentElement.setAttribute("data-theme", dark ? "light" : "dark");
      themeBtn.textContent = dark ? "切換深色模式" : "切換淺色模式";
    }});

    initSvg();
    buildDatePills();
    renderFrame(currentIdx);
  </script>
</body>
</html>
"""


def render_tw_flow_markdown(report: dict[str, Any], ai_commentary: str | None = None) -> str:
    m = report["latest_market"]
    cum5 = report["cum5"]
    lines = [
        f"# 🌊 台股資金潮汐與細分板塊日報（v2）｜{report['latest_date']}",
        "",
        f"- **加權指數**：`{m['taiex_close']:,.2f}`（`{_fmt_signed(m['taiex_change'])}` 點 / `{_fmt_signed(m['taiex_pct'], '%')}`）",
        f"- **類股總成交值**：`{m['total_turnover_yi']:,.1f}` 億｜**電子比重**：`{m['electronic_share_pct']:.2f}%`（5日均 `{cum5['avg_electronic_share_pct']:.2f}%`）",
        f"- **三大法人**：外資 `{_fmt_signed(m['foreign_net_yi'])}` 億（5日 `{_fmt_signed(cum5['foreign_net_yi'])}`）｜投信 `{_fmt_signed(m['trust_net_yi'])}` 億｜自營 `{_fmt_signed(m['dealer_net_yi'])}` 億",
        f"- **大盤融資金額**：餘額 `{m['margin_balance_yi']:,.1f}` 億｜單日增減 **`{_fmt_signed(m['margin_change_yi'])}` 億**（5日 `{_fmt_signed(cum5['margin_change_yi'])}` 億）",
        "",
        "## ⚡ 關鍵資金訊號",
    ]
    for s in report.get("signals", []):
        lines.append(f"- {s}")

    if ai_commentary:
        lines.extend(["", "## 🤖 AGY 盤後簡評", "", ai_commentary])

    lines.extend(["", "## 🌊 細分板塊法人買超 Top 6（上市＋上櫃真實金額）", "", "| 板塊 | 三大合計(億) | 外資(億) | 投信(億) | 近3日累計(億) | 狀態 |", "| --- | ---: | ---: | ---: | ---: | --- |"])
    for t in report.get("top_rising_themes", []):
        lines.append(
            f"| {t['name']} | {_fmt_signed(t['total_yi'])} | {_fmt_signed(t['foreign_yi'])} | "
            f"{_fmt_signed(t['trust_yi'])} | {_fmt_signed(t['cum3_yi'])} | {t['tide_label']} |"
        )

    lines.extend(["", "## 🏖️ 細分板塊法人賣超 Top 6", "", "| 板塊 | 三大合計(億) | 外資(億) | 投信(億) | 近3日累計(億) | 狀態 |", "| --- | ---: | ---: | ---: | ---: | --- |"])
    for t in report.get("top_ebbing_themes", []):
        lines.append(
            f"| {t['name']} | {_fmt_signed(t['total_yi'])} | {_fmt_signed(t['foreign_yi'])} | "
            f"{_fmt_signed(t['trust_yi'])} | {_fmt_signed(t['cum3_yi'])} | {t['tide_label']} |"
        )

    lines.extend(["", "## 🤝 土洋同買金額 Top 10（上市＋上櫃）", "", "| 標的 | 市場 | 外資(億) | 投信(億) | 合計(億) | 外/投連買 |", "| --- | --- | ---: | ---: | ---: | --- |"])
    for s in report["institutional"]["both_buy"][:10]:
        mkt = "上櫃" if s.get("market") == "TPEX" else "上市"
        lines.append(
            f"| {s['symbol']} {s['name']} | {mkt} | {_fmt_signed(s['foreign_yi'])} | "
            f"{_fmt_signed(s['trust_yi'])} | {_fmt_signed(s['total_yi'])} | 外{s['foreign_streak']:+d}日 / 投{s['trust_streak']:+d}日 |"
        )

    return "\n".join(lines).strip() + "\n"
