# Phase 2–4 高階規格與介面預留（Roadmap）

本文件先定義後續三個階段的核心資料契約與預留 MCP Tools，確保 Phase 0–1 建立的資料庫、排程與 `CapabilityRegistry` 在未來擴充時**完全不需要重構**。

---

## Phase 2：每日台股資金流與板塊移動（TW Money Flow）

### 1. 資料來源（全免費公開來源優先）
- **TWSE（證交所 OpenAPI）** & **TPEX（櫃買中心）**：每日類股成交金額與比重、三大法人買賣超彙總、個股法人買賣超、融資融券餘額。
- **FinMind API**：作為補充與歷史回補來源（期貨外資未平倉、籌碼集中度）。

### 2. 確定性計算引擎（`src/analytics/tw_money_flow.py`）
- **板塊資金輪動（Sector Rotation）**：計算每日各類股成交比重 vs 5 日 / 20 日均值的差值（例如：電子比重驟降 8%、航運/重電跳升 4%）。
- **法人動向異常偵測**：
  - 外資與投信「同步連續買超 / 賣超」標的清單。
  - 外資與投信「土洋對作」前 10 名。
  - 大盤外資期貨淨未平倉單日劇烈變動警戒。
- **盤後分批排程**：15:30 抓大盤與類股成交比重 → 16:30 抓三大法人 → 21:00 補抓融資融券，更新同一天的盤後報告快照並標註完整度。

### 3. 預留 MCP Tools（給 Meta Muse & AGY 助理）
- `tw_get_daily_money_flow(date="latest")`：今日類股資金流向、輪動異常與法人總覽。
- `tw_get_sector_rotation(days=10)`：近 N 個交易日板塊資金遷移趨勢。
- `tw_get_institutional_movers(mode="both_buy" | "foreign_buy" | "trust_buy" | "conflict")`：法人重點進出排行。

---

## Phase 3：K 線技術分析引擎（K-Line Technical Analysis）

### 1. 資料來源
- 台股：`FinMind` / `yfinance`（`2330.TW`、`8299.TWO`）。
- 美股：`yfinance`（`NVDA`、`AMD`、`^SOX`）。

### 2. 確定性 K 線計算引擎（`src/analytics/kline.py`）
純 Python（`pandas` + 技術指標計算），絕不讓 LLM 直接算指標：
- **均線結構**：MA5 / MA10 / MA20 / MA60 / MA120 排列狀態（多頭排列、空頭排列、均線糾結、乖離率）。
- **量價特徵**：成交量對比 5/20 日均量倍數、爆量長紅/長黑、價漲量縮背離偵測。
- **關鍵價位與型態**：近 20/60 日區間支撐壓力位、突破/跌破頸線、KD / RSI / MACD 交叉訊號。
- **AI 跨維度整合**：助理可一次呼叫 `analyze_kline("2330")` + `tw_get_daily_money_flow()` + `gooaye_track_ticker_timeline("2330")`，給出技術面 × 籌碼面 × 輿情面的三合一診斷。

### 3. 預留 MCP Tools
- `market_analyze_kline(symbol, period="120d", interval="1d")`：回傳結構化技術指標 JSON + 關鍵價位與訊號標籤。
- `market_scan_watchlist_signals()`：一鍵掃描個人 `watchlist` 裡所有股票今日是否出現突破、跌破季線或異常放量。

---

## Phase 4：每日總經與 Fed 新聞去雜訊引擎（Macro & News Verifier）

### 1. 資料來源
- **權威一級來源（Tier A）**：Federal Reserve 官方新聞稿/FOMC、BLS（CPI/非農）、SEC 重大公告、經濟數據行事曆。
- **主流財經媒體（Tier B）**：Reuters、Bloomberg/CNBC RSS、鉅亨網、工商時報、經濟日報。

### 2. AGY Python SDK 去雜訊與事實查證管線（`src/agents/analysts/news_verifier.py`）
1. **事件聚類（Clustering）**：先把同一事件的多篇轉載新聞歸併為一個 Event Cluster，砍掉 70% 重複雜訊。
2. **AGY 主動查證**：對高影響力事件啟動 `google-antigravity` Agent，比對官方原始發布與多家媒體說法，主動過濾聳動標題黨。
3. **強制可信度分級**：
   - `Grade A（已證實）`：官方公告或財報原文直接證實。
   - `Grade B（多源交叉）`：兩家以上主流權威媒體獨立報導一致。
   - `Grade C（未證實傳聞）`：單一匿名消息、分析師臆測或社群流傳（明確標註警語）。
4. **輸出核心欄位**：事實摘要、與市場共識預期落差、受惠/受損產業與台美股連動標的、原始來源連結。

### 3. 預留 MCP Tools
- `macro_get_daily_brief(date="latest", min_grade="B")`：今日去雜訊後的總經與重要財經早報。
- `macro_verify_claim(claim_text)`：臨時丟一則市場傳聞給助理，啟動 AGY 查證真偽與出處。
- `macro_upcoming_calendar(days=7)`：未來 7 天重大總經事件（FOMC、CPI、重要財報）提醒。
