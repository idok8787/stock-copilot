---
name: discord-html-report
description: >-
  Use this skill whenever the user asks for an HTML report, interactive dashboard,
  K-line chart, money-flow replay, Gooaye episode report, macro brief, or any
  visual stock comparison file to be delivered as a Discord attachment (especially
  for reading on mobile).
---

# Discord Mobile HTML Report Delivery Skill

When communicating with the user through the Discord Stock Assistant, follow this
procedure whenever a visual `.html` report will make the answer much clearer or
when the user explicitly asks to receive an `.html` file.

## Procedure

1. **Choose the right `report_type` for `stock-platform/platform_prepare_html_report`**:
   - **台股資金潮汐 / 21日動畫 / 期權廣度 / 融資大戶** → `report_type: "tw_flow"`
   - **每日總經與 Fed 去雜訊早報** → `report_type: "macro"`
   - **股癌四層／五層深度報告（含展開原文與 Turn 3 標的推薦）** → 先用 `gooaye_list_episodes` 確認 DB 是否已有該集；**若沒有最新集數或指定集數，必須先呼叫 `platform_trigger_sync(target="gooaye", ...)` 跑完整官方管線**（寫入 SQLite 並產出 `data/reports/ep{N}_report.html`），再呼叫 `platform_prepare_html_report(report_type="gooaye", target="latest" | "<集數>")`。**禁止改用 `search_web` + `custom_html` 拼裝簡版替代。**
   - **單檔個股獨立 K 線圖（1 秒即時產出）** → `report_type: "kline"`, `target: "<股票代號如 2330>"`
   - **單檔個股完整五維決策儀表板** → `report_type: "stock_decision"`, `target: "<股票代號>"`
     - 若工具回報尚無該股的決策 HTML，先詢問或依指示呼叫 `platform_trigger_sync(target="stock_decision", symbol="...")` 後再呼叫 `platform_prepare_html_report`。
   - **多檔比較 / 客製化整理報告** → **優先使用上面的官方 `report_type`**（`gooaye` / `macro` / `tw_flow` / `kline` / `stock_decision`），避免手寫簡版替代正式報告。只有在確定沒有對應官方報告時，才用既有 MCP 工具取得 100% 真實數據，撰寫**精簡的語意 HTML 內容片段**（如 `<section>`、`<h2>`、`<table>`、`<ul>`、`<blockquote>`，**不用手寫 `<html>` / `<head>` / `<style>`**，系統會自動套用與 `127.0.0.1:8787` 一致的淺/深色 RWD 版型與 `localStorage` 主題同步），呼叫 `platform_prepare_html_report(report_type="custom_html", target="<主題英文檔名>", html_content="<內容HTML片段>")`。

2. **Attach the HTML file cleanly to your Discord reply**:
   - Inspect the JSON returned by `platform_prepare_html_report`.
   - When `ready == true`, copy the exact `attach_tag` string onto its own line at the very end of your response:
     ```text
     [[ATTACH: <file_path>]]
     ```
   - You may include multiple `[[ATTACH: ...]]` lines if sending more than one `.html` report.
   - The Discord Bot will automatically strip the `[[ATTACH: ...]]` tag from the text and upload the `.html` file(s) as native Discord file attachments.

3. **Keep the accompanying Discord message mobile-friendly**:
   - Provide a crisp 4–8 line executive summary (key numbers, verdict, or highlights) so the user can skim in 15 seconds on their phone before opening the attached `.html`.
   - Never fabricate numbers; cite only real values returned by `stock-platform` MCP tools.
