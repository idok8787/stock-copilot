# Phase 0 詳細規格書：平台核心骨架、Meta Muse (MCP) 與自製 AGY 助理

- **版本**：v1.0
- **目標**：建立可在本機 Docker 穩定常駐的核心底座，讓「**一套分析能力**」同時對接 **Meta Muse（透過 MCP）** 與 **自製 AGY-Discord 私人投資助理**。

---

## 1. 核心定位：情報引擎 × 雙助理入口

本平台刻意將 **「專業分析能力（Capabilities）」** 與 **「對話助理外殼（Assistant）」** 分離：

```text
                ┌──────────────────────────────────────────┐
                │            個人投資助理層                  │
                ├────────────────────┬─────────────────────┤
                │   Meta Muse (雲端)  │ 自製 AGY 助理 (本機) │
                │  (使用者現有 AI 助理)│ (AGY SDK + Discord) │
                └─────────┬──────────┴──────────┬──────────┘
                          │ MCP (Streamable HTTP)│ Direct Python Tool Call
                          │ via Cloudflare Tunnel│ (免公網，WS 連 Discord)
                          ▼                      ▼
                ┌──────────────────────────────────────────┐
                │     Capability Registry（單一能力註冊表）  │
                │   每個工具只寫一次：Schema + Handler + 描述 │
                └────────────────────┬─────────────────────┘
                                     ▼
                ┌──────────────────────────────────────────┐
                │   Storage (SQLite+FTS5) · Scheduler ·    │
                │   Collectors · Analytics · AGY Research  │
                └──────────────────────────────────────────┘
```

### 為什麼可以用 AGY Python SDK 自製一個「類似 Meta Muse 的私人助理」？
完全可以，而且非常適合投資情境：
1. **可控的系統人格與規則**：明確要求助理「所有數字與引用必須來自工具回傳、不可編造股價或未證實消息、回答附來源與時間」。
2. **個人化投資記憶**：本機維護 `data/profile.yaml`（你的自選股清單、關注產業、偏好的報告精簡度、風險風格），AGY 助理每次啟動自動載入，回報時主動優先標記你關注的標的。
3. **主動彙報能力**：排程完成（例如股癌出新集數、盤後資金流整理完）時，AGY 助理會先過濾出「跟你自選股或關注題材有關的重點」，像真助理一樣主動在 Discord 頻道向你報告。
4. **與 Meta Muse 零衝突**：當你想用 Meta Muse 問問題時，Meta Muse 透過 MCP 呼叫**完全同一批工具**拿到同一份整理好的情報。

---

## 2. 模組與介面契約設計

### 2.1 Capability Registry（單一能力註冊表）
所有分析功能必須實作統一的 `Capability` 規格，確保「寫一次，三個地方直接能用（Meta Muse MCP、AGY 助理、FastAPI REST）」：

```python
from pydantic import BaseModel
from typing import Any, Awaitable, Callable

class CapabilitySpec(BaseModel):
    name: str                      # 例: "gooaye_get_episode_report"
    description: str               # 給 Meta Muse 與 AGY 助理閱讀的工具說明
    input_schema: type[BaseModel]  # Pydantic 驗證模型
    output_schema: type[BaseModel] # 結構化輸出模型
    is_async_job: bool = False     # True 表示耗時任務，回傳 job_id 並於完成後通知
    handler: Callable[[Any], Awaitable[BaseModel]]
```

**自動適配規則**：
- **MCP Adapter (`src/channels/mcp_server.py`)**：啟動時讀取 `CapabilityRegistry`，自動註冊為 MCP Tools（採用 Streamable HTTP transport，相容 Meta Muse Remote MCP）。
- **AGY Assistant Adapter (`src/agents/assistant.py`)**：將同一組 `CapabilityRegistry` 暴露為自製 AGY 助理可呼叫的工具。
- **REST Adapter (`src/channels/gateway_api.py`)**：提供 `/api/v1/capabilities/{name}` 與 `/health`、`/api/v1/jobs/{job_id}`，方便本機除錯與腳本呼叫。

---

### 2.2 對外通道抽象層（Channel Abstraction Layer）

```python
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Literal
from pydantic import BaseModel

class InboundMessage(BaseModel):
    channel: Literal["discord", "telegram", "muse", "cli"]
    user_id: str
    conversation_id: str          # Discord channel_id / thread_id
    text: str
    is_command: bool = False      # 例: /ep 711 (快速指令可跳過 LLM 意圖解析)
    timestamp: datetime

class OutboundMessage(BaseModel):
    channel: Literal["discord", "telegram", "muse", "cli"]
    target_id: str
    title: str | None = None
    markdown_body: str            # 標準 Markdown，由各 Adapter 轉成目標格式
    structured_data: dict | None = None  # 給 AI 入口(Muse) 用的原始 JSON
    severity: Literal["info", "highlight", "alert"] = "info"

class ChannelAdapter(ABC):
    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    @abstractmethod
    async def send(self, message: OutboundMessage) -> None: ...
```

### 2.3 Discord 通道規格（Phase 0 首批接通）
- **套件**：`discord.py`（Gateway WebSocket，**本機直連免公網 IP**）。
- **兩種互動模式並存**：
  1. **自然語言助理模式**（在指定頻道直接打字或 `@Bot`）：
     - 範例：「主委最近三個月對記憶體跟光通訊的態度有變嗎？」
     - 流程：`DiscordAdapter` → `InboundMessage` → **自製 AGY 私人助理** → 自動呼叫 1～多個 Capability → 組織成結構化重點 → Discord Embed / 分段訊息回覆（自動處理 Discord 2000 字上限切分）。
  2. **快速 Slash 指令模式**（零延遲、不浪費額外對話 Token）：
     - `/ep <編號或latest>`：直接調出該集股癌情報卡。
     - `/search <關鍵字>`：直接查資料庫中歷期股癌提及紀錄。
     - `/sync gooaye`：手動觸發抓取最新集數。
     - `/watchlist [add|remove|list] <代號>`：管理個人自選股（影響助理主動提醒優先序）。
- **安全限制**：透過 `.env` 設定 `DISCORD_ALLOWED_USER_IDS` 與 `DISCORD_ALLOWED_CHANNEL_IDS` 白名單，避免陌生人觸發本機 AGY 額度。

---

### 2.4 Meta Muse 串接規格（Remote MCP Server + Cloudflare Tunnel）
- **協定**：MCP Streamable HTTP（端點 `/mcp`），同時保留 OpenAPI Spec（`/openapi.json`）供 Custom Connector 匯入。
- **驗證安全**：
  - 強制檢查 `Authorization: Bearer <MCP_API_TOKEN>`（從 `.env` 讀取，若 Meta Muse Connector 需 OAuth 2.0 則後續補薄層 OAuth Proxy）。
  - 僅暴露唯讀查詢與受控的同步觸發工具，**不對外暴露任意檔案讀寫或 Shell 指令**。
- **本機對外連線方案（Cloudflare Tunnel）**：
  - 因為雲端版 Meta Muse 無法連到本機 `localhost`，在 `docker-compose.yml` 中透過 `profiles: ["tunnel"]` 選配 `cloudflared` 容器：
    - 平常只用 Discord 時可不開 Tunnel，完全純內網運作。
    - 要接 Meta Muse 時加上 `--profile tunnel` 啟動，即取得固定 HTTPS URL 填入 Meta Muse `Settings → Connectors`。

---

## 3. 自製 AGY 私人投資助理規格（`src/agents/assistant.py`）

使用 `google-antigravity` Python SDK 建構：

1. **System Prompt 原則**：
   - 定位為「使用者的專屬台美股研究助理」，語氣精煉、結構清楚、像金融簡報而不是聊天機器人。
   - **事實紀律**：禁止憑空猜測股價、財報數字或節目內容；必須先呼叫工具查詢，查不到就明確說查不到。
   - **客製記憶注入**：每次對話將 `watchlist`（自選股與關注產業）注入上下文，若分析結果命中自選股自動標註 `★ 關注標的`。
2. **多輪對話管理**：
   - 依 `conversation_id` 保存最近 N 輪摘要於 SQLite `chat_sessions`，支援追問（例：「上一則提到的那兩間公司，股癌之前有沒有講過？」）。
3. **主動回報格式化（Briefing Generator）**：
   - 排程觸發完成後，由助理根據使用者偏好將原始 JSON 轉譯成「30 秒讀完重點 + 詳細展開」的回報格式，透過 `OutboundNotifierHub` 推送至 Discord（並儲存報告供 Meta Muse 隨時查詢）。

---

## 4. 資料庫核心 Schema（SQLite + FTS5）

資料庫位於本機掛載目錄 `./data/stock_platform.db`，啟用 WAL 模式支援併發讀寫。

```sql
-- 1. 非同步任務追蹤表（所有 Phase 共用）
CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,           -- 'gooaye_sync' | 'tw_flow_daily' | ...
    status TEXT NOT NULL,             -- 'queued' | 'running' | 'succeeded' | 'failed'
    payload_json TEXT,
    result_json TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 2. 使用者自選股與關注題材（給 AGY 助理與主動推播用）
CREATE TABLE watchlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL UNIQUE,      -- 例: '2330', 'NVDA', '光通訊'
    asset_type TEXT NOT NULL,         -- 'tw_stock' | 'us_stock' | 'theme'
    note TEXT,
    created_at TEXT NOT NULL
);

-- 3. 推播紀錄（防重複推播）
CREATE TABLE notification_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedup_key TEXT NOT NULL UNIQUE,   -- 例: 'gooaye:ep711:discord'
    channel TEXT NOT NULL,
    sent_at TEXT NOT NULL
);

-- 4. 助理多輪對話記憶
CREATE TABLE chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,               -- 'user' | 'assistant'
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
```

*(Phase 1 股癌專用表結構詳見 [phase1-gooaye-sentiment.md](./phase1-gooaye-sentiment.md))*

---

## 5. 本機 Docker 部署架構

### `docker-compose.yml` 規劃
```yaml
services:
  stock-platform:
    build: .
    container_name: stock-platform
    restart: unless-stopped
    env_file: .env
    ports:
      - "127.0.0.1:8787:8787"   # 僅綁定本機，對外統一由 Tunnel 控管
    volumes:
      - ./data:/app/data        # SQLite DB、詞典、快取持久化
      - ./config:/app/config    # 個人化設定檔 (profile.yaml, glossary.yaml)

  cloudflared:
    image: cloudflare/cloudflared:latest
    profiles: ["tunnel"]        # 選配：要接雲端 Meta Muse 時啟用
    restart: unless-stopped
    command: tunnel --no-autoupdate run
    environment:
      - TUNNEL_TOKEN=${CLOUDFLARE_TUNNEL_TOKEN}
    depends_on:
      - stock-platform
```

### 關於 AGY Python SDK 在本機與 Docker 的執行提醒
- `google-antigravity` SDK 需要本地登入憑證或 API 認證。實作 Phase 0 時會先確認：
  1. 本機環境是否已安裝並驗證 `google-antigravity`；
  2. 若憑證放在使用者家目錄（如 `~/.gemini` 或指定環境變數），在 `docker-compose.yml` 以唯讀掛載或支援直接本機 `uv/venv` 開發模式雙軌執行（開發期直接本機跑最順，穩定後再打包進 Docker）。

---

## 6. 專案目錄藍圖

```text
stock/
├── docs/
│   ├── architecture.html
│   ├── architecture.md
│   └── specs/
│       ├── README.md
│       ├── phase0-platform-core.md
│       ├── phase1-gooaye-sentiment.md
│       └── phase2-4-roadmap-overview.md
├── config/
│   ├── profile.yaml            # 個人投資偏好與助理設定
│   └── glossary.yaml           # 股癌 / 台美股專有名詞校正詞典
├── data/                       # 本機持久化目錄 (gitignore)
├── src/stock_platform/
│   ├── main.py                 # 統一啟動入口 (FastAPI + MCP + Discord + Scheduler)
│   ├── config.py               # Pydantic Settings (.env 載入)
│   ├── core/
│   │   ├── capabilities.py     # CapabilityRegistry 核心
│   │   ├── jobs.py             # 非同步任務管理器
│   │   └── scheduler.py        # APScheduler 定時任務
│   ├── channels/
│   │   ├── base.py             # ChannelAdapter 抽象介面
│   │   ├── gateway_api.py      # FastAPI REST 介面
│   │   ├── mcp_server.py       # Streamable HTTP MCP Server (給 Meta Muse)
│   │   ├── discord_bot.py      # Discord Bot (WebSocket + Slash Commands)
│   │   └── notifier.py         # OutboundNotifierHub
│   ├── storage/
│   │   ├── db.py               # SQLite + FTS5 連線與 Migration
│   │   └── repositories/       # 各領域資料存取層
│   ├── collectors/             # 資料擷取層 (Phase 1~4 各自獨立檔案)
│   ├── analytics/              # 確定性量化引擎 (Phase 2~3)
│   └── agents/
│       ├── assistant.py        # 自製 AGY 私人投資助理 (服務 Discord)
│       └── analysts/           # 專責 AGY 研究員 (Phase 1 輿情 / Phase 4 查證)
├── tests/
├── pyproject.toml
├── Dockerfile
├── docker-compose.yml
└── .env.example
```

---

## 7. Phase 0 驗收標準（Acceptance Criteria）

1. 本機啟動服務後，`GET http://127.0.0.1:8787/health` 回傳 `200 OK`。
2. MCP 端點 `/mcp` 可正確列出已註冊的 Capabilities（可用 MCP Inspector 或 curl 驗證）。
3. 在 Discord 指定頻道發送 `/watchlist add 2330` 與自然語言訊息，白名單使用者可獲得 AGY 助理回覆，非白名單使用者被安全忽略。
4. 模擬觸發一個非同步 Job，任務狀態正確寫入 SQLite `jobs` 表並在完成後推送至 Discord。
