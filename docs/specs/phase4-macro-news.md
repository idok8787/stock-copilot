# Phase 4 詳細規格書：每日總經與 Fed 新聞去雜訊查證引擎

- **版本**：v1.0
- **核心目標**：每天自動彙整 **全球總經市場即時定價（美債 10Y / DXY / VIX / 費半 / 台積電 ADR / 匯率）** 與 **Fed 官方公告 ＋ 美台主流財經新聞**，透過確定性初篩去重 ＋ 單一 `agy.exe` Session 多源交叉查證，強制輸出 **Grade A / B / C 可信度分級**，把標題黨與未證實傳聞隔絕在決策之外，並直接映射至台股受影響板塊。

---

## 1. 三層防雜訊架構

1. **Layer 1：確定性總經市場定價（0 Token，事實基準）**
   - 直接抓取市場真金白銀走出來的價格（Yahoo Finance Chart API）：`^SOX`（費半）、`TSM`（台積電 ADR）、`^GSPC`（S&P 500）、`^IXIC`（Nasdaq）、`^TNX`（美國 10Y 公債殖利率）、`DX-Y.NYB`（美元指數）、`^VIX`（恐慌指數）、`TWD=X`（美元/台幣）。
   - 用途：讓 AGY 查證新聞時，能對照「新聞講得很誇張，但美債／費半／VIX 到底有沒有買單？」
2. **Layer 2：多源 RSS 採集與規則初篩（0 Token）**
   - **Tier A 官方來源**：Federal Reserve Press Releases RSS（`press_monetary.xml`、`press_all.xml`）。
   - **Tier B 主流財經 RSS**：CNBC Top/Economy、Yahoo Finance、Google News（總經 Fed / 半導體 AI / 台股財經主題）。
   - 依標題正規化＋相似度做確定性初篩去重，濾掉重複轉貼與過期條目，輸出乾淨候選池 `macro_{date}_raw_feed.json`。
3. **Layer 3：單一 `agy.exe` Session 去雜訊與交叉查證（`macro_verifier.py`）**
   - 讀取候選新聞池與總經市場快照，對核心事件做聚類並使用 `search_web` 交叉查證官方公告或第二權威媒體：
     - **`Grade A`（官方／數據已證實）**：央行官方聲明、政府經濟數據（CPI/PCE/非農）、公司正式財報或法說原文。
     - **`Grade B`（多源權威媒體交叉印證）**：兩家以上主流財經媒體（Reuters / Bloomberg / WSJ / CNBC 等）獨立報導一致。
     - **`Grade C`（單一傳聞／未證實消息／評論臆測）**：單一匿名消息、小作文或尚未證實之市場流言，強制標示警語。
   - **透明呈現「已過濾雜訊（`filtered_noise`）」**：列出今日被剔除的重複炒作／標題黨／無實質影響文章及剔除原因。
   - **台股板塊連動映射**：直接對應 Phase 2 `config/tw_themes.yaml` 的細分板塊（如 `晶圓代工`、`AI伺服器ODM`、`金控防禦`）與操作風險提示。
   - **未來 7 天總經行事曆**：FOMC、CPI/PCE、非農、重要權值財報／法說時間點。

---

## 2. 產物與儲存
- SQLite：`macro_daily_briefs`（以 `brief_date` 為主鍵，保留原始候選池與驗證後 JSON）。
- 檔案：`data/reports/macro/macro_{date}_brief.{json,md,html}` 與 `latest.html`。
