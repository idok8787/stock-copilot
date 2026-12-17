# Phase 1 詳細規格書：股癌（Gooaye）單一 AGY Session 四層深度分析

- **版本**：v1.1
- **依賴**：Phase 0（CapabilityRegistry、SQLite + FTS5、Discord AGY 助理、Meta Muse MCP）
- **核心設計變更（v1.1）**：
  1. **整份逐字稿送入單一 AGY Session**（不因長度拆散上下文，完整保留前後呼應），僅在入庫前加上輕量段落錨點 `[P01]`, `[P02]`... 以便隨時反查原文。
  2. **四層遞進式分析**：① 總摘要與 Highlight → ② 主題分段導覽（綁定原文區間，想看哪段一秒調原文）→ ③ 股票深度分析與潛在投資標的整理 → ④ 搜尋網路（特別是 **Threads**）當集討論，與層面 ③ 做一致性與分歧比對。

---

## 1. 資料擷取與原文錨點化（`whatmkreallysaid.com`）

### 1.1 Tier 1（主來源）：`https://whatmkreallysaid.com/`
- **增量偵測**：抓取 `https://whatmkreallysaid.com/sitemap.xml`，比對本機 SQLite `gooaye_episodes`，只抓取尚未入庫或有更新的集數（禮貌限速 `1.5–2.5 秒/頁`）。
- **單集解析**：解析 `/episodes_static/ep{number}` 取得標題、日期、原始網址、站方摘要與完整正文。
- **備援介面**：保留 `TranscriptProvider` 抽象介面，若靜態 sitemap 偶爾落後最新集數，後續可插第二來源或 STT 備援。

### 1.2 輕量前處理與「原文錨點」標記（非切碎分析）
股癌單集約 1.5 萬～2.5 萬中文字，完全在 AGY 單一 Session 的 Context Window 內，因此**整篇一次餵入 AGY**，避免上下文斷裂。

但在餵入前會做兩件確定性處理：
1. **專有名詞校正（`config/glossary.yaml`）**：修正明顯的語音辨識誤字（例如 `扣握斯 → CoWoS`），保留原意。
2. **原文段落編號（Anchor IDs）**：依自然段落（約 400–600 字一段）標記 `[P01]`, `[P02]`, ..., `[P45]` 並存入 `gooaye_paragraphs` 表。
   - **目的**：不是拿來分批送模型，而是讓 AGY 在整理「層面 2：主題分段」時能輸出精確區間（如 `P08–P13`），當你看完摘要想看某段原話時，系統能直接拉出**未經改寫的完整原文**！

---

## 2. 單一 AGY Session 四層分析管線（`src/agents/analysts/gooaye.py`）

在**同一個 `google-antigravity` Agent Session** 裡（共用整份逐字稿上下文），透過結構化 Prompt 流程依序產出四個層面的結果：

```text
[ 整份帶錨點逐字稿 [P01..P45] ]
               │
               ▼  (單一 AGY Session，保留完整上下文)
┌─────────────────────────────────────────────────────────────────┐
│ Turn 1（文本深度消化，無外部雜訊干擾）                            │
│  ├─ 層面 1：總摘要 & 重點 Highlight（30 秒掌握全集）              │
│  ├─ 層面 2：主題分段整理 + 綁定原文區間 [Pxx–Pyy]                 │
│  └─ 層面 3：股票重點分析（直接點名標的 + 延伸潛在標的 + 投資筆記） │
├─────────────────────────────────────────────────────────────────┤
│ Turn 2（啟用 Web Search 工具，檢驗與社群討論的一致性）            │
│  └─ 層面 4：搜尋當集網路討論（Threads 優先 + PTT/筆記補充）       │
│             → 與層面 3 交叉比對：一致共識 / 社群解碼 / 分歧勘誤   │
├─────────────────────────────────────────────────────────────────┤
│ Step 3（程式查 SQLite 歷史 + 必要時比對）                         │
│  └─ 90 天觀點轉折偵測（與過去同標的/同題材立場比對）              │
└─────────────────────────────────────────────────────────────────┘
```

> **為什麼分 Turn 1（純讀逐字稿）與 Turn 2（上網查 Threads）？**
> 先讓 AGY 在「不受網路風向污染」的情況下獨立完成層面 1–3，再於同一個 Session 的下一輪去搜 Threads 與社群討論並做比對；這樣才看得出「AI 獨立讀稿的判斷」跟「網友討論」到底一不一致、誰漏了什麼、誰過度腦補！

---

### 層面 1：總摘要與重點 Highlight
- **3–5 句全集總覽**：本集主委的盤面體感、核心主軸與市場情緒。
- **Top Highlights（3–6 條）**：最值得記住的市場觀察、觀點轉折或投資心法，每條附上對應的主題段 ID（如 `[S2]`）。

### 層面 2：主題分段導覽 ↔ 原文溯源
- 將整集依實際討論主題切為 `S1`, `S2`, ..., `Sk`（通常 4–8 段，例如：開場生活與體感、特定財報解讀、特定產業鏈、QA 精華）。
- 每段包含：
  - `section_id`: `"S1"`, `"S2"`...
  - `title`: 主題標題（例：`Palantir Q3 與邊緣 AI 商業模式`）
  - `category`: `"macro" | "stock_industry" | "qa" | "lifestyle"`
  - `summary_bullets`: 該段 3–5 條重點整理（忠於原文，不加油添醋）
  - `paragraph_range`: `["P08", "P13"]`（對應原文錨點，**點擊或下指令即可展開該段完整原文**）

### 層面 3：股票重點深度分析與潛在投資標的整理
針對 `category == "stock_industry"`（以及含投資內容的 QA 段落）進行深度整理，且**嚴格區分「原話點名」與「邏輯延伸」**：

1. **直接點名標的（`direct_mentions`）**：
   - 主委明確提到的公司／ETF／指數（例：`PLTR`、`AMD`、`2330`）。
   - 記錄：多空立場（看多／偏多謹慎／中性／偏空／僅提及）、核心論點、原話摘錄、對應段落 `[S2 / P10]`。
2. **潛在受惠／延伸候選標的（`candidate_ideas`）**：
   - 根據主委提到的產業趨勢或「沒直接講股票代號但描述了供應鏈特徵」的線索，整理出值得進一步研究的台美股候選清單（例如主委提到「企業找 SI 導入小模型」、「某規格散熱／光通訊供應鏈」）。
   - **強制標註**：`source_type = "ai_inferred"` + 推理依據，清楚提醒這是「依逐字稿邏輯延伸的研究方向」，而非主委原話報明牌。
3. **投資筆記與觀察清單（`investment_takeaways`）**：
   - 整理為可執行的研究角度：看多前提、潛在風險／失效條件（例：估值過高、財報驗證點）、後續追蹤指標（如搭配 Phase 2/3 追蹤籌碼或 K 線）。
   - *(所有投資整理皆標註為個人研究筆記參考，非投資建議。)*

### 層面 4：網路社群討論搜尋與一致性比對（Threads 優先）
在 Turn 2 由 AGY 使用 **Web Search 工具** 搜尋當集討論：

- **搜尋策略（Threads 優先 + 公開社群補充）**：
  - 優先查詢公開搜尋引擎收錄的 Threads 貼文：
    - `site:threads.net "股癌" "EP{N}"` / `site:threads.com "股癌" "EP{N}"`
    - `"股癌" "EP{N}" threads 標的 OR 重點`
  - 輔助來源：PTT Stock 板、公開 Podcast 投資筆記（補齊剛上架時 Threads 尚未被搜尋引擎完整收錄的空窗）。
  - **合規邊界**：透過公開搜尋索引取得公開討論內容，**不繞過登入牆或反爬限制**；若當集剛發布、網路討論尚少，誠實標註 `coverage = "low"`，並支援事後透過指令補跑比對（`gooaye_refresh_community_check`）。
- **核心輸出：層面 3 vs 社群討論「三象限比對表」**：
  1. **✅ 共識一致（`agreements`）**：AGY 從逐字稿整理出的標的與解讀，與 Threads 網友熱議重點吻合。
  2. **🔍 社群額外解碼／補充（`community_additions`）**：網友猜出的「主委暗號／未點名台股供應鏈代碼」或額外補充的產業新聞（註明為社群推測，附來源連結）。
  3. **⚠️ 分歧與勘誤提醒（`discrepancies`）**：網路討論出現過度腦補、以訛傳訛、或與逐字稿原話不符的說法，直接引用 `[Pxx]` 原文幫你澄清！

---

## 3. 標準化輸出 Schema（Pydantic）

```python
class TopicSection(BaseModel):
    section_id: str                 # "S1", "S2"...
    title: str
    category: Literal["macro", "stock_industry", "qa", "lifestyle"]
    summary_bullets: list[str]
    start_paragraph: str            # "P08"
    end_paragraph: str              # "P13"

class StockAnalysisItem(BaseModel):
    name: str                       # "Palantir" / "某 SI 概念族群"
    ticker: str | None              # "PLTR" / "2330" / None
    market: Literal["TW", "US", "THEME", "MACRO"]
    origin: Literal["direct_mention", "ai_inferred"]  # 嚴格區分原話點名 vs 延伸發掘
    stance: Literal["bullish", "cautious_bullish", "neutral", "cautious_bearish", "bearish", "mention_only"]
    thesis: str                     # 核心多空邏輯
    watch_triggers: list[str]       # 後續驗證指標 / 風險點
    evidence_quote: str             # 原文依據
    section_ref: str                # "S2"
    paragraph_ref: str              # "P10"

class CommunityDiffReport(BaseModel):
    checked_at: str
    coverage: Literal["high", "medium", "low"]  # 網路討論收錄豐富度
    sources: list[dict]             # [{"platform": "threads"|"ptt"|"web", "title": ..., "url": ...}]
    agreements: list[str]           # 與層面 3 一致的共識
    community_additions: list[str]  # Threads 網友額外解碼的標的或觀點
    discrepancies: list[str]        # 社群誤讀/分歧（附原文勘誤）

class GooayeEpisodeAnalysis(BaseModel):
    episode_number: int
    title: str
    published_date: str
    source_url: str
    # 層面 1
    executive_summary: str
    highlights: list[str]
    # 層面 2
    sections: list[TopicSection]
    # 層面 3
    stock_analyses: list[StockAnalysisItem]
    investment_takeaways: list[str]
    # 層面 4
    community_diff: CommunityDiffReport | None
    # 跨期比對
    stance_shifts: list[dict]       # 對照過去 90 天歷史紀錄
```

---

## 4. Phase 1 資料庫 Schema（SQLite + FTS5）

```sql
-- 1. 集數主表
CREATE TABLE gooaye_episodes (
    episode_number INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    published_date TEXT NOT NULL,
    source_provider TEXT NOT NULL,       -- 'whatmkreallysaid'
    source_url TEXT NOT NULL,
    raw_transcript TEXT NOT NULL,
    cleaned_transcript TEXT NOT NULL,
    analysis_json TEXT,                  -- GooayeEpisodeAnalysis 完整 JSON
    community_checked_at TEXT,
    analyzed_at TEXT,
    fetched_at TEXT NOT NULL
);

-- 2. 原文段落錨點表（供「看完摘要拉原文」與全文檢索）
CREATE TABLE gooaye_paragraphs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_number INTEGER NOT NULL REFERENCES gooaye_episodes(episode_number),
    paragraph_id TEXT NOT NULL,          -- 'P01', 'P02'...
    seq INTEGER NOT NULL,
    content TEXT NOT NULL,
    UNIQUE(episode_number, paragraph_id)
);

CREATE VIRTUAL TABLE gooaye_paragraphs_fts USING fts5(
    content,
    episode_number UNINDEXED,
    paragraph_id UNINDEXED,
    content='gooaye_paragraphs',
    content_rowid='id',
    tokenize='unicode61'
);

-- 3. 結構化標的索引表（支援跨期時間軸與自選股命中）
CREATE TABLE gooaye_stock_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    episode_number INTEGER NOT NULL REFERENCES gooaye_episodes(episode_number),
    published_date TEXT NOT NULL,
    name TEXT NOT NULL,
    ticker TEXT,
    market TEXT NOT NULL,
    origin TEXT NOT NULL,                -- 'direct_mention' | 'ai_inferred'
    stance TEXT NOT NULL,
    thesis TEXT NOT NULL,
    evidence_quote TEXT NOT NULL,
    section_ref TEXT NOT NULL,
    paragraph_ref TEXT NOT NULL
);

CREATE INDEX idx_gooaye_stock_ticker_date ON gooaye_stock_items(ticker, published_date DESC);
```

---

## 5. 暴露給 Meta Muse (MCP) 與自製 AGY 助理的 Tools（6 個）

| Tool 名稱 | 類型 | 輸入參數 | 說明 |
| --- | --- | --- | --- |
| `gooaye_sync_latest` | 非同步 Job / 排程 | `limit: int = 2`, `include_community_check: bool = True` | 掃描 `whatmkreallysaid.com` 抓新集數 → 跑單一 AGY Session 四層分析 → 入庫並推播。 |
| `gooaye_get_episode_report` | 同步查詢 | `episode: int \| "latest"` | 回傳該集完整四層分析（摘要 Highlight、分段目錄、股票分析、Threads 比對）。 |
| `gooaye_get_section_text` | 同步查詢 | `episode: int`, `section_id: str`（例 `"S2"`） | **核心閱讀體驗**：直接拉出該主題段對應的 `[Pxx–Pyy]` 完整逐字稿原文！ |
| `gooaye_refresh_community_check` | 非同步 Job | `episode: int` | 針對剛出爐的新集數，隔天補跑一次 Threads / 社群搜尋與層面 3 一致性比對。 |
| `gooaye_track_ticker_timeline` | 同步查詢 | `query: str`, `days: int = 180` | 依時間軸拉出主委對特定股票／題材的歷期立場變化。 |
| `gooaye_search_transcripts` | 同步查詢 | `keyword: str`, `limit: int = 10` | FTS5 全文檢索逐字稿原文段落。 |

---

## 6. 助理回報與互動體驗範本（Discord / Meta Muse）

### 場景 A：新集數自動推播（4 層一次看清）
```markdown
🎙️ **股癌 EP711 情報整理｜不用養牛與魏軍武將面相**（2026-11-04）

### 1️⃣ 重點 Highlight
- 企業導入微調開源小模型可省下 95% 成本，Edge Device 與 SI 系統整合浮現新題材 `[S2]`
- Palantir Q3 基本面強但估值仍是最主要壓力 `[S2]`
- AMD 雙 beat，CPU 產品線動能偏多看待 `[S3]`

### 2️⃣ 主題分段導覽（想看哪段原文直接點/問我）
- **`S1`**｜跑步心得與近期盤面體感（`P01–P06`）
- **`S2`**｜Palantir Q3、開源小模型與 Edge AI / SI 商業邏輯（`P07–P15`）
- **`S3`**｜AMD 財報拆解與 CPU 供需觀察（`P16–P21`）
- **`S4`**｜QA 精華：台積電價值陷阱討論與心法（`P22–P31`）
> 💡 輸入 `/raw 711 S2` 或直接說「給我看 EP711 S2 原文」即可展開完整逐字稿。

### 3️⃣ 股票重點分析與潛在標的整理
- **[直接點名] PLTR**｜`偏謹慎`：商業價值驗證中，但估值偏貴需留意拉回風險 `[S2/P09]`
- **[直接點名] AMD**｜`偏多`：財報優於預期，CPU 動能延續 `[S3/P17]`
- **[邏輯延伸] 企業 AI 導入 / SI 系統整合與 Edge AI 供應鏈**（*AI 延伸研究，非主委點名*）：可關注企業級軟體整合商與邊緣運算硬體受惠股，驗證指標看企業端 IT 預算轉化速度。

### 4️⃣ 網路社群討論比對（Threads 優先）
- ✅ **一致共識**：Threads 多數筆記同樣聚焦「開源小模型降本 → 利好應用端與 SI」與 AMD CPU 偏多。
- 🔍 **Threads 額外解碼**：社群討論延伸點名了幾檔台灣資服／邊緣裝置概念股（附連結）。
- ⚠️ **分歧提醒**：部分貼文簡化成「主委看空 PLTR」，但對照 `[P09]` 原話是肯定產品力、僅點出估值太貴，並非看壞基本面。
```

### 場景 B：看完摘要後調原文
- 你在 Discord 打：「**把 EP711 的 S2 原文調給我看**」（或快捷指令 `/raw 711 S2`）
- 助理立刻呼叫 `gooaye_get_section_text(711, "S2")`，把 `P07–P15` 完整原文分段貼出來（超過 Discord 2000 字自動分段或以 Thread 呈現，不洗版主頻道）。

---

## 7. Phase 1 驗收標準（Acceptance Criteria）

1. 抓取 `whatmkreallysaid.com` 單集後，正確寫入 `gooaye_episodes` 與帶 `[P01..Pxx]` 錨點的 `gooaye_paragraphs` + FTS5 索引。
2. 整份逐字稿送入單一 AGY Session 後，穩定產出合法的 `GooayeEpisodeAnalysis` JSON（包含 4 個層面且嚴格區分 `direct_mention` 與 `ai_inferred`）。
3. 呼叫 `gooaye_get_section_text(ep, "S2")` 能精確回傳該段對應的未改寫原文。
4. Turn 2 社群比對能透過 Web Search 搜尋 Threads／公開社群討論，產出「一致共識 / 社群補充 / 分歧勘誤」，且在剛上架討論稀少時正確標示 `coverage = "low"` 並可事後補跑。
5. 透過 Meta Muse (MCP) 與 Discord AGY 助理皆能完整調用全部 6 個 Tools。
