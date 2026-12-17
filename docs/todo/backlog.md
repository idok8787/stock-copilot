# 股票分析平台 — 待辦事項清單 (`docs/todo/backlog.md`)

記錄已確認要做、排在下一波處理的功能與基礎建設項目。

---

## P1 · 對外連線與雙助理擴充

### 1. Cloudflare Tunnel（B 方案：無固定 IP 安全對外連線）
- **狀態**：`TODO`
- **目標**：在租屋處無固定 IP、不開房東 Router Port 的環境下，安全把本機 `Dashboard Server (:8787)` 與未來 `HTTP MCP Server` 映射至 HTTPS 網址。
- **前置需求**：
  - 準備一個 Cloudflare 帳號與自訂網域（或先用免費 Quick Tunnel 測試）。
  - 安裝本機 `cloudflared`（或跑 `docker-compose --profile tunnel`）。
- **安全鎖門**：
  - 儀表板網頁路徑掛上 **Cloudflare Zero Trust Access（Email OTP 一次性驗證碼）**，僅允許本人 Email 登入。
  - `/mcp` 端點強制檢查 `Authorization: Bearer <TOKEN>`。

### 2. Meta Muse 串接（Remote Streamable HTTP MCP）
- **狀態**：`TODO`（依賴 Todo #1 Cloudflare Tunnel）
- **目標**：將現有 `CapabilityRegistry`（13 項能力）再包一層 Streamable HTTP MCP 端點（`/mcp`），讓雲端 Meta Muse 可透過 Custom Connector 直接呼叫本機股票分析引擎。
- **預期整合場景**：
  - 請 Meta Muse 呼叫本平台拿最新資金流／個股報告，跨 App 寫入 Notion 投資筆記或排入 Google Calendar 法說會提醒。

---

## P2 · 自動化排程與進階籌碼（現有資訊統籌）

### 3. 每日自動排程與 Discord 主動推播
- **狀態**：`TODO`
- **排程規劃**：
  - `08:15`：自動跑 Phase 4 總經與 Fed 去雜訊早報 → 推重點＋附 `.html` 進 Discord。
  - `16:40`：自動跑 Phase 2 台股資金潮汐 + 期權 + 廣度 → 推盤後摘要＋附 `.html` 進 Discord。
  - `21:10`：補抓當日完整個股融資／借券（週五晚補抓 TDCC 千張大戶）→ 更新儀表板。
  - `09:30 / 21:30`：巡檢 `whatmkreallysaid.com` 有無新股癌集數 → 有新集數自動跑單 Session 四層分析並推播。

### 4. 個股踩雷防呆雷達（Phase 2.5 #4）
- **狀態**：`TODO`
- **內容**：TWSE／TPEX 每日注意股、處置股（關禁閉）、法說會日曆、大股東申報轉讓與除權息事件，自動掛進 Phase 3 個股決策風險檢核。

### 5. 個人持股巡檢與交易日誌（Phase 2.5 #5）
- **狀態**：`TODO`
- **內容**：建立 `config/portfolio.yaml` 記錄持股成本、停損價與部位，盤後自動掃描持股是否破線、觸及停損、外資連賣或所屬板塊轉退潮，主動於 Discord 示警。
