# 股票分析平台 — 規格書總目錄 (`docs/specs/`)

本資料夾存放平台各階段的詳細設計規格書。所有模組皆遵循同一核心理念：

> **平台本身是「金融情報整理與分析引擎（MCP Server + 確定性引擎 + AGY 研究員）」**，將雜亂資料整理成高密度、可溯源的結構化情報，向上統一服務兩種個人投資助理：
> 1. **Meta Muse**（透過 Remote MCP Server + Cloudflare Tunnel 呼叫本平台）
> 2. **自製 AGY 私人助理**（使用 `google-antigravity` Python SDK 打造、掛載於 Discord，具備記憶、主動彙報與自然語言互動能力）

---

## 文件導覽

| 文件 | 範圍 | 版本 / 狀態 |
| --- | --- | --- |
| [../architecture.html](../architecture.html) | 互動式系統架構藍圖 | v0.4 |
| [../architecture.md](../architecture.md) | 系統架構 Markdown 版 | v0.4 |
| [phase0-platform-core.md](./phase0-platform-core.md) | **Phase 0**：平台骨架、Capability Registry、MCP Server（給 Meta Muse）、自製 AGY-Discord 助理、本機 Docker + Cloudflare Tunnel、資料庫 Schema | v1.0 |
| [phase1-gooaye-sentiment.md](./phase1-gooaye-sentiment.md) | **Phase 1**：股癌單一 AGY Session 四層深度分析（整份逐字稿 + 原文錨點 `[Pxx]` → ① 摘要 Highlight ② 主題分段 ↔ 反查原文 ③ 股票與潛在標的整理 ④ Threads 社群討論一致性比對） | v1.1 |
| [phase2-4-roadmap-overview.md](./phase2-4-roadmap-overview.md) | **Phase 2–4**：台股資金流板塊移動 → K 線分析 → 總經與 Fed 新聞去雜訊（高階規格與介面預留） | v1.0 |

---

## 開發推進順序

```text
Phase 0 (骨架 + Discord AGY 助理 + Meta Muse MCP)
   └─▶ Phase 1 (股癌單一 Session 四層分析 + Threads 討論比對)
         └─▶ Phase 2 (台股資金流與板塊輪動)
               └─▶ Phase 3 (K 線技術分析引擎)
                     └─▶ Phase 4 (總經 & Fed 新聞去雜訊查證)
```
