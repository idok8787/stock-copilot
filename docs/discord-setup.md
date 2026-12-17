# Discord × `agy.exe` 私人台股投資助理啟動指南

這套串接採用 **Discord Gateway WebSocket（本機主動外連，不需公網 IP／HTTPS）**，搭配已註冊到本機 `agy.exe` 的 **`stock-platform` MCP Server**，讓你直接在 Discord 頻道用自然語言或 0 Token 快捷指令操作所有平台能力。

---

## 1. 建立 Discord Bot（約 2 分鐘）

1. 前往 [Discord Developer Portal](https://discord.com/developers/applications) → 點 **New Application** 命名（例：`Stock AGY 助理`）。
2. 左側選 **Bot**：
   - 點 **Reset Token** 複製你的 Bot Token。
   - **重要**：往下滑到 **Privileged Gateway Intents**，打開 **`Message Content Intent`** 並點 Save Changes！
3. 左側選 **OAuth2 → URL Generator**：
   - Scopes 勾選 `bot`
   - Bot Permissions 勾選：`View Channels`、`Send Messages`、`Read Message History`
   - 複製下方產生的邀請連結，把 Bot 拉進你自己的私人伺服器與專用頻道。
4. 取得你自己的 **User ID** 與 **Channel ID**（Discord 設定 → 進階 → 開啟「開發者模式」，對自己頭像／頻道按右鍵複製 ID）。

---

## 2. 設定 `.env`

在專案根目錄複製 `.env.example` 為 `.env` 並填入：

```env
DISCORD_BOT_TOKEN=貼上你的_Bot_Token
DISCORD_ALLOWED_USER_IDS=你的_Discord_User_ID
DISCORD_ALLOWED_CHANNEL_IDS=你的專用頻道_ID
DISCORD_REQUIRE_MENTION=false
AGY_EFFORT=medium
AGY_MIN_FIVE_HOUR_PCT=10
```

---

## 3. 確認 `stock-platform` MCP 已掛載給 `agy.exe`

執行以下指令即可檢查（我們已完成註冊）：
```powershell
agy mcp list
```
如果需要手動重新註冊：
```powershell
agy mcp add stock-platform <PYTHON_EXE_PATH> <PROJECT_ROOT>\scripts\run_mcp_server.py
```

---

## 4. 啟動與開機自動常駐

- **開機自動啟動**：已安裝 `StockPlatformAutoStart.vbs` 至 Windows `Startup` 資料夾，會於背景無黑視窗同時常駐 Dashboard（`http://127.0.0.1:8787/`）與 Discord Bot。
- **日常一鍵管理**（雙擊即可）：
  - `scripts/start_stock_platform.vbs` — 背景啟動
  - `scripts/status_stock_platform.bat` — 查看即時狀態與最新 Log
  - `scripts/restart_stock_platform.bat` — 重啟全部服務
  - `scripts/stop_stock_platform.bat` — 停止全部服務

看到 `[DISCORD READY] Logged in as ...` 就可以到 Discord 頻道開始使用！

### 常用玩法範例
- **直接打字問 `agy.exe`（自動跨模組調用 MCP 工具 ＋ 多輪記憶 `--resume` ＋ 即時思考與工具軌跡卡）**：
  - 每次發問都會即時顯示一張動態進度卡片（`🔍 思考與資料調用軌跡`），列出實際呼叫了哪些 MCP 工具、參數、展開了哪些資料、有沒有做網路查證、以及耗時與思考 Token 數；可用 `!trace off` / `!trace on` 隨時開關。
  - 「今天大盤外資期貨跟現貨怎麼看？順便把潮汐 HTML 傳給我」
  - 「幫我看 2330 的 K 線、融資、集保千張大戶跟股癌 EP711 的觀點，現在適合進場嗎？」
  - 「最近融資大減斷頭最多的前幾檔是誰？裡面有跟股癌提到的板塊重疊嗎？」
  - 「給我今天去雜訊總經早報的 Grade A 重點就好」
- **0 Token 秒回快捷指令**：
  - `!help`、`!usage`、`!trace [on|off]`、`!reset`、`!flow`、`!margin`、`!kline 2330`、`!chips 2330`、`!html flow`、`!html 2330`、`!raw 710 S2`、`!watchlist add 2330 台積電`、`!sync tw_flow`
