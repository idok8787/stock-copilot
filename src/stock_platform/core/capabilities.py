"""Single CapabilityRegistry exposing all Phase 1–4 stock platform tools uniformly.

Used by:
1. Local stdio MCP Server (so `agy.exe` calls our platform tools natively!)
2. Future Streamable HTTP MCP Server (for Meta Muse)
3. Discord Bot fast-path commands (!kline, !flow, !chips, !raw, !watchlist)
4. CLI utility (scripts/platform_tool.py)
"""

from __future__ import annotations

import html as _html
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from stock_platform.agents.analysts.html_renderer import render_html_report
from stock_platform.analytics.kline import analyze_kline, render_standalone_kline_html
from stock_platform.analytics.stock_aggregator import build_stock_research_packet
from stock_platform.analytics.tw_breadth import compute_market_breadth
from stock_platform.analytics.tw_money_flow import analyze_tw_money_flow
from stock_platform.collectors.tw_deep_chips import TwDeepChipsStore
from stock_platform.collectors.tw_derivatives import TwDerivativesStore, analyze_derivatives
from stock_platform.storage.gooaye_db import GooayeStore
from stock_platform.storage.macro_db import MacroBriefStore
from stock_platform.storage.platform_db import PlatformStore
from stock_platform.storage.tw_flow_db import TwFlowStore


def _wrap_custom_html(body_html: str, *, title: str) -> str:
    """Wrap a custom Discord/AGY HTML fragment in the unified Stock Platform theme."""
    safe_title = _html.escape(title)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_title}</title>
  <style>
    :root {{
      --bg: #f4f7fb; --surface: #ffffff; --surface-alt: #eef3fa; --border: #dce4f0;
      --text: #152033; --muted: #5a6b82; --accent: #2563eb; --accent-soft: #dbeafe;
      --tw-up: #dc2626; --tw-down: #15803d; --amber: #b45309;
      --shadow: 0 8px 24px rgba(15, 23, 42, 0.06);
    }}
    [data-theme="dark"] {{
      --bg: #0a101f; --surface: #111a2e; --surface-alt: #17233b; --border: #243352;
      --text: #e6edf7; --muted: #94a3b8; --accent: #60a5fa; --accent-soft: rgba(59,130,246,.2);
      --tw-up: #f87171; --tw-down: #4ade80; --amber: #fbbf24;
      --shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang TC", "Microsoft JhengHei", sans-serif; background: var(--bg); color: var(--text); line-height: 1.66; }}
    .topbar {{ position: sticky; top: 0; z-index: 30; backdrop-filter: blur(12px); background: color-mix(in srgb, var(--surface) 90%, transparent); border-bottom: 1px solid var(--border); }}
    .topbar-inner {{ max-width: 1080px; margin: 0 auto; padding: 12px 20px; display: flex; align-items: center; justify-content: space-between; gap: 12px; }}
    .brand {{ font-weight: 800; font-size: 15px; display: flex; align-items: center; gap: 8px; }}
    .pill {{ background: var(--accent-soft); color: var(--accent); font-size: 11px; font-weight: 800; padding: 2px 9px; border-radius: 999px; }}
    .btn {{ border: 1px solid var(--border); background: var(--surface-alt); color: var(--text); padding: 6px 12px; border-radius: 8px; font-size: 12.5px; font-weight: 700; cursor: pointer; }}
    .container {{ max-width: 1080px; margin: 0 auto; padding: 22px 20px 64px; }}
    .report-body {{ background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 22px 24px; box-shadow: var(--shadow); }}
    .report-body h1 {{ font-size: 22px; margin-bottom: 12px; }}
    .report-body h2 {{ font-size: 18px; margin: 22px 0 10px; padding-bottom: 6px; border-bottom: 1px solid var(--border); color: var(--accent); }}
    .report-body h3 {{ font-size: 15.5px; margin: 16px 0 8px; }}
    .report-body p {{ margin-bottom: 10px; font-size: 14.5px; }}
    .report-body ul, .report-body ol {{ margin: 8px 0 12px 20px; font-size: 14.5px; }}
    .report-body li {{ margin-bottom: 6px; }}
    .report-body blockquote {{ background: var(--surface-alt); border-left: 4px solid var(--accent); border-radius: 8px; padding: 12px 14px; margin: 12px 0; }}
    .report-body table {{ width: 100%; border-collapse: collapse; margin: 12px 0; font-size: 13.5px; display: block; overflow-x: auto; }}
    .report-body th, .report-body td {{ border: 1px solid var(--border); padding: 8px 10px; text-align: left; white-space: nowrap; }}
    .report-body th {{ background: var(--surface-alt); font-weight: 700; }}
    .report-body code {{ background: var(--surface-alt); padding: 1px 6px; border-radius: 5px; font-family: Consolas, monospace; font-size: 12.8px; }}
    .foot {{ margin-top: 22px; text-align: center; font-size: 12px; color: var(--muted); }}
    @media (max-width: 640px) {{
      .container {{ padding: 14px 12px 48px; }}
      .report-body {{ padding: 16px 14px; border-radius: 12px; }}
    }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand"><span>{safe_title}</span><span class="pill">自訂報告</span></div>
      <button class="btn" id="themeBtn" type="button">🌙 深色模式</button>
    </div>
  </header>
  <main class="container">
    <article class="report-body">
      {body_html}
    </article>
    <div class="foot">產出時間：{now_str} · 台股投資情報平台統一版型 · 僅供研究參考，非投資建議</div>
  </main>
  <script>
    (function() {{
      const saved = localStorage.getItem("sp_theme") || "light";
      document.documentElement.setAttribute("data-theme", saved);
      const btn = document.getElementById("themeBtn");
      const sync = (t) => {{
        document.documentElement.setAttribute("data-theme", t);
        localStorage.setItem("sp_theme", t);
        if (btn) btn.textContent = t === "dark" ? "☀️ 淺色模式" : "🌙 深色模式";
      }};
      sync(saved);
      if (btn) btn.addEventListener("click", () => sync(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));
    }})();
  </script>
</body>
</html>
"""


@dataclass(slots=True)
class Capability:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[dict[str, Any]], dict[str, Any]]


class CapabilityRegistry:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.db_path = self.root / "data" / "stock_platform.db"
        self.themes_path = self.root / "config" / "tw_themes.yaml"
        self.gooaye_store = GooayeStore(self.db_path)
        self.tw_store = TwFlowStore(self.db_path)
        self.deriv_store = TwDerivativesStore(self.db_path)
        self.deep_store = TwDeepChipsStore(self.db_path)
        self.macro_store = MacroBriefStore(self.db_path)
        self.platform_store = PlatformStore(self.db_path)
        self._caps: dict[str, Capability] = {}
        self._register_all()

    def register(self, cap: Capability) -> None:
        self._caps[cap.name] = cap

    def list_specs(self) -> list[dict[str, Any]]:
        return [
            {
                "name": c.name,
                "description": c.description,
                "inputSchema": c.input_schema,
            }
            for c in self._caps.values()
        ]

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        if name not in self._caps:
            raise KeyError(f"Unknown capability: '{name}'. Available: {list(self._caps.keys())}")
        return self._caps[name].handler(arguments or {})

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------
    def _gooaye_list_episodes(self, args: dict[str, Any]) -> dict[str, Any]:
        limit = int(args.get("limit", 10))
        with self.gooaye_store._connect() as conn:
            rows = conn.execute(
                """
                SELECT episode_number, title, published_date, source_url,
                       CASE WHEN analysis_json IS NOT NULL THEN 1 ELSE 0 END AS analyzed
                FROM gooaye_episodes
                ORDER BY episode_number DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return {"episodes": [dict(r) for r in rows]}

    def _gooaye_get_episode(self, args: dict[str, Any]) -> dict[str, Any]:
        ep = args.get("episode", "latest")
        with self.gooaye_store._connect() as conn:
            if str(ep).lower() == "latest":
                row = conn.execute(
                    "SELECT episode_number, analysis_json FROM gooaye_episodes WHERE analysis_json IS NOT NULL ORDER BY episode_number DESC LIMIT 1"
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT episode_number, analysis_json FROM gooaye_episodes WHERE episode_number = ?",
                    (int(ep),),
                ).fetchone()
        if not row or not row["analysis_json"]:
            return {"error": f"找不到 EP{ep} 的已分析報告，可先執行 platform_trigger_sync(target='gooaye')。"}
        return json.loads(row["analysis_json"])

    def _gooaye_get_section_text(self, args: dict[str, Any]) -> dict[str, Any]:
        ep = int(args["episode"])
        sec_id = str(args["section_id"]).strip().upper()
        res = self.gooaye_store.get_section_text(ep, sec_id)
        if not res:
            return {"error": f"找不到 EP{ep} 的分段 {sec_id}。"}
        return res

    def _gooaye_search_opinions(self, args: dict[str, Any]) -> dict[str, Any]:
        query = str(args["query"]).strip()
        limit = int(args.get("limit", 8))
        with self.gooaye_store._connect() as conn:
            stock_rows = conn.execute(
                """
                SELECT episode_number, published_date, name, ticker, origin, stance,
                       thesis, evidence_quote, section_ref, paragraph_ref
                FROM gooaye_stock_items
                WHERE ticker LIKE ? OR name LIKE ? OR thesis LIKE ?
                ORDER BY episode_number DESC LIMIT ?
                """,
                (f"%{query}%", f"%{query}%", f"%{query}%", limit),
            ).fetchall()
        para_hits = self.gooaye_store.search_paragraphs(query, limit=min(limit, 5))
        return {
            "query": query,
            "stock_opinions": [dict(r) for r in stock_rows],
            "transcript_hits": [
                {
                    "episode_number": p["episode_number"],
                    "paragraph_id": p["paragraph_id"],
                    "heading": p["heading"],
                    "snippet": p["content"][:320],
                }
                for p in para_hits
            ],
        }

    def _tw_get_money_flow(self, args: dict[str, Any]) -> dict[str, Any]:
        days = int(args.get("lookback_days", 10))
        rep = analyze_tw_money_flow(self.tw_store, lookback_days=days, themes_path=self.themes_path)
        deriv = analyze_derivatives(self.deriv_store, limit=days)
        breadth = compute_market_breadth(self.tw_store, max_days=65)
        # Return compact high-signal summary (excluding huge per-day constituent replay frames)
        return {
            "latest_date": rep["latest_date"],
            "latest_market": rep["latest_market"],
            "cum5": rep["cum5"],
            "signals": rep["signals"] + deriv.get("signals", []) + breadth.get("signals", []),
            "derivatives_latest": deriv.get("latest"),
            "breadth_latest": breadth.get("latest"),
            "top_rising_themes": [
                {k: v for k, v in t.items() if k != "stocks"} for t in rep["top_rising_themes"]
            ],
            "top_ebbing_themes": [
                {k: v for k, v in t.items() if k != "stocks"} for t in rep["top_ebbing_themes"]
            ],
            "both_buy_top10": rep["institutional"]["both_buy"][:10],
            "trust_buy_foreign_sell_top8": rep["institutional"]["trust_buy_foreign_sell"][:8],
            "foreign_buy_trust_sell_top8": rep["institutional"]["foreign_buy_trust_sell"][:8],
        }

    def _tw_get_theme_detail(self, args: dict[str, Any]) -> dict[str, Any]:
        q = str(args["theme_name"]).strip()
        rep = analyze_tw_money_flow(self.tw_store, lookback_days=10, themes_path=self.themes_path)
        matched = [t for t in rep["latest_themes"] if q.lower() in t["name"].lower() or q.lower() in t["group"].lower()]
        if not matched:
            return {
                "error": f"找不到板塊 '{q}'",
                "available_themes": [t["name"] for t in rep["latest_themes"]],
            }
        return {"latest_date": rep["latest_date"], "matched_themes": matched}

    def _tw_get_margin_highlights(self, args: dict[str, Any]) -> dict[str, Any]:
        days = self.tw_store.get_recent_market_days(limit=1)
        dt = str(args.get("date") or (days[-1]["trade_date"] if days else ""))
        return self.deep_store.get_market_margin_highlights(dt)

    def _market_analyze_kline(self, args: dict[str, Any]) -> dict[str, Any]:
        sym = str(args["symbol"]).strip()
        period = str(args.get("period", "1y"))
        interval = str(args.get("interval", "1d"))
        res = analyze_kline(sym, period=period, interval=interval)
        return {k: v for k, v in res.items() if k != "chart_candles"}

    def _stock_get_full_packet(self, args: dict[str, Any]) -> dict[str, Any]:
        sym = str(args["symbol"]).strip()
        period = str(args.get("period", "1y"))
        pkt = build_stock_research_packet(
            sym, db_path=self.db_path, themes_path=self.themes_path, period=period
        )
        pkt["kline"] = {k: v for k, v in pkt["kline"].items() if k != "chart_candles"}
        return pkt

    def _macro_get_daily_brief(self, args: dict[str, Any]) -> dict[str, Any]:
        with self.macro_store._connect() as conn:
            row = conn.execute(
                "SELECT brief_date, market_snapshot_json, verified_brief_json FROM macro_daily_briefs ORDER BY brief_date DESC LIMIT 1"
            ).fetchone()
        if not row or not row["verified_brief_json"]:
            return {"error": "尚無總經去雜訊早報，請先執行 platform_trigger_sync(target='macro')。"}
        return {
            "brief_date": row["brief_date"],
            "market_snapshot": json.loads(row["market_snapshot_json"]),
            "brief": json.loads(row["verified_brief_json"]),
        }

    def _watchlist_manage(self, args: dict[str, Any]) -> dict[str, Any]:
        action = str(args.get("action", "list")).lower()
        if action == "add":
            return self.platform_store.add_watchlist(str(args["symbol"]), str(args.get("note", "")))
        if action == "remove":
            return self.platform_store.remove_watchlist(str(args["symbol"]))
        return {"watchlist": self.platform_store.list_watchlist()}

    def _platform_trigger_sync(self, args: dict[str, Any]) -> dict[str, Any]:
        """Trigger deterministic data syncs safely (tw_flow / gooaye / macro / stock_decision)."""
        target = str(args["target"]).strip().lower()
        py = sys.executable
        if target == "tw_flow":
            days = int(args.get("days", 5))
            cmd = [py, str(self.root / "scripts" / "run_tw_money_flow.py"), "--days", str(days)]
        elif target == "gooaye":
            cmd = [py, str(self.root / "scripts" / "run_gooaye_pipeline.py")]
            if args.get("episode"):
                cmd.extend(["--episode", str(int(args["episode"]))])
        elif target == "macro":
            cmd = [py, str(self.root / "scripts" / "run_macro_brief.py")]
        elif target == "stock_decision":
            sym = str(args.get("symbol", "")).strip()
            if not sym:
                return {"error": "target='stock_decision' 需要提供 symbol（例如 '2330'）。"}
            cmd = [py, str(self.root / "scripts" / "run_stock_decision.py"), sym]
        else:
            return {"error": f"不支援的 target='{target}'，可用：tw_flow, gooaye, macro, stock_decision"}

        proc = subprocess.run(
            cmd,
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {
            "target": target,
            "returncode": proc.returncode,
            "stdout_tail": proc.stdout[-1200:],
            "stderr_tail": proc.stderr[-500:] if proc.returncode != 0 else "",
        }

    def _platform_prepare_html_report(self, args: dict[str, Any]) -> dict[str, Any]:
        """Locate or generate a self-contained HTML report and return its verified path + [[ATTACH:...]] tag."""
        rtype = str(args["report_type"]).strip().lower()
        target = str(args.get("target") or "").strip()
        reports_dir = self.root / "data" / "reports"
        exports_dir = self.root / "workspace" / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)

        out_path: Path | None = None

        if rtype == "tw_flow":
            cand = reports_dir / "tw_flow" / "latest.html"
            if cand.exists():
                out_path = cand
            else:
                matches = sorted((reports_dir / "tw_flow").glob("tw_flow_*.html"), reverse=True)
                out_path = matches[0] if matches else None

        elif rtype == "macro":
            cand = reports_dir / "macro" / "latest.html"
            if cand.exists():
                out_path = cand
            else:
                matches = sorted((reports_dir / "macro").glob("macro_*_brief.html"), reverse=True)
                out_path = matches[0] if matches else None

        elif rtype == "gooaye":
            if target and target.lower() != "latest":
                ep_num = int(re.sub(r"[^0-9]", "", target))
            else:
                with self.gooaye_store._connect() as conn:
                    row = conn.execute(
                        "SELECT episode_number FROM gooaye_episodes WHERE analysis_json IS NOT NULL ORDER BY episode_number DESC LIMIT 1"
                    ).fetchone()
                if not row:
                    return {"ready": False, "error": "資料庫中尚無已分析的股癌集數。"}
                ep_num = int(row["episode_number"])
            cand = reports_dir / f"ep{ep_num}_report.html"
            if not cand.exists():
                with self.gooaye_store._connect() as conn:
                    row = conn.execute(
                        "SELECT analysis_json FROM gooaye_episodes WHERE episode_number = ?",
                        (ep_num,),
                    ).fetchone()
                if not row or not row["analysis_json"]:
                    return {"ready": False, "error": f"找不到 EP{ep_num} 分析資料。"}
                analysis = json.loads(row["analysis_json"])
                sec_paras = {
                    s["section_id"]: self.gooaye_store.get_paragraph_range(ep_num, s["start_paragraph"], s["end_paragraph"])
                    for s in analysis.get("sections", [])
                }
                cand.write_text(render_html_report(analysis, section_paragraphs=sec_paras), encoding="utf-8")
            out_path = cand

        elif rtype == "kline":
            if not target:
                return {"ready": False, "error": "report_type='kline' 需要提供股票代號 target（例：'2330'）。"}
            kdata = analyze_kline(target, period="1y", interval="1d")
            stock_dir = reports_dir / "stocks"
            stock_dir.mkdir(parents=True, exist_ok=True)
            cand = stock_dir / f"{kdata['symbol']}_{kdata['as_of_date']}_kline.html"
            cand.write_text(render_standalone_kline_html(kdata), encoding="utf-8")
            out_path = cand

        elif rtype == "stock_decision":
            if not target:
                return {"ready": False, "error": "report_type='stock_decision' 需要提供股票代號 target（例：'2330'）。"}
            sym = target.upper().replace(".TW", "").replace(".TWO", "")
            matches = sorted((reports_dir / "stocks").glob(f"{sym}_*_decision.html"), reverse=True)
            if not matches:
                return {
                    "ready": False,
                    "error": f"尚無 {sym} 的五維決策 HTML，請先呼叫 platform_trigger_sync(target='stock_decision', symbol='{sym}') 產出。",
                }
            out_path = matches[0]

        elif rtype == "custom_html":
            html_content = str(args.get("html_content") or "").strip()
            if not html_content:
                return {"ready": False, "error": "report_type='custom_html' 需要提供內容（HTML 片段或完整 HTML）。"}
            safe_stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", target or "custom_report").strip("_") or "custom_report"
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            cand = exports_dir / f"{safe_stem}_{ts}.html"
            if "<html" not in html_content.lower():
                html_content = _wrap_custom_html(html_content, title=safe_stem.replace("_", " "))
            cand.write_text(html_content, encoding="utf-8")
            out_path = cand

        else:
            return {"ready": False, "error": f"不支援的 report_type='{rtype}'"}

        if not out_path or not out_path.exists():
            return {"ready": False, "error": f"找不到 {rtype} 的 HTML 報告，請先同步資料。"}

        resolved = str(out_path.resolve())
        return {
            "ready": True,
            "report_type": rtype,
            "file_name": out_path.name,
            "file_path": resolved,
            "size_kb": round(out_path.stat().st_size / 1024, 1),
            "attach_tag": f"[[ATTACH: {resolved}]]",
        }

    def _market_get_live_quotes(self, args: dict[str, Any]) -> dict[str, Any]:
        """0-Token deterministic intraday quote fetcher (Yahoo Finance chart API, .TW + .TWO fallback)."""
        import requests

        raw_syms = args.get("symbols") or []
        if isinstance(raw_syms, str):
            raw_syms = [s.strip() for s in raw_syms.split(",") if s.strip()]
        symbols = [str(s).strip().upper() for s in raw_syms if str(s).strip()]
        if not symbols:
            return {"quotes": {}, "errors": ["symbols 不可為空"]}

        headers = {"User-Agent": "Mozilla/5.0"}
        quotes: dict[str, dict[str, Any]] = {}
        errors: dict[str, str] = {}

        for sym in symbols[:30]:
            candidates = [sym] if "." in sym else [f"{sym}.TW", f"{sym}.TWO"]
            fetched = None
            last_err = ""
            for ticker in candidates:
                url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=5m&range=1d"
                try:
                    resp = requests.get(url, headers=headers, timeout=8)
                    if resp.status_code != 200:
                        last_err = f"HTTP {resp.status_code}"
                        continue
                    data = resp.json()
                    res_list = (data.get("chart") or {}).get("result") or []
                    if not res_list:
                        last_err = "no result"
                        continue
                    meta = res_list[0].get("meta") or {}
                    price = meta.get("regularMarketPrice")
                    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
                    if price is None:
                        continue
                    chg_pct = round(((float(price) - float(prev)) / float(prev)) * 100, 2) if prev else 0.0
                    fetched = {
                        "symbol": sym,
                        "ticker": ticker,
                        "price": round(float(price), 2),
                        "prev_close": round(float(prev), 2) if prev else None,
                        "change_pct": chg_pct,
                        "volume": int(meta.get("regularMarketVolume") or 0),
                        "currency": meta.get("currency") or "TWD",
                        "market_time": meta.get("regularMarketTime"),
                    }
                    break
                except Exception as exc:
                    last_err = str(exc)
            if fetched:
                quotes[sym] = fetched
            else:
                errors[sym] = last_err or "quote unavailable"

        return {
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "quotes": quotes,
            "errors": errors,
        }

    def _register_all(self) -> None:
        self.register(
            Capability(
                name="gooaye_list_episodes",
                description="列出本機資料庫已收錄與分析的股癌 Podcast 集數列表。",
                input_schema={"type": "object", "properties": {"limit": {"type": "integer", "default": 10}}},
                handler=self._gooaye_list_episodes,
            )
        )
        self.register(
            Capability(
                name="gooaye_get_episode",
                description="取得股癌最新一集或指定集數的完整四層情報報告（摘要、主題分段、標的立場、Threads/社群比對）。",
                input_schema={
                    "type": "object",
                    "properties": {"episode": {"type": ["integer", "string"], "default": "latest", "description": "集數編號如 710 或 'latest'"}},
                },
                handler=self._gooaye_get_episode,
            )
        )
        self.register(
            Capability(
                name="gooaye_get_section_text",
                description="調閱股癌指定集數與主題段（如 S1, S2, S3）的未改寫完整逐字稿原文 [Pxx-Pyy]。",
                input_schema={
                    "type": "object",
                    "required": ["episode", "section_id"],
                    "properties": {
                        "episode": {"type": "integer"},
                        "section_id": {"type": "string", "description": "如 S1, S2, S3"},
                    },
                },
                handler=self._gooaye_get_section_text,
            )
        )
        self.register(
            Capability(
                name="gooaye_search_opinions",
                description="依股票代號或關鍵字（如 2330, AMD, 養牛, 光通）跨期檢索股癌歷期立場與逐字稿原話。",
                input_schema={
                    "type": "object",
                    "required": ["query"],
                    "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "default": 8}},
                },
                handler=self._gooaye_search_opinions,
            )
        )
        self.register(
            Capability(
                name="tw_get_money_flow",
                description="取得最新台股資金流全景：加權指數、外資/投信/融資、30大細分板塊潮汐（漲潮/退潮）、土洋同買對作、TAIFEX 外資台指期空單與散戶小台多空比、全市場廣度（站上20MA與拉積盤偵測）。",
                input_schema={"type": "object", "properties": {"lookback_days": {"type": "integer", "default": 10}}},
                handler=self._tw_get_money_flow,
            )
        )
        self.register(
            Capability(
                name="tw_get_theme_detail",
                description="鑽取單一細分台股板塊（如 晶圓代工、散熱模組、AI伺服器ODM、光通訊/CPO、資服/企業SI、金控防禦）的成分股外資投信金額與股癌連動。",
                input_schema={
                    "type": "object",
                    "required": ["theme_name"],
                    "properties": {"theme_name": {"type": "string"}},
                },
                handler=self._tw_get_theme_detail,
            )
        )
        self.register(
            Capability(
                name="tw_get_margin_highlights",
                description="取得全市場（上市＋上櫃）個股融資大減斷頭 Top、融資急增 Top、高融資使用率警戒與借券賣出激增排行（附集保 TDCC 千張大戶持股比）。",
                input_schema={"type": "object", "properties": {"date": {"type": "string", "description": "選填 YYYY-MM-DD"}}},
                handler=self._tw_get_margin_highlights,
            )
        )
        self.register(
            Capability(
                name="market_analyze_kline",
                description="獨立 K 線技術分析引擎（0 Token）：計算均線排列、RSI、KD、MACD、布林通道、ATR、K棒型態、關鍵支撐壓力與客觀拉回/突破/停損價位和 R:R 盈虧比。",
                input_schema={
                    "type": "object",
                    "required": ["symbol"],
                    "properties": {
                        "symbol": {"type": "string", "description": "台股代號如 2330, 3653, 5274"},
                        "period": {"type": "string", "default": "1y"},
                        "interval": {"type": "string", "default": "1d"},
                    },
                },
                handler=self._market_analyze_kline,
            )
        )
        self.register(
            Capability(
                name="stock_get_full_packet",
                description="一次取得單檔台股完整確定性五維數據（獨立K線＋近12月營收＋季報三率＋PE/PB估值＋近7日外資投信與融資借券集保千張大戶＋所屬板塊潮汐＋股癌歷期提及），適合做進出場決策研判。",
                input_schema={
                    "type": "object",
                    "required": ["symbol"],
                    "properties": {"symbol": {"type": "string"}, "period": {"type": "string", "default": "1y"}},
                },
                handler=self._stock_get_full_packet,
            )
        )
        self.register(
            Capability(
                name="macro_get_daily_brief",
                description="取得最新每日總經與 Fed 去雜訊早報（全球8大定價指標＋Grade A/B/C 分級事件＋台股板塊影響＋未來7-14天行事曆）。",
                input_schema={"type": "object", "properties": {}},
                handler=self._macro_get_daily_brief,
            )
        )
        self.register(
            Capability(
                name="watchlist_manage",
                description="查詢或管理使用者的個人自選股清單（action: list / add / remove）。",
                input_schema={
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["list", "add", "remove"], "default": "list"},
                        "symbol": {"type": "string"},
                        "note": {"type": "string"},
                    },
                },
                handler=self._watchlist_manage,
            )
        )
        self.register(
            Capability(
                name="platform_trigger_sync",
                description="手動觸發平台更新最新資料或重產報告（target: tw_flow / gooaye / macro / stock_decision）。",
                input_schema={
                    "type": "object",
                    "required": ["target"],
                    "properties": {
                        "target": {"type": "string", "enum": ["tw_flow", "gooaye", "macro", "stock_decision"]},
                        "symbol": {"type": "string"},
                        "episode": {"type": "integer"},
                        "days": {"type": "integer"},
                    },
                },
                handler=self._platform_trigger_sync,
            )
        )
        self.register(
            Capability(
                name="platform_prepare_html_report",
                description="準備或即時產出可透過 Discord 手機直接開啟的離線單檔 .html 報告，回傳安全路徑與 [[ATTACH: ...]] 附檔標記。支援 tw_flow / macro / gooaye / kline / stock_decision / custom_html。",
                input_schema={
                    "type": "object",
                    "required": ["report_type"],
                    "properties": {
                        "report_type": {
                            "type": "string",
                            "enum": ["tw_flow", "macro", "gooaye", "kline", "stock_decision", "custom_html"],
                        },
                        "target": {"type": "string", "description": "股票代號(如 2330)、股癌集數(如 710 或 latest)或 custom_html 檔名前綴"},
                        "html_content": {"type": "string", "description": "僅 report_type='custom_html' 時提供；可直接給內容 HTML 片段（系統會自動套用平台淺/深色一致版型），亦可給完整 HTML"},
                    },
                },
                handler=self._platform_prepare_html_report,
            )
        )
        self.register(
            Capability(
                name="market_get_live_quotes",
                description="0-Token 盤中即時報價查詢（支援上市 .TW 與上櫃 .TWO），供 5 分鐘監控規則與停損檢查使用。",
                input_schema={
                    "type": "object",
                    "required": ["symbols"],
                    "properties": {
                        "symbols": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "台股代號清單，例如 ['2330', '2317', '3653']",
                        }
                    },
                },
                handler=self._market_get_live_quotes,
            )
        )
