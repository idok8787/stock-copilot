"""Local Dashboard Web Server (port 8787) with unified App Shell & hot-reloadable Model Settings.

Serves:
- `/`            : Overview portal inside unified sidebar App Shell (readable `<title>` labels)
- `/view?src=...`: Integrated iframe report viewer with back link, refresh & open-in-new-tab
- `/settings`    : Hot-reloadable AGY Model Routing UI (`config/models.yaml`)
- `/api/models`  : GET current policy JSON / POST updated policy (atomic write + live reload)
- `/reports/...` : Static files from `data/reports/`
- `/exports/...` : Static files from `workspace/exports/`
- `/docs/...`    : Static files from `docs/` (e.g. architecture.html)
- `/health`      : Health check JSON (ready for future Cloudflare Tunnel)
"""

from __future__ import annotations

import html
import json
import mimetypes
import re
import subprocess
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from stock_platform.agents.model_policy import (
    DEFAULT_TASK_TIERS,
    VALID_EFFORTS,
    ModelPolicyManager,
    save_models_yaml,
)
from stock_platform.agents.runner import _resolve_agy_binary

TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
ALLOWED_VIEW_PREFIXES = ("/reports/", "/exports/", "/docs/")
_MODEL_CACHE: dict[str, Any] = {"ts": 0.0, "models": []}
_MODEL_CACHE_TTL_SEC = 300.0


def _list_available_agy_models(*, force_refresh: bool = False) -> list[dict[str, str]]:
    """Query `agy.exe models` and cache the result for 5 minutes."""
    now = time.monotonic()
    if not force_refresh and _MODEL_CACHE["models"] and (now - float(_MODEL_CACHE["ts"])) < _MODEL_CACHE_TTL_SEC:
        return list(_MODEL_CACHE["models"])

    try:
        agy_bin = _resolve_agy_binary()
        proc = subprocess.run(
            [agy_bin, "models"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        models: list[dict[str, str]] = []
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                line = line.strip()
                if not line or line.lower().startswith("fetching "):
                    continue
                if "\t" in line:
                    mid, label = line.split("\t", 1)
                    models.append({"id": mid.strip(), "label": label.strip()})
                else:
                    parts = line.split(None, 1)
                    if parts:
                        models.append({"id": parts[0].strip(), "label": parts[1].strip() if len(parts) > 1 else parts[0].strip()})
        if models:
            _MODEL_CACHE["ts"] = now
            _MODEL_CACHE["models"] = models
            return list(models)
    except Exception:
        pass
    return list(_MODEL_CACHE["models"])


def _e(v: str) -> str:
    return html.escape(str(v), quote=True)


def _extract_html_title(path: Path) -> str:
    """Read just the first 4KB of an HTML report to extract a clean human-readable `<title>`."""
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            head = f.read(4096)
        m = TITLE_RE.search(head)
        if m:
            raw = html.unescape(re.sub(r"\s+", " ", m.group(1)).strip())
            if raw:
                return raw
    except OSError:
        pass
    # Fallback: clean filename stem
    stem = path.stem
    stem = re.sub(r"_\d{8}_\d{6}$", "", stem)
    return stem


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
        raw_url = f"{url_prefix}/{p.name}"
        out.append(
            {
                "name": p.name,
                "title": _extract_html_title(p),
                "url": raw_url,
                "view_url": f"/view?src={quote(raw_url, safe='/')}",
                "updated": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                "size_kb": f"{st.st_size / 1024:.1f} KB",
            }
        )
    return out


def _collect_portal_catalog(root: Path) -> dict[str, Any]:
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

    return {
        "tw_flow": tw_flow_files,
        "macro": macro_files,
        "gooaye": gooaye_files,
        "stocks": stock_files,
        "exports": export_files,
        "latest_flow_url": latest_flow_url,
        "latest_macro_url": latest_macro_url,
        "latest_gooaye_url": latest_gooaye_url,
        "latest_stock_url": latest_stock_url,
    }


def _shared_shell_css() -> str:
    return """
    :root {
      --bg: #f4f7fb; --surface: #ffffff; --surface-alt: #eef3fa; --border: #dce4f0;
      --text: #152033; --muted: #5a6b82; --accent: #2563eb; --accent-soft: #dbeafe;
      --ok: #15803d; --ok-bg: #dcfce7; --warn: #b45309; --warn-bg: #fef3c7; --err: #b91c1c; --err-bg: #fee2e2;
      --shadow: 0 8px 24px rgba(15, 23, 42, 0.06);
      --sidebar-w: 248px;
    }
    [data-theme="dark"] {
      --bg: #0a101f; --surface: #111a2e; --surface-alt: #17233b; --border: #243352;
      --text: #e6edf7; --muted: #94a3b8; --accent: #60a5fa; --accent-soft: rgba(59,130,246,.2);
      --ok: #4ade80; --ok-bg: rgba(34,197,94,.18); --warn: #fbbf24; --warn-bg: rgba(245,158,11,.18);
      --err: #f87171; --err-bg: rgba(239,68,68,.18);
      --shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang TC", "Microsoft JhengHei", sans-serif; background: var(--bg); color: var(--text); line-height: 1.6; }
    .app { display: flex; min-height: 100vh; }
    .sidebar {
      width: var(--sidebar-w); flex: 0 0 var(--sidebar-w);
      background: var(--surface); border-right: 1px solid var(--border);
      display: flex; flex-direction: column; position: sticky; top: 0; height: 100vh; padding: 16px 12px;
      overflow-y: auto; z-index: 30;
    }
    .brand { display: flex; align-items: center; gap: 8px; font-weight: 800; font-size: 15px; padding: 4px 8px 14px; border-bottom: 1px solid var(--border); margin-bottom: 12px; color: var(--text); text-decoration: none; }
    .brand .dot { width: 10px; height: 10px; border-radius: 999px; background: var(--accent); flex-shrink: 0; }
    .nav-group { font-size: 11px; font-weight: 800; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; padding: 10px 10px 4px; }
    .nav-link {
      display: flex; align-items: center; gap: 8px; padding: 8px 10px; border-radius: 9px;
      text-decoration: none; color: var(--muted); font-size: 13.5px; font-weight: 600; margin-bottom: 2px;
      transition: background .12s ease, color .12s ease;
    }
    .nav-link:hover { background: var(--surface-alt); color: var(--text); }
    .nav-link.active { background: var(--accent-soft); color: var(--accent); font-weight: 700; }
    .sidebar-foot { margin-top: auto; padding-top: 12px; border-top: 1px solid var(--border); display: grid; gap: 8px; }
    .btn {
      display: inline-flex; align-items: center; justify-content: center; gap: 6px;
      border: 1px solid var(--border); background: var(--surface); color: var(--text);
      padding: 7px 13px; border-radius: 9px; font-weight: 700; font-size: 13px;
      cursor: pointer; text-decoration: none; transition: background .12s ease;
    }
    .btn:hover { background: var(--surface-alt); }
    .btn-primary { background: var(--accent); border-color: var(--accent); color: #fff; }
    .btn-primary:hover { filter: brightness(0.95); background: var(--accent); }
    .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
    .topbar {
      display: flex; align-items: center; justify-content: space-between; gap: 12px;
      padding: 12px 22px; background: var(--surface); border-bottom: 1px solid var(--border);
      position: sticky; top: 0; z-index: 20;
    }
    .topbar-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
    .topbar-title { font-size: 15px; font-weight: 800; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .menu-btn { display: none; }
    .content { padding: 24px 26px 56px; max-width: 1200px; width: 100%; }
    .muted { color: var(--muted); font-size: 13px; }
    @media (max-width: 860px) {
      .sidebar { position: fixed; left: -260px; transition: left .18s ease; box-shadow: var(--shadow); }
      .sidebar.open { left: 0; }
      .menu-btn { display: inline-flex; }
      .content { padding: 16px 14px 48px; }
      .topbar { padding: 10px 14px; }
    }
    """


def _shared_theme_script() -> str:
    return """
  <script>
    (function() {
      const saved = localStorage.getItem("sp_theme") || "light";
      document.documentElement.setAttribute("data-theme", saved);
    })();
    function applyTheme(theme) {
      document.documentElement.setAttribute("data-theme", theme);
      localStorage.setItem("sp_theme", theme);
      const btn = document.getElementById("themeBtn");
      if (btn) btn.textContent = theme === "dark" ? "☀️ 切換淺色模式" : "🌙 切換深色模式";
      const frame = document.getElementById("reportFrame");
      if (frame) {
        try {
          if (frame.contentDocument && frame.contentDocument.documentElement) {
            frame.contentDocument.documentElement.setAttribute("data-theme", theme);
          }
        } catch (e) {}
      }
    }
    window.addEventListener("DOMContentLoaded", () => {
      applyTheme(localStorage.getItem("sp_theme") || "light");
      const btn = document.getElementById("themeBtn");
      if (btn) {
        btn.addEventListener("click", () => {
          const cur = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
          applyTheme(cur === "dark" ? "light" : "dark");
        });
      }
      const menuBtn = document.getElementById("menuBtn");
      const sidebar = document.getElementById("sidebar");
      if (menuBtn && sidebar) {
        menuBtn.addEventListener("click", () => sidebar.classList.toggle("open"));
      }
    });
  </script>
    """


def _render_shell(
    *,
    title: str,
    active_nav: str,
    catalog: dict[str, Any],
    topbar_title: str,
    topbar_actions_html: str = "",
    body_html: str,
    extra_css: str = "",
    full_bleed: bool = False,
) -> str:
    def _nav_item(key: str, href: str, label: str) -> str:
        cls = "nav-link active" if active_nav == key else "nav-link"
        return f'<a class="{cls}" href="{_e(href)}">{label}</a>'

    latest_links = []
    if catalog["latest_flow_url"]:
        latest_links.append(_nav_item("flow", f"/view?src={quote(catalog['latest_flow_url'], safe='/')}", "🌊 台股資金潮汐"))
    if catalog["latest_macro_url"]:
        latest_links.append(_nav_item("macro", f"/view?src={quote(catalog['latest_macro_url'], safe='/')}", "🌐 總經去雜訊早報"))
    if catalog["latest_gooaye_url"]:
        latest_links.append(_nav_item("gooaye", f"/view?src={quote(catalog['latest_gooaye_url'], safe='/')}", "🎙️ 股癌最新報告"))
    if catalog["latest_stock_url"]:
        latest_links.append(_nav_item("stocks", f"/view?src={quote(catalog['latest_stock_url'], safe='/')}", "🎯 個股決策報告"))

    content_cls = "content-bleed" if full_bleed else "content"
    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{_e(title)}</title>
  <style>
    {_shared_shell_css()}
    {extra_css}
  </style>
</head>
<body>
  <div class="app">
    <aside class="sidebar" id="sidebar">
      <a class="brand" href="/"><span class="dot"></span>台股投資情報平台</a>
      <div class="nav-group">導覽</div>
      {_nav_item("overview", "/", "🏠 總覽中心")}
      {_nav_item("settings", "/settings", "⚙️ 模型熱設定")}
      <div class="nav-group">最新報告</div>
      {"".join(latest_links) if latest_links else '<div class="muted" style="padding:6px 10px;">尚無報告</div>'}
      <div class="nav-group">系統文件</div>
      {_nav_item("arch", "/view?src=/docs/architecture.html", "🏗️ 系統架構圖")}
      <div class="sidebar-foot">
        <button class="btn" id="themeBtn" type="button">🌙 切換深色模式</button>
      </div>
    </aside>
    <div class="main">
      <header class="topbar">
        <div class="topbar-left">
          <button class="btn menu-btn" id="menuBtn" type="button">☰</button>
          <div class="topbar-title">{_e(topbar_title)}</div>
        </div>
        <div style="display:flex;gap:8px;align-items:center;">
          {topbar_actions_html}
        </div>
      </header>
      <div class="{content_cls}">
        {body_html}
      </div>
    </div>
  </div>
  {_shared_theme_script()}
</body>
</html>
"""


def render_portal_html(root: Path) -> str:
    catalog = _collect_portal_catalog(root)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def render_list(items: list[dict[str, str]], empty_text: str) -> str:
        if not items:
            return f'<p class="muted">{_e(empty_text)}</p>'
        lis = "".join(
            f'<li>'
            f'<div class="item-main">'
            f'<a href="{_e(i["view_url"])}">{_e(i["title"])}</a>'
            f'<div class="sub">{_e(i["name"])} · {_e(i["size_kb"])}</div>'
            f'</div>'
            f'<span class="meta">{_e(i["updated"])}</span>'
            f'</li>'
            for i in items[:15]
        )
        return f'<ul class="file-list">{lis}</ul>'

    def _qcard(href: str, cls: str, tag: str, h2: str, desc: str) -> str:
        view_href = f"/view?src={quote(href, safe='/')}" if href else "#"
        return (
            f'<a class="q-card {cls}" href="{_e(view_href)}">'
            f'<div class="tag">{tag}</div><h2>{h2}</h2><p>{desc}</p></a>'
        )

    extra_css = """
    .quick-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; margin-bottom: 24px; }
    .q-card {
      display: block; text-decoration: none; color: var(--text);
      background: var(--surface); border: 1px solid var(--border); border-top: 4px solid var(--accent);
      border-radius: 14px; padding: 16px 18px; box-shadow: var(--shadow); transition: transform .15s ease;
    }
    .q-card:hover { transform: translateY(-2px); }
    .q-card.c-teal { border-top-color: #0d9488; }
    .q-card.c-amber { border-top-color: #d97706; }
    .q-card.c-purple { border-top-color: #7c3aed; }
    .q-card .tag { font-size: 11px; font-weight: 800; color: var(--muted); }
    .q-card h2 { font-size: 16.5px; margin: 4px 0 6px; }
    .q-card p { font-size: 12.8px; color: var(--muted); }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 18px; }
    .panel { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; box-shadow: var(--shadow); }
    .panel h3 { font-size: 15.5px; margin-bottom: 12px; padding-bottom: 8px; border-bottom: 1px solid var(--border); }
    .file-list { list-style: none; }
    .file-list li { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; padding: 9px 0; border-bottom: 1px dashed var(--border); }
    .file-list li:last-child { border-bottom: none; }
    .item-main { min-width: 0; }
    .item-main a { color: var(--accent); text-decoration: none; font-weight: 700; font-size: 13.8px; display: block; word-break: break-word; }
    .item-main a:hover { text-decoration: underline; }
    .sub { font-size: 11.5px; color: var(--muted); margin-top: 2px; font-family: Consolas, monospace; }
    .meta { font-size: 11.5px; color: var(--muted); white-space: nowrap; padding-top: 2px; }
    .foot { margin-top: 28px; text-align: center; font-size: 12px; color: var(--muted); }
    """

    body_html = f"""
    <div style="margin-bottom:18px;">
      <div class="muted">頁面自動掃描最新報告（更新時間：{now_str}）· 點擊任意報告會在右側統一視窗內開啟</div>
    </div>
    <div class="quick-grid">
      {_qcard(catalog["latest_flow_url"], "", "PHASE 2 / 2.5 · 最新盤後", "🌊 台股資金潮汐＋期權廣度", "30 細分板塊動態回放、外資期貨、散戶小台與融資大戶")}
      {_qcard(catalog["latest_macro_url"], "c-amber", "PHASE 4 · 每日早報", "🌐 總經與 Fed 去雜訊早報", "全球總經定價、Grade A/B/C 查證事件、未來 7 天行事曆")}
      {_qcard(catalog["latest_gooaye_url"], "c-teal", "PHASE 1 · 輿情追蹤", "🎙️ 股癌四層深度情報", "摘要 Highlight、分段展開原文 [Pxx]、標的與社群勘誤")}
      {_qcard(catalog["latest_stock_url"], "c-purple", "PHASE 3 · 個股決策", "🎯 個股五維決策與 K 線圖", "獨立 K 線圖、月營收季報估值、法人融資與 If-Then 劇本")}
    </div>
    <div class="grid">
      <div class="panel"><h3>🌊 台股資金潮汐日報（{len(catalog['tw_flow'])}）</h3>{render_list(catalog['tw_flow'], "尚未產出資金潮汐 HTML 報告")}</div>
      <div class="panel"><h3>🎯 個股決策與獨立 K 線（{len(catalog['stocks'])}）</h3>{render_list(catalog['stocks'], "尚未產出個股決策 HTML 報告")}</div>
      <div class="panel"><h3>🎙️ 股癌輿情報告（{len(catalog['gooaye'])}）</h3>{render_list(catalog['gooaye'], "尚未產出股癌 HTML 報告")}</div>
      <div class="panel"><h3>🌐 總經去雜訊早報（{len(catalog['macro'])}）</h3>{render_list(catalog['macro'], "尚未產出總經早報 HTML")}</div>
      <div class="panel"><h3>📁 Discord / AGY 自訂匯出報告（{len(catalog['exports'])}）</h3>{render_list(catalog['exports'], "尚無自訂匯出 HTML（可於 Discord 請助理產出）")}</div>
    </div>
    <div class="foot">Local Stock Platform Dashboard Server · Ready for Tailscale / Cloudflare Tunnel</div>
    """

    return _render_shell(
        title="台股投資情報平台 — 總覽中心",
        active_nav="overview",
        catalog=catalog,
        topbar_title="📊 總覽中心",
        topbar_actions_html='<a class="btn" href="/settings">⚙️ 調整模型</a>',
        body_html=body_html,
        extra_css=extra_css,
    )


def render_viewer_html(root: Path, src_url: str, report_title: str) -> str:
    catalog = _collect_portal_catalog(root)
    active = "overview"
    if "/tw_flow/" in src_url:
        active = "flow"
    elif "/macro/" in src_url:
        active = "macro"
    elif "/stocks/" in src_url:
        active = "stocks"
    elif src_url.startswith("/docs/architecture"):
        active = "arch"
    elif src_url.startswith("/reports/ep"):
        active = "gooaye"

    extra_css = """
    .content-bleed { flex: 1; display: flex; flex-direction: column; min-height: 0; }
    .report-frame { width: 100%; flex: 1; min-height: calc(100vh - 57px); border: none; background: var(--bg); }
    """
    actions = (
        f'<a class="btn" href="/">← 總覽</a>'
        f'<button class="btn" type="button" onclick="document.getElementById(\'reportFrame\').contentWindow.location.reload()">↻ 重整</button>'
        f'<a class="btn" href="{_e(src_url)}" target="_blank" rel="noopener">↗ 新分頁開啟</a>'
    )
    body_html = f"""
    <iframe id="reportFrame" class="report-frame" src="{_e(src_url)}" onload="
      try {{
        const t = localStorage.getItem('sp_theme') || 'light';
        if (this.contentDocument && this.contentDocument.documentElement) {{
          this.contentDocument.documentElement.setAttribute('data-theme', t);
        }}
      }} catch (e) {{}}
    "></iframe>
    """
    return _render_shell(
        title=f"{report_title} — 台股投資情報平台",
        active_nav=active,
        catalog=catalog,
        topbar_title=report_title,
        topbar_actions_html=actions,
        body_html=body_html,
        extra_css=extra_css,
        full_bleed=True,
    )


def render_settings_html(root: Path) -> str:
    catalog = _collect_portal_catalog(root)
    extra_css = """
    .card { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 18px 20px; box-shadow: var(--shadow); margin-bottom: 18px; }
    .card h2 { font-size: 16px; margin-bottom: 4px; }
    .card .desc { font-size: 13px; color: var(--muted); margin-bottom: 14px; }
    table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
    th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); vertical-align: middle; }
    th { font-size: 12px; color: var(--muted); font-weight: 700; }
    input[type="text"], select {
      width: 100%; padding: 7px 10px; border-radius: 8px;
      border: 1px solid var(--border); background: var(--bg); color: var(--text);
      font-size: 13px; font-family: Consolas, "Microsoft JhengHei", monospace;
    }
    .row-flex { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .status-banner { display: none; padding: 10px 14px; border-radius: 10px; font-size: 13.5px; font-weight: 700; margin-bottom: 14px; }
    .status-banner.ok { display: block; background: var(--ok-bg); color: var(--ok); }
    .status-banner.err { display: block; background: var(--err-bg); color: var(--err); }
    .pill { font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; background: var(--surface-alt); color: var(--muted); font-family: Consolas, monospace; }
    """

    body_html = """
    <div id="statusBanner" class="status-banner"></div>
    <div class="card">
      <div class="row-flex" style="justify-content:space-between;margin-bottom:6px;">
        <div>
          <h2>1. 分級模型預設值（Tiers）</h2>
          <div class="desc" style="margin-bottom:0;">直接寫入 <code>config/models.yaml</code>；點開模型欄位即可從本機 <code>agy.exe</code> 即時清單選擇（包含 Helium 等最新模型），免重啟。</div>
        </div>
        <button class="btn" id="refreshModelsBtn" type="button">↻ 偵測可用模型</button>
      </div>
      <div class="muted" id="availableSummary" style="margin:8px 0 12px;">正在偵測本機可用模型…</div>
      <datalist id="agyModelList"></datalist>
      <table>
        <thead><tr><th style="width:120px;">Tier</th><th>模型 ID（AGY）</th><th style="width:130px;">Effort</th></tr></thead>
        <tbody id="tiersBody"></tbody>
      </table>
    </div>
    <div class="card">
      <h2>2. 各任務獨立覆寫（Tasks）</h2>
      <div class="desc">「模型覆寫」與「Effort 覆寫」留空代表自動繼承對應 Tier。</div>
      <table>
        <thead><tr><th style="width:170px;">任務鍵值</th><th>說明</th><th style="width:115px;">繼承 Tier</th><th style="width:230px;">模型覆寫（選填）</th><th style="width:120px;">Effort 覆寫</th></tr></thead>
        <tbody id="tasksBody"></tbody>
      </table>
    </div>
    <div class="card">
      <h2>3. Discord 行為</h2>
      <div class="row-flex" style="margin-top:8px;">
        <label style="display:flex;align-items:center;gap:8px;font-size:14px;font-weight:600;cursor:pointer;">
          <input type="checkbox" id="autoDeepToggle" style="width:16px;height:16px;" />
          啟用 <code>auto_deep</code>（Discord 偵測到決策／進出場關鍵字時自動升級為 <code>decision</code> tier）
        </label>
      </div>
    </div>
    <div class="row-flex">
      <button class="btn btn-primary" id="saveBtn" type="button">💾 儲存並立即套用</button>
      <button class="btn" id="reloadBtn" type="button">↻ 重新讀取檔案</button>
      <span class="muted" id="sourcePathLabel"></span>
    </div>

    <script>
      const TIER_OPTIONS = ["text", "chat", "decision", "claude"];
      const EFFORT_OPTIONS = ["low", "medium", "high"];
      let currentRaw = null;

      function showStatus(msg, kind) {
        const el = document.getElementById("statusBanner");
        el.textContent = msg;
        el.className = "status-banner " + kind;
      }

      function renderOptions(list, selected, includeBlankLabel) {
        let html = includeBlankLabel ? `<option value="">${includeBlankLabel}</option>` : "";
        for (const item of list) {
          html += `<option value="${item}" ${item === selected ? "selected" : ""}>${item}</option>`;
        }
        return html;
      }

      async function loadAvailableModels(force) {
        const summary = document.getElementById("availableSummary");
        summary.textContent = "正在偵測本機 agy.exe 可用模型…";
        try {
          const res = await fetch("/api/models/available" + (force ? "?refresh=1" : ""), { cache: "no-store" });
          const data = await res.json();
          const list = data.models || [];
          const dl = document.getElementById("agyModelList");
          dl.innerHTML = list.map((m) => `<option value="${m.id}">${m.label}</option>`).join("");
          if (list.length) {
            const heliumCount = list.filter((m) => m.id.toLowerCase().includes("helium")).length;
            summary.textContent = `✅ 已偵測到 ${list.length} 個可用模型${heliumCount ? `（含 ${heliumCount} 個 Helium 模型）` : ""}，點擊模型欄位可下拉選取。`;
          } else {
            summary.textContent = "⚠️ 暫時無法取得 agy.exe 模型清單，仍可手動輸入模型 ID。";
          }
        } catch (err) {
          summary.textContent = "⚠️ 偵測模型清單失敗，仍可手動輸入模型 ID。";
        }
      }

      async function loadModels() {
        const res = await fetch("/api/models", { cache: "no-store" });
        const data = await res.json();
        currentRaw = data;
        document.getElementById("sourcePathLabel").textContent = "設定檔：" + (data.source_path || "config/models.yaml");

        const tiersBody = document.getElementById("tiersBody");
        tiersBody.innerHTML = TIER_OPTIONS.map((name) => {
          const t = (data.tiers && data.tiers[name]) || { model: "", effort: "low" };
          return `
            <tr>
              <td><span class="pill">${name}</span></td>
              <td><input type="text" list="agyModelList" data-tier-model="${name}" value="${(t.model || "").replace(/"/g, "&quot;")}" /></td>
              <td><select data-tier-effort="${name}">${renderOptions(EFFORT_OPTIONS, t.effort || "low", null)}</select></td>
            </tr>`;
        }).join("");

        const tasksBody = document.getElementById("tasksBody");
        const taskEntries = Object.entries(data.raw_tasks || {});
        tasksBody.innerHTML = taskEntries.map(([key, cfg]) => {
          const tier = cfg.tier || "chat";
          const modelOvr = cfg.model || "";
          const effortOvr = cfg.effort || "";
          const desc = cfg.description || "";
          return `
            <tr data-task-key="${key}">
              <td><code>${key}</code></td>
              <td class="muted">${desc}</td>
              <td><select data-task-tier="${key}">${renderOptions(TIER_OPTIONS, tier, null)}</select></td>
              <td><input type="text" list="agyModelList" data-task-model="${key}" value="${modelOvr.replace(/"/g, "&quot;")}" placeholder="（繼承 Tier）" /></td>
              <td><select data-task-effort="${key}">${renderOptions(EFFORT_OPTIONS, effortOvr, "繼承")}</select></td>
            </tr>`;
        }).join("");

        document.getElementById("autoDeepToggle").checked = Boolean(data.discord && data.discord.auto_deep);
      }

      async function saveModels() {
        const tiers = {};
        for (const name of TIER_OPTIONS) {
          tiers[name] = {
            model: document.querySelector(`[data-tier-model="${name}"]`).value.trim(),
            effort: document.querySelector(`[data-tier-effort="${name}"]`).value,
          };
        }
        const tasks = {};
        const rows = document.querySelectorAll("tr[data-task-key]");
        rows.forEach((tr) => {
          const key = tr.getAttribute("data-task-key");
          const prev = (currentRaw && currentRaw.raw_tasks && currentRaw.raw_tasks[key]) || {};
          tasks[key] = {
            tier: tr.querySelector(`[data-task-tier="${key}"]`).value,
            model: tr.querySelector(`[data-task-model="${key}"]`).value.trim(),
            effort: tr.querySelector(`[data-task-effort="${key}"]`).value,
            description: prev.description || "",
          };
        });
        const payload = {
          tiers,
          tasks,
          discord: { auto_deep: document.getElementById("autoDeepToggle").checked },
        };
        const res = await fetch("/api/models", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const out = await res.json();
        if (!res.ok || !out.ok) {
          showStatus("儲存失敗：" + (out.error || res.statusText), "err");
          return;
        }
        showStatus("✅ 已寫入 config/models.yaml 並熱重載生效（免重啟 Discord Bot）！", "ok");
        await loadModels();
      }

      document.getElementById("saveBtn").addEventListener("click", saveModels);
      document.getElementById("refreshModelsBtn").addEventListener("click", () => loadAvailableModels(true));
      document.getElementById("reloadBtn").addEventListener("click", async () => {
        await loadModels();
        showStatus("↻ 已從磁碟重新載入最新設定。", "ok");
      });
      loadModels().catch((err) => showStatus("讀取設定失敗：" + err, "err"));
      loadAvailableModels(false);
    </script>
    """

    return _render_shell(
        title="模型熱設定 — 台股投資情報平台",
        active_nav="settings",
        catalog=catalog,
        topbar_title="⚙️ AGY 模型熱設定",
        topbar_actions_html='<a class="btn" href="/">← 總覽</a>',
        body_html=body_html,
        extra_css=extra_css,
    )


def _serialize_models_payload(manager: ModelPolicyManager) -> dict[str, Any]:
    policy = manager.reload()
    data = policy.to_dict()
    raw_tasks: dict[str, dict[str, Any]] = {}
    all_keys = list(DEFAULT_TASK_TIERS.keys()) + [k for k in policy.tasks.keys() if k not in DEFAULT_TASK_TIERS]
    for key in all_keys:
        cfg = policy.tasks.get(key) or {}
        raw_tasks[key] = {
            "tier": str(cfg.get("tier") or DEFAULT_TASK_TIERS.get(key, "chat")),
            "model": str(cfg.get("model") or "").strip(),
            "effort": str(cfg.get("effort") or "").strip().lower(),
            "description": str(cfg.get("description") or "").strip(),
        }
    data["raw_tasks"] = raw_tasks
    return data


def make_handler(root: Path) -> type[BaseHTTPRequestHandler]:
    root = root.resolve()
    policy_manager = ModelPolicyManager(root)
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

        def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            self._send_bytes(body, "application/json; charset=utf-8", status)

        def _resolve_mounted_file(self, req_path: str) -> tuple[Path | None, int]:
            for prefix, base_dir in mounts.items():
                if req_path.startswith(prefix):
                    rel = req_path[len(prefix) :].lstrip("/")
                    target = (base_dir / rel).resolve()
                    if base_dir not in target.parents and target != base_dir:
                        return None, HTTPStatus.FORBIDDEN
                    if not target.is_file():
                        return None, HTTPStatus.NOT_FOUND
                    return target, HTTPStatus.OK
            return None, HTTPStatus.NOT_FOUND

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            if path in ("/", "/index.html"):
                body = render_portal_html(root).encode("utf-8")
                self._send_bytes(body, "text/html; charset=utf-8")
                return

            if path == "/settings":
                body = render_settings_html(root).encode("utf-8")
                self._send_bytes(body, "text/html; charset=utf-8")
                return

            if path == "/view":
                qs = parse_qs(parsed.query)
                src = unquote((qs.get("src") or [""])[0]).strip()
                if not any(src.startswith(p) for p in ALLOWED_VIEW_PREFIXES):
                    self._send_bytes(b"Forbidden or invalid src", "text/plain; charset=utf-8", HTTPStatus.BAD_REQUEST)
                    return
                target, st = self._resolve_mounted_file(src)
                if target is None:
                    self._send_bytes(b"Not Found" if st == HTTPStatus.NOT_FOUND else b"Forbidden", "text/plain; charset=utf-8", st)
                    return
                title = _extract_html_title(target) if target.suffix.lower() == ".html" else target.name
                body = render_viewer_html(root, src, title).encode("utf-8")
                self._send_bytes(body, "text/html; charset=utf-8")
                return

            if path == "/api/models/available":
                qs = parse_qs(parsed.query)
                force = (qs.get("refresh") or [""])[0] in ("1", "true", "yes")
                self._send_json({"models": _list_available_agy_models(force_refresh=force)})
                return

            if path == "/api/models":
                self._send_json(_serialize_models_payload(policy_manager))
                return

            if path == "/health":
                self._send_json({"status": "ok", "service": "stock-platform-dashboard"})
                return

            target, st = self._resolve_mounted_file(path)
            if target is not None:
                mime, _ = mimetypes.guess_type(str(target))
                ctype = mime or "application/octet-stream"
                if ctype.startswith("text/") or ctype in ("application/json", "application/javascript"):
                    ctype += "; charset=utf-8"
                self._send_bytes(target.read_bytes(), ctype)
                return

            self._send_bytes(b"Not Found" if st == HTTPStatus.NOT_FOUND else b"Forbidden", "text/plain; charset=utf-8", st)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            if path != "/api/models":
                self._send_json({"ok": False, "error": "Not Found"}, HTTPStatus.NOT_FOUND)
                return

            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json({"ok": False, "error": "Invalid Content-Length"}, HTTPStatus.BAD_REQUEST)
                return
            if length <= 0 or length > 64 * 1024:
                self._send_json({"ok": False, "error": "Invalid request body size"}, HTTPStatus.BAD_REQUEST)
                return

            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                tiers = payload.get("tiers")
                tasks = payload.get("tasks") or {}
                discord_cfg = payload.get("discord") or {}
                if not isinstance(tiers, dict):
                    raise ValueError("`tiers` must be an object")
                for name in ("text", "chat", "decision", "claude"):
                    t = tiers.get(name) or {}
                    if not str(t.get("model") or "").strip():
                        raise ValueError(f"Tier `{name}` model cannot be empty")
                    eff = str(t.get("effort") or "low").strip().lower()
                    if eff not in VALID_EFFORTS:
                        raise ValueError(f"Tier `{name}` effort must be one of {sorted(VALID_EFFORTS)}")

                auto_deep = bool(discord_cfg.get("auto_deep", True))
                save_models_yaml(
                    policy_manager.config_path,
                    tiers=tiers,
                    tasks=tasks if isinstance(tasks, dict) else {},
                    auto_deep=auto_deep,
                )
                refreshed = _serialize_models_payload(policy_manager)
                self._send_json({"ok": True, "policy": refreshed})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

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
