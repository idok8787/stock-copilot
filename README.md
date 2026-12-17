# Stock Platform — 私人台股投資情報平台 × AGY 助理

以 **「確定性數據 0-Token 計算 ＋ 本機 `agy.exe` 最小權限分級推理 ＋ Discord 手機即時互動與 HTML 報告交付」** 為核心打造的台股投資研究與情報平台。

- 系統架構圖解：[docs/architecture.md](./docs/architecture.md)（互動網頁版：[docs/architecture.html](./docs/architecture.html)）
- Discord Bot 與 MCP 設定指南：[docs/discord-setup.md](./docs/discord-setup.md)
- 各階段規格書：[docs/specs/README.md](./docs/specs/README.md) · 待辦事項：[docs/todo/backlog.md](./docs/todo/backlog.md)

---

## 核心模組

| 模組 | 說明 |
|---|---|
| **Phase 1 · 股癌輿情** | 爬取逐字稿、詞典校正與 `[Pxx]` 錨點、SQLite FTS5 原文檢索、單 Session 四層深度分析與可展開原文 HTML 報告 |
| **Phase 2 & 2.5 · 台股資金潮汐** | 上市櫃 30 細分板塊資金流、21 日動畫重播、TAIFEX 期權、個股融資/借券、TDCC 千張大戶與 20MA 市場廣度（0 Token） |
| **Phase 3 · K 線與個股決策** | 可獨立調用的 0-Token K 線技術分析引擎（SVG 蠟燭圖 + 支撐壓力價位框）＋ 5 維度綜合進出場決策 |
| **Phase 4 · 總經去雜訊早報** | 市場定價快照、多源 RSS 去重與 Grade A/B/C 可信度查證 |
| **對外通道與 MCP** | Discord Bot（即時思考與工具軌跡卡、額度監測帳單、`.html` 附件）、本機儀表板（`:8787`）、Stdio MCP Server（13 項統一能力） |

---

## 目錄結構

```text
stock/
├── config/                 # MCP 最小權限設定、詞典校正、台股 30 板塊定義
├── docs/                   # 系統架構文件、Discord 設定指南、規格書與 Backlog
├── scripts/                # 各管線 CLI、MCP/Dashboard/Discord 啟動與 Windows 維運腳本
├── src/stock_platform/     # 核心套件（agents / analytics / channels / collectors / core / storage）
├── workspace/              # agy.exe 專屬工作目錄與 HTML 報告輸出 Skill（exports/ 不納入版控）
├── .env.example            # 環境變數範本（複製為 .env 後填入設定）
└── requirements.txt        # Python 套件相依清單
```

> 執行期產生的資料庫（`data/stock_platform.db`）、報表（`data/reports/`）、逐字稿（`data/transcripts/`）、日誌（`logs/`）與 `.env` 均已由 `.gitignore` 排除，不會納入版控。

---

## 快速開始

### 1. 安裝相依套件

需要 Python 3.11+（建議使用虛擬環境）：

```powershell
pip install -r requirements.txt
```

### 2. 設定環境變數

複製 `.env.example` 為 `.env`，並填入你的 Discord Bot Token、允許的 User/Channel ID 與模型路由偏好：

```powershell
Copy-Item .env.example .env
```

### 3. 註冊本機 MCP Server（供 `agy.exe` 使用）

```powershell
agy mcp add stock-platform <PYTHON_EXE_PATH> <PROJECT_ROOT>\scripts\run_mcp_server.py
```

### 4. 啟動服務或單獨執行分析

- **一鍵常駐 Dashboard（`http://127.0.0.1:8787/`）與 Discord Bot**：
  - 雙擊 `scripts/start_stock_platform.vbs`（背景無黑視窗），或執行 `python scripts/run_platform_services.py`
  - 狀態／重啟／停止：`scripts/status_stock_platform.bat`、`scripts/restart_stock_platform.bat`、`scripts/stop_stock_platform.bat`
- **常用單獨執行腳本**：
  ```powershell
  python scripts/run_tw_money_flow.py          # 台股資金流潮汐報告
  python scripts/analyze_kline.py 2330 --html  # 獨立 K 線技術分析 + SVG 互動圖
  python scripts/run_stock_decision.py 2330    # 個股 5 維度綜合決策報告
  python scripts/run_macro_brief.py            # 每日總經去雜訊早報
  python scripts/run_gooaye_pipeline.py        # 股癌最新集數分析管線
  ```

詳細 Discord Bot 權限與操作指令請見 [docs/discord-setup.md](./docs/discord-setup.md)。

---

> **免責聲明**：本專案僅供個人投資研究與資訊整理輔助，所有輸出皆不構成任何投資建議。
