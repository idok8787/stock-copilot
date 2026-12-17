"""Zero-dependency local Dashboard Web Server (port 8787) indexing all HTML reports.

Serves:
- `/` : Dynamic overview portal with cards for latest TW Money Flow, Macro Brief, Gooaye Reports, Stock Decisions & K-Lines
- `/reports/...` : Static files from `data/reports/`
- `/exports/...` : Static files from `workspace/exports/`
- `/docs/...`    : Static files from `docs/` (e.g. architecture.html)
- `/health`      : Health check JSON (ready for future Cloudflare Tunnel)
"""

from __future__ import annotations

import html
import json
import mimetypes
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse


def _e(v: str) -> str:
    return html.escape(v)


def _scan_html_files(folder: Path, url_prefix: str, exclude_names: set[str] | None = None) -> list[dict[str, str]]:
    if not folder.exists():
        return []
    exclude = exclude_names or set()
    files = sorted(
        [p for p in folder.glob("*.html") if p.name not in exclude],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    out: list[dict[str, str]] = []
    for p in files:
        st = p.stat()
        out.append(
            {
                "name": p.name,
                "url": f"{url_prefix}/{p.name}",
                "updated": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                "size_kb": f"{st.st_size / 1024:.1f} KB",
            }
        )
    return out


def render_portal_html(root: Path) -> str:
    reports_dir = root / "data" / "reports"
    exports_dir = root / "workspace" / "exports"

    tw_flow_files = _scan_html_files(reports_dir / "tw_flow", "/reports/tw_flow", exclude_names={"latest.html"})
    macro_files = _scan_html_files(reports_dir / "macro", "/reports/macro", exclude_names={"latest.html"})
    gooaye_files = _scan_html_files(reports_dir, "/reports")
    stock_files = _scan_html_files(reports_dir / "stocks", "/reports/stocks")
    export_files = _scan_html_files(exports_dir, "/exports")

    latest_flow_url = "/reports/tw_flow/latest.html" if (reports_dir / "tw_flow" / "latest.html").exists() else (tw_flow_files[0]["url"] if tw_flow_files else "")
    latest_macro_url = "/reports/macro/latest.html" if (reports_dir / "macro" / "latest.html").exists() else (macro_files[0]["url"] if macro_files else "")
    latest_gooaye_url = gooaye_files[0]["url"] if gooaye_files else ""
    latest_stock_url = stock_files[0]["url"] if stock_files else ""

    def render_list(items: list[dict[str, str]], empty_text: str) -> str:
        if not items:
            return f'<p class="muted">{_e(empty_text)}</p>'
        lis = "".join(
            f'<li><a href="{_e(i["url"])}" target="_blank" rel="noopener">{_e(i["name"])}</a>'
            f'<span class="meta">{_e(i["updated"])} · {_e(i["size_kb"])}</span></li>'
            for i in items[:15]
        )
        return f'<ul class="file-list">{lis}</ul>'

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>台股投資情報平台 — 一鍵總覽中心</title>
  <style>
    :root {{
      --bg: #f4f7fb; --surface: #ffffff; --surface-alt: #eef3fa; --border: #dce4f0;
      --text: #152033; --muted: #5a6b82; --accent: #2563eb; --accent-soft: #dbeafe;
      --shadow: 0 8px 24px rgba(15, 23, 42, 0.06);
    }}
    [data-theme="dark"] {{
      --bg: #0a101f; --surface: #111a2e; --surface-alt: #17233b; --border: #243352;
      --text: #e6edf7; --muted: #94a3b8; --accent: #60a5fa; --accent-soft: rgba(59,130,246,.2);
      --shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft JhengHei", sans-serif; background: var(--bg); color: var(--text); line-height: 1.65; }}
    .wrap {{ max-width: 1180px; margin: 0 auto; padding: 28px 24px 64px; }}
    .head {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 24px; }}
    .head h1 {{ font-size: 26px; }}
    .btn {{ border: 1px solid var(--border); background: var(--surface); color: var(--text); padding: 7px 14px; border-radius: 9px; font-weight: 700; font-size: 13px; cursor: pointer; text-decoration: none; }}
    .quick-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 14px; margin-bottom: 28px; }}
    .q-card {{
      display: block; text-decoration: none; color: var(--text);
      background: var(--surface); border: 1px solid var(--border); border-top: 4px solid var(--accent);
      border-radius: 14px; padding: 18px 20px; box-shadow: var(--shadow); transition: transform .15s ease;
    }}
    .q-card:hover {{ transform: translateY(-2px); }}
    .q-card.c-teal {{ border-top-color: #0d9488; }}
    .q-card.c-amber {{ border-top-color: #d97706; }}
    .q-card.c-purple {{ border-top-color: #7c3aed; }}
    .q-card .tag {{ font-size: 11.5px; font-weight: 800; color: var(--muted); }}
    .q-card h2 {{ font-size: 18px; margin: 4px 0 6px; }}
    .q-card p {{ font-size: 13px; color: var(--muted); }}

    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 18px; }}
    .panel {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; box-shadow: var(--shadow); }}
    .panel h3 {{ font-size: 16.5px; margin-bottom: 12px; padding-bottom: 8px; border-bottom: 1px solid var(--border); }}
    .file-list {{ list-style: none; }}
    .file-list li {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px dashed var(--border); font-size: 13.8px; }}
    .file-list li:last-child {{ border-bottom: none; }}
    .file-list a {{ color: var(--accent); text-decoration: none; font-weight: 700; word-break: break-all; }}
    .file-list a:hover {{ text-decoration: underline; }}
    .meta {{ font-size: 11.8px; color: var(--muted); white-space: nowrap; }}
    .muted {{ color: var(--muted); font-size: 13.5px; }}
    .foot {{ margin-top: 36px; text-align: center; font-size: 12.5px; color: var(--muted); }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="head">
      <div>
        <h1>📊 台股投資情報平台 — 一鍵總覽中心</h1>
        <div class="muted">頁面自動掃描最新報告（更新時間：{now_str}）</div>
      </div>
      <div style="display:flex;gap:8px;">
        <a class="btn" href="/docs/architecture.html" target="_blank">🏗️ 系統架構圖</a>
        <button class="btn" id="themeBtn" type="button">切換深色模式</button>
      </div>
    </div>

    <div class="quick-grid">
      <a class="q-card" href="{_e(latest_flow_url or '#')}" target="_blank">
        <div class="tag">PHASE 2 / 2.5 · 最新盤後</div>
        <h2>🌊 台股資金潮汐＋期權廣度</h2>
        <p>30 細分板塊動態回放、外資期貨、散戶小台、個股融資與千張大戶</p>
      </a>
      <a class="q-card c-amber" href="{_e(latest_macro_url or '#')}" target="_blank">
        <div class="tag">PHASE 4 · 每日早報</div>
        <h2>🌐 總經與 Fed 去雜訊早報</h2>
        <p>全球 8 大總經定價、Grade A/B/C 查證事件、未來 7 天行事曆</p>
      </a>
      <a class="q-card c-teal" href="{_e(latest_gooaye_url or '#')}" target="_blank">
        <div class="tag">PHASE 1 · 輿情追蹤</div>
        <h2>🎙️ 股癌四層深度情報</h2>
        <p>摘要 Highlight、分段展開原文 [Pxx]、標的整理與社群勘誤</p>
      </a>
      <a class="q-card c-purple" href="{_e(latest_stock_url or '#')}" target="_blank">
        <div class="tag">PHASE 3 · 個股決策</div>
        <h2>🎯 個股五維決策與 K 線圖</h2>
        <p>獨立 K 線圖、月營收季報估值、法人融資大戶與 If-Then 劇本</p>
      </a>
    </div>

    <div class="grid">
      <div class="panel">
        <h3>🌊 台股資金潮汐日報（{len(tw_flow_files)}）</h3>
        {render_list(tw_flow_files, "尚未產出資金潮汐 HTML 報告")}
      </div>
      <div class="panel">
        <h3>🎯 個股決策與獨立 K 線（{len(stock_files)}）</h3>
        {render_list(stock_files, "尚未產出個股決策 HTML 報告")}
      </div>
      <div class="panel">
        <h3>🎙️ 股癌輿情報告（{len(gooaye_files)}）</h3>
        {render_list(gooaye_files, "尚未產出股癌 HTML 報告")}
      </div>
      <div class="panel">
        <h3>🌐 總經去雜訊早報（{len(macro_files)}）</h3>
        {render_list(macro_files, "尚未產出總經早報 HTML")}
      </div>
      <div class="panel">
        <h3>📁 Discord / AGY 自訂匯出報告（{len(export_files)}）</h3>
        {render_list(export_files, "尚無自訂匯出 HTML（可於 Discord 請助理產出）")}
      </div>
    </div>

    <div class="foot">
      Local Stock Platform Dashboard Server · Ready for Tailscale / Cloudflare Tunnel
    </div>
  </div>
  <script>
    const btn = document.getElementById("themeBtn");
    btn.addEventListener("click", () => {{
      const dark = document.documentElement.getAttribute("data-theme") === "dark";
      document.documentElement.setAttribute("data-theme", dark ? "light" : "dark");
      btn.textContent = dark ? "切換深色模式" : "切換淺色模式";
    }});
  </script>
</body>
</html>
"""


def make_handler(root: Path) -> type[BaseHTTPRequestHandler]:
    root = root.resolve()
    mounts = {
        "/reports/": (root / "data" / "reports").resolve(),
        "/exports/": (root / "workspace" / "exports").resolve(),
        "/docs/": (root / "docs").resolve(),
    }

    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            print(f"[DASHBOARD] {self.address_string()} - {format % args}")

        def _send_bytes(self, body: bytes, content_type: str, status: int = HTTPStatus.OK) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            if path in ("/", "/index.html"):
                body = render_portal_html(root).encode("utf-8")
                self._send_bytes(body, "text/html; charset=utf-8")
                return

            if path == "/health":
                body = json.dumps({"status": "ok", "service": "stock-platform-dashboard"}).encode("utf-8")
                self._send_bytes(body, "application/json; charset=utf-8")
                return

            for prefix, base_dir in mounts.items():
                if path.startswith(prefix):
                    rel = path[len(prefix) :].lstrip("/")
                    target = (base_dir / rel).resolve()
                    # Strict path traversal protection
                    if base_dir not in target.parents and target != base_dir:
                        self._send_bytes(b"Forbidden", "text/plain; charset=utf-8", HTTPStatus.FORBIDDEN)
                        return
                    if not target.is_file():
                        self._send_bytes(b"Not Found", "text/plain; charset=utf-8", HTTPStatus.NOT_FOUND)
                        return
                    mime, _ = mimetypes.guess_type(str(target))
                    ctype = mime or "application/octet-stream"
                    if ctype.startswith("text/") or ctype in ("application/json", "application/javascript"):
                        ctype += "; charset=utf-8"
                    self._send_bytes(target.read_bytes(), ctype)
                    return

            self._send_bytes(b"Not Found", "text/plain; charset=utf-8", HTTPStatus.NOT_FOUND)

    return DashboardHandler


def run_dashboard_server(root: Path, host: str = "127.0.0.1", port: int = 8787) -> None:
    server = ThreadingHTTPServer((host, port), make_handler(root))
    print(f"[DASHBOARD] Serving Stock Platform Portal at http://{host}:{port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[DASHBOARD] Stopped.")
    finally:
        server.server_close()
