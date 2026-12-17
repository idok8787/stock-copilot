# Phase 3 詳細規格書：台股五維個股深度分析與進出場決策引擎

- **版本**：v1.0
- **範圍**：以台股（上市 TWSE + 上櫃 TPEX）為第一階段核心（K 線引擎保留美股介面供日後擴充）。
- **核心設計原則**：
  1. **K 線引擎獨立封裝**：`src/stock_platform/analytics/kline.py` 與 `scripts/analyze_kline.py` 可被外部單獨呼叫（0 Token 確定性運算），亦被 Phase 3 五維決策引擎直接組合調用。
  2. **所有價位與指標皆為確定性計算**：均線、KD/RSI/MACD、支撐壓力、ATR 停損與 R:R 盈虧比皆由 Python 先算完，**嚴禁 AI 憑空捏造價位或財報數字**。
  3. **五維共振 + 單一 `agy.exe` Session 決策**：整合「技術 K 線 + 籌碼與板塊潮汐（Phase 2）+ 月營收/季報/估值 + 股癌輿情（Phase 1）+ 近 14 天消息催化劑」，輸出 If-Then 多情境操作劇本與反面風險檢核。

---

## 1. 四大子模組架構

### 3A. 獨立 K 線技術分析引擎（`src/stock_platform/analytics/kline.py` · 0 Token）
- **資料源**：Yahoo Finance Chart JSON API（自動解析台股代號：`2330` → 偵測上市 `.TW` / 上櫃 `.TWO`，保留美股直通）。
- **輸入**：`symbol`、`period="1y"`、`interval="1d"`。
- **確定性輸出（JSON）**：
  - 最新收盤價、漲跌幅、成交量、量比（vs 5/20 日均量）。
  - 均線結構：MA5 / MA10 / MA20 / MA60 / MA120 / MA240、多空排列判定、乖離率（vs MA20 / MA60）。
  - 動能與波動指標：RSI(14)、KD(9,3,3)、MACD(12,26,9)、布林通道(20,2) 位置 %B、ATR(14) 與 ATR%。
  - 關鍵價位：近 20 / 60 / 120 日支撐壓力位（Swing Pivot High/Low）與近期跳空缺口。
  - K 棒型態偵測：長下影線、長上影線、爆量長紅／長黑、均線黃金／死亡交叉、價量背離。
  - **客觀進出場參考價位框架**：
    - `pullback_entry_zone`：依近 20/60 日支撐與 MA20/MA60 計算之拉回低接區間
    - `breakout_trigger`：帶量突破之近期關鍵壓力位
    - `stop_loss_price`：支撐下方 1× ATR（或收盤價下方 2× ATR）之客觀停損防守位
    - `target_resistance`：上方第一／第二壓力目標位
    - `risk_reward_ratio`：依進場區中值、停損與第一目標計算之預估風報比（R:R）
  - **技術面量化評分（0–100）**與紅綠燈狀態。
- **獨立呼叫方式**：
  - Python：`from stock_platform.analytics.kline import analyze_kline`
  - CLI：`python scripts/analyze_kline.py 2330 --html`（0 Token，秒級輸出 JSON 與互動 SVG 蠟燭 K 線圖）

### 3B. 台股基本面、月營收與估值引擎（`src/stock_platform/collectors/tw_fundamentals.py` · 0 Token）
- **月營收（FinMind `TaiwanStockMonthRevenue` + TWSE OpenAPI 備援）**：
  - 近 12–18 個月營收、MoM、YoY、近 3 月累計 YoY、連增月數、是否創近 12 月新高。
- **季度財報（FinMind `TaiwanStockFinancialStatements`）**：
  - 近 6–8 季：單季營收、毛利率、營益率、稅後淨利率、EPS、偵測「三率三升／三率三降」與季增/年增趨勢。
- **每日估值（TWSE `BWIBBU_d` + TPEX 對應估值）**：
  - 最新本益比（PE）、股價淨值比（PB）、現金殖利率（%），搭配近 4 季 EPS (TTM) 交叉驗證。

### 3C. 籌碼與股癌輿情聚合器（複用 Phase 1 & Phase 2 SQLite）
- 從 `data/stock_platform.db` 讀取：
  - **Phase 2 籌碼**：該股近 7 日外資／投信／自營買賣超金額（億）、連續買賣天數、近 5 日累計金額，以及其所屬 `config/tw_themes.yaml` 細分板塊目前的潮汐狀態（🌊 漲潮 / 🏖️ 退潮）。
  - **Phase 1 輿情**：`gooaye_stock_items` 中該股（與所屬題材）的歷史提及集數、多空立場、論點與原文錨點 `[Pxx]`。

### 3D. 個股五維決策總編（`src/stock_platform/agents/analysts/stock_decision.py` · 單一 `agy.exe` Session）
- 透過 `AgyCliRunner`（含 Quota Guard）讀取 3A + 3B + 3C 的確定性打包 JSON，再用 `search_web` 查近 14 天最新法說會／法人動態／重大公告，輸出嚴格符合 `stock_decision_schema.json` 的結構化決策：
  - 五維度紅綠燈評級（技術 / 籌碼 / 營收財報 / 估值 / 輿情消息）
  - 綜合操作建議（`aggressive_buy` / `scale_in_pullback` / `hold_watch` / `trim_or_avoid`）
  - **三情境 If-Then 操作劇本**（強制引用 3A 算出的真實價位，禁止 AI 編造數字）：
    - 情境 A：拉回低接劇本（進場區、觸發條件、停損位、目標位、R:R）
    - 情境 B：強勢突破劇本（突破價、量能條件、防守位）
    - 情境 C：撤退／失效條件（價位破線、籌碼反轉、營收轉弱）
  - **反面風險檢核（Devil's Advocate）**：至少 3 條最可能看錯的具體風險。

---

## 2. 互動輸出產物
- `data/reports/stocks/{symbol}_{date}_kline.html`（純 K 線獨立互動圖，0 Token）
- `data/reports/stocks/{symbol}_{date}_decision.json`（結構化五維決策 JSON，供 Meta Muse / Discord 助理消費）
- `data/reports/stocks/{symbol}_{date}_decision.md`（Markdown 摘要報告）
- `data/reports/stocks/{symbol}_{date}_decision.html`（互動五維決策儀表板：SVG 蠟燭 K 線圖＋均線＋支撐壓力線＋成交量副圖、月營收柱狀圖、籌碼與股癌卡、If-Then 操作劇本）
