# 私人台股投資情報平台 × AGY 助理 — 完整實裝系統架構 (v1.0)

> 互動圖解版請用瀏覽器開啟 [architecture.html](./architecture.html)（或透過本機總覽儀表板 `http://127.0.0.1:8787/` 瀏覽各項最新報告）。
> 分階段實作規格書請參閱 [specs/README.md](./specs/README.md)，待辦項目見 [todo/backlog.md](./todo/backlog.md)。

---

## 1. 核心設計原則

1. **確定性數學 0 Token，AI 專注研究推理**：所有報價、K 線指標、法人金額、30 大細分板塊潮汐、TAIFEX 期權、個股融資/借券、TDCC 千張大戶與市場廣度全由 Python 確定性計算；AI 絕不心算或捏造數字。
2. **Approach B（本機 `agy.exe` 無頭 CLI）**：直接複用主機已登入的 Antigravity 個人帳號額度，免額外儲值 API Key，並搭配 `agy usage` 做前後額度監測與 Quota Guard。
3. **最小權限安全邊界**：不開啟 `--dangerously-skip-permissions`，無頭模式僅透過 [config/agy_mcp_settings.json](../config/agy_mcp_settings.json) 放行 `mcp(stock-platform/*)` 與唯讀工具，其餘寫檔／指令均自動拒絕。
4. **分級省額度模型路由**：大量文本清洗／去雜訊／日常查詢走輕量模型（`gemini-4-hydrogen-low` / `medium`），進出場決策與深度整理才升至旗艦模型（`gemini-4-neon-medium`），並可隨時分流至獨立額度池（`claude-sonnet-5-5-medium`）。
5. **手機優先體驗**：Discord 內建即時「思考與 MCP 工具軌跡卡」、底部「單題額度消耗帳單」、以及透過 `discord-html-report` Skill 直接傳送離線互動 `.html` 圖表附件。

---

## 2. 系統全景架構圖

```mermaid
flowchart TB
    USER["使用者（手機 Discord / 本機瀏覽器）"]

    subgraph OPS["Windows 開機自動常駐層 (Startup VBS)"]
        VBS["Startup/StockPlatformAutoStart.vbs\n(--boot 延遲 8s 隱藏啟動)"]
        SUP["scripts/run_platform_services.py\n(單實例 Mutex · 斷線自動重啟 · UTF-8 輪替 Log)"]
    end

    subgraph L1["Layer 1 · 對外互動與呈現層"]
        DC["Discord Bot (feijei_bot)\n• 0-Token 快捷指令 (!flow/!kline/!chips/!html/!usage)\n• 每頻道獨立 --resume 記憶\n• 即時思考與 MCP 工具軌跡卡 (stream-json Embed)\n• 每題前後額度差值監測與帳單\n• [[ATTACH]] 白名單 .html 附件上傳"]
        WEB["一鍵總覽儀表板 Web Server\nhttp://127.0.0.1:8787/\n(未來直連 Cloudflare Tunnel B 方案)"]
    end

    subgraph L2["Layer 2 · AGY 推理與分級路由層"]
        POL["ModelPolicy (分級路由)\n• Tier 1 Text: gemini-4-hydrogen-low\n• Tier 2 Chat: gemini-4-hydrogen-medium\n• Tier 3 Decision: gemini-4-neon-medium\n• Claude Pool: claude-sonnet-5-5-medium"]
        AGY["本機 agy.exe (Approach B)\n• --output-format stream-json\n• --settings agy_mcp_settings.json (最小權限)\n• 專屬 workspace/ + discord-html-report Skill"]
        MCP["Stdio MCP Server (stock-platform)\nscripts/run_mcp_server.py (按需喚起)"]
    end

    CAP["CapabilityRegistry (單一能力註冊表 · 13 項工具)"]

    subgraph L3["Layer 3 · 四大業務分析管線 (Phase 1 ~ 4)"]
        P1["Phase 1 · 股癌輿情 (whatmkreallysaid)\n4 層單 Session 分析 + [Pxx] 原文展開 + Threads 比對\n(預設 Tier 1: hydrogen-low)"]
        P2["Phase 2 & 2.5 · 台股資金流潮汐 v2 (0 Token)\nTWSE/TPEX 30 板塊 + 21 日動畫 + TAIFEX 期權\n個股融資/借券 + TDCC 千張大戶 + 20MA 市場廣度"]
        P3["Phase 3 · 獨立 K 線 + 5 維度個股決策\n獨立 K 線引擎 (0 Token, SVG) +\nFinMind 營收財報 + 籌碼 + 輿情 -> If-Then 價位決策\n(預設 Tier 3: neon-medium)"]
        P4["Phase 4 · 每日總經 & Fed 去雜訊早報\nFed/CNBC/Yahoo TW RSS + 市場定價快照\n事件聚類 + Grade A/B/C 查證 + 雜訊剔除\n(預設 Tier 1: hydrogen-low)"]
    end

    subgraph L4["Layer 4 · 本機儲存與資料來源"]
        DB[("SQLite WAL\ndata/stock_platform.db\n• gooaye_* (含 FTS5)\n• tw_* (板塊/期權/融資/集保)\n• macro_briefs\n• watchlist / channel_sessions / usage_logs")]
        REP["靜態互動 HTML 報告\ndata/reports/ & workspace/exports/"]
        EXT["免費公開資料源\nwhatmkreallysaid · TWSE · TPEX · TAIFEX\nTDCC OpenData · FinMind · Yahoo Finance · Fed/CNBC RSS"]
    end

    TODO["[TODO] 未來擴充\nCloudflare Tunnel + Email OTP\nMeta Muse Remote MCP"]

    VBS --> SUP
    SUP --> DC
    SUP --> WEB
    USER <-->|Gateway WebSocket| DC
    USER <-->|HTTP :8787| WEB
    WEB -.->|未來| TODO
    DC --> POL --> AGY
    DC -->|0-Token 快指令| CAP
    AGY <-->|Stdio MCP| MCP --> CAP
    CAP --> P1 & P2 & P3 & P4
    P1 & P2 & P3 & P4 <--> DB
    P1 & P2 & P3 & P4 --> REP
    EXT --> P1 & P2 & P3 & P4
    REP --> WEB
    REP -->|[[ATTACH]]| DC
```

---

## 3. 完整模組與目錄地圖

| 層級 | 檔案／資料夾 | 職責 |
|---|---|---|
| **開機常駐與維運** | `Startup/StockPlatformAutoStart.vbs`、`scripts/start_stock_platform.vbs`、`scripts/run_platform_services.py`、`scripts/manage_services.py`、`scripts/*.bat` | Windows 開機隱藏啟動、單實例 Mutex、自動重啟 Watchdog、UTF-8 輪替日誌（`logs/`） |
| **對外互動通道** | `src/stock_platform/channels/discord_bot.py`、`dashboard_server.py`、`mcp_server.py` | Discord 助理（即時軌跡 Embed + 額度帳單 + 附件）、`:8787` 總覽頁、Stdio MCP Server |
| **統一能力層** | `src/stock_platform/core/capabilities.py` | 單一註冊 13 項工具，同時供 Discord 0-Token 指令與 `stock-platform` MCP 使用 |
| **AGY 執行與分級** | `src/stock_platform/agents/runner.py`、`model_policy.py`、`config/agy_mcp_settings.json`、`workspace/.agents/skills/discord-html-report/SKILL.md` | `agy.exe` Headless/Stream-JSON 封裝、3+1 分級模型路由、前後額度差值、Quota Guard、HTML Skill |
| **Phase 1 股癌** | `collectors/whatmkreallysaid.py`、`storage/gooaye_db.py`、`agents/analysts/gooaye.py`、`html_renderer.py`、`scripts/run_gooaye_pipeline.py` | 逐字稿爬取、詞典校正、`[Pxx]` 錨點、單 Session 四層分析、可展開原文 HTML 報告 |
| **Phase 2 & 2.5 資金流** | `collectors/twse_flow.py`、`tw_derivatives.py`、`tw_deep_chips.py`、`analytics/tw_money_flow.py`、`tw_breadth.py`、`tw_flow_html.py`、`config/tw_themes.yaml`、`scripts/run_tw_money_flow.py` | 上市櫃 30 細分板塊潮汐、21 日動畫重播、TAIFEX 期權、個股融資/借券、TDCC 千張大戶、市場廣度 |
| **Phase 3 K 線與決策** | `analytics/kline.py`、`collectors/tw_fundamentals.py`、`analytics/stock_aggregator.py`、`agents/analysts/stock_decision.py`、`stock_decision_html.py`、`scripts/analyze_kline.py`、`scripts/run_stock_decision.py` | 可獨立外部調用的 0-Token K 線引擎（SVG + 價位框）＋ 5 維度綜合進出場決策 HTML |
| **Phase 4 總經早報** | `collectors/macro_news.py`、`storage/macro_db.py`、`agents/analysts/macro_verifier.py`、`analytics/macro_brief_html.py`、`scripts/run_macro_brief.py` | 總經市場定價快照、多源 RSS 去重、A/B/C 可信度查證與雜訊過濾早報 |
| **共用資料庫** | `storage/platform_db.py` → `data/stock_platform.db` | SQLite WAL 單庫整合：自選股 `watchlist`、頻道記憶 `channel_sessions`、逐題額度紀錄 `usage_logs` 與各階段資料表 |

---

## 4. MCP 能力清單（`stock-platform` · 13 項工具）

| 分類 | 工具名稱 | 功能 |
|---|---|---|
| **股癌輿情** | `gooaye_list_episodes`、`gooaye_get_episode`、`gooaye_get_section_text`、`gooaye_search_opinions` | 查集數、四層報告、調閱 `[Pxx]` 未改寫原文、跨期檢索標的立場 |
| **台股資金與籌碼** | `tw_get_money_flow`、`tw_get_theme_detail`、`tw_get_margin_highlights` | 大盤/期權/廣度/30 板塊潮汐、單板塊成分股鑽取、融資斷頭與高資使用率 Top |
| **個股技術與決策** | `market_analyze_kline`、`stock_get_full_packet` | 獨立 K 線技術評分與價位框、5 維度完整研究包（K 線+營收財報+法人/融資/集保+股癌） |
| **總經早報** | `macro_get_daily_brief` | 取得今日去雜訊 A/B/C 總經與 Fed 事件早報 |
| **平台管理與交付** | `watchlist_manage`、`platform_trigger_sync`、`platform_prepare_html_report` | 自選股增刪查、觸發資料同步、準備/產出互動 `.html` 並回傳 `[[ATTACH]]` 附件路徑 |

---

## 5. 模型分級與額度監控設計

| 層級 | `.env` 參數 | 預設模型 | 額度池 | 適用任務 |
|---|---|---|---|---|
| **0 Token** | — | 純 Python | 免費 | `!flow`、`!margin`、`!kline`、`!chips`、`!html`、`!raw`、`!usage`、`!mode`、`!trace`、`!watchlist` |
| **Tier 1（文本）** | `AGY_MODEL_TEXT` | `gemini-4-hydrogen-low` | Gemini | 股癌逐字稿分析、總經 RSS 去雜訊、盤後資金流簡評、DC `!fast` |
| **Tier 2（日常）** | `AGY_MODEL_CHAT` | `gemini-4-hydrogen-medium` | Gemini | Discord `auto` 模式日常問答與資料查詢 |
| **Tier 3（決策）** | `AGY_MODEL_DECISION` | `gemini-4-neon-medium` | Gemini | 個股 5 維度決策、DC `!deep` 與決策關鍵字自動單輪升級 |
| **獨立額度池** | `AGY_MODEL_CLAUDE` | `claude-sonnet-5-5-medium` | Claude & GPT | DC `!claude` / `!mode claude`（與 Gemini 額度池分開計算） |

每次 Discord 自然語言問答都會執行：**發問前快照 `agy usage`（Quota Guard）→ 串流 `stream-json` 即時更新軌跡卡 → 完成後再快照 `agy usage` → 寫入 `usage_logs` 並在回覆最底部顯示「本次額度消耗帳單」**。
