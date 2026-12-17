"""Automated 4-layer Gooaye analyst powered by a single multi-turn AGY session."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from stock_platform.agents.runner import AgentRunner, AgentTurnResult


SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"
TURN1_SCHEMA = SCHEMA_DIR / "gooaye_turn1_schema.json"
TURN2_SCHEMA = SCHEMA_DIR / "gooaye_turn2_schema.json"

STANCE_LABELS = {
    "bullish": "偏多",
    "cautious_bullish": "偏多謹慎",
    "neutral": "中性",
    "cautious_bearish": "偏空謹慎",
    "bearish": "偏空",
    "mention_only": "僅提及",
}

CATEGORY_LABELS = {
    "macro": "盤勢總經",
    "stock_industry": "股票產業",
    "qa": "QA雜談",
    "lifestyle": "生活體悟",
}


class GooayeAnalyst:
    """Runs Turn 1 (whole transcript -> Layers 1-3) and Turn 2 (resume -> Layer 4 community check)."""

    def __init__(self, runner: AgentRunner, workspace_root: Path) -> None:
        self.runner = runner
        self.workspace_root = workspace_root

    def analyze_episode(
        self,
        *,
        episode_number: int,
        title: str,
        published_date: str,
        source_url: str,
        anchored_transcript_path: Path,
        include_community_check: bool = True,
        effort: str = "low",
        turn1_model: str | None = None,
        turn2_model: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        turn1_prompt = self._build_turn1_prompt(
            episode_number=episode_number,
            title=title,
            anchored_transcript_path=anchored_transcript_path,
        )
        t1: AgentTurnResult = self.runner.run_turn(
            turn1_prompt,
            json_schema_path=TURN1_SCHEMA,
            effort=effort,
            model=turn1_model,
            timeout_seconds=300,
            cwd=self.workspace_root,
        )
        assert t1.parsed_json is not None, "Turn 1 did not return structured JSON."

        community_diff: dict[str, Any] | None = None
        t2: AgentTurnResult | None = None

        if include_community_check:
            turn2_prompt = self._build_turn2_prompt(episode_number=episode_number, title=title)
            t2 = self.runner.run_turn(
                turn2_prompt,
                conversation_id=t1.conversation_id,
                json_schema_path=TURN2_SCHEMA,
                effort=effort,
                model=turn2_model or turn1_model,
                timeout_seconds=300,
                cwd=self.workspace_root,
            )
            assert t2.parsed_json is not None, "Turn 2 did not return structured JSON."
            community_diff = {
                "checked_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                **t2.parsed_json,
            }

        analysis: dict[str, Any] = {
            "episode_number": episode_number,
            "title": title,
            "published_date": published_date,
            "source_url": source_url,
            **t1.parsed_json,
            "community_diff": community_diff,
            "stance_shifts": [],
        }

        meta = {
            "conversation_id": t1.conversation_id,
            "turn1_model": turn1_model,
            "turn2_model": (turn2_model or turn1_model) if t2 else None,
            "turn1_seconds": round(t1.duration_seconds, 2),
            "turn1_usage": t1.usage,
            "turn2_seconds": round(t2.duration_seconds, 2) if t2 else None,
            "turn2_usage": t2.usage if t2 else None,
        }
        return analysis, meta

    @staticmethod
    def _build_turn1_prompt(
        *,
        episode_number: int,
        title: str,
        anchored_transcript_path: Path,
    ) -> str:
        return (
            f"你是專業的台美股投資研究分析師。請使用 read_file 完整讀取股癌 EP{episode_number}（{title}）"
            f"的帶錨點逐字稿檔案：{anchored_transcript_path}\n"
            "【重要閱讀規則】\n"
            "1. 如果 read_file 因位元組上限被截斷，請務必續讀剩餘內容（直到檔案結尾），不可漏掉後半段與投資 QA！\n"
            "2. 本輪（Turn 1）禁止使用 search_web，請純粹忠於逐字稿原文獨立分析，不要受外部網路風向影響。\n"
            "3. 檔案中每段開頭皆有 [P01], [P02]... 錨點，請務必精確標註對應的 start_paragraph / end_paragraph 與 paragraph_ref。\n"
            "【輸出要求（繁體中文，嚴格符合 JSON Schema）】\n"
            "- 層面 1（executive_summary + highlights）：3-5 句全集總覽 + 4-6 條核心重點（附對應 [S1]/[S2]）。\n"
            "- 層面 2（sections）：依實際討論主題切分為 S1, S2...（通常 4-7 段），標出準確的 [Pxx..Pyy] 原文區間，方便使用者看完摘要後反查該段完整原文。\n"
            "- 層面 3（stock_analyses + investment_takeaways）：\n"
            "  * direct_mention：主委直接點名的個股／指數／公司，附立場、論點、觀察風險與原話摘錄。\n"
            "  * ai_inferred：若主委聊到產業趨勢或未明講代號的供應鏈／題材，延伸整理 1-3 組值得研究的台美股候選方向，並於 thesis 開頭明寫「【非主委點名，依逐字稿邏輯延伸】」。\n"
            "  * investment_takeaways：3-4 條可執行的研究觀察筆記（結尾註明非投資建議）。"
        )

    @staticmethod
    def _build_turn2_prompt(*, episode_number: int, title: str) -> str:
        return (
            f"延續同一場分析（你已經完整讀過股癌 EP{episode_number}「{title}」逐字稿並完成層面 1-3）。\n"
            "現在請執行【層面 4：網路社群討論一致性比對】：\n"
            f"1. 請使用 search_web 搜尋網路上對股癌 EP{episode_number} 的討論，優先搜尋 Threads（如 site:threads.net / site:threads.com），"
            "並以 PTT Stock、Substack、PodSight 等公開財經筆記補充。\n"
            "2. 若 Threads 被搜尋引擎收錄偏少，請誠實將 threads_coverage 標註為 'low'。\n"
            "3. 拿搜尋到的社群討論與你 Turn 1 層面 3 的結論及逐字稿 [Pxx] 原文交叉比對，輸出符合 JSON Schema 的：\n"
            "   - agreements：與層面 3 一致的共識\n"
            "   - community_additions：網友額外補充的標的解碼、台股對應或背景資訊\n"
            "   - discrepancies：社群誤讀、過度腦補、遺漏的重要 QA 投資乾貨，或與逐字稿 [Pxx] 原文不符處的勘誤。"
        )


def render_markdown_report(analysis: dict[str, Any], meta: dict[str, Any] | None = None) -> str:
    ep = analysis["episode_number"]
    lines: list[str] = [
        f"# 🎙️ 股癌 EP{ep} 四層深度情報報告｜{analysis['title']}",
        "",
        f"- **日期**：{analysis.get('published_date', '')}",
        f"- **逐字稿來源**：{analysis.get('source_url', '')}",
    ]
    if meta:
        lines.append(
            f"- **AGY Session**：`{meta.get('conversation_id', '')}` "
            f"（Turn 1: {meta.get('turn1_seconds')}s / Turn 2: {meta.get('turn2_seconds')}s）"
        )
    lines.extend(["", "---", "", "## 1️⃣ 總摘要與重點 Highlight", "", f"> {analysis['executive_summary']}", ""])
    for h in analysis.get("highlights", []):
        lines.append(f"- {h}")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 2️⃣ 主題分段導覽（綁定原文錨點）",
            "",
            "| 段號 | 主題標題 | 分類 | 原文區間 | 重點摘要 |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for sec in analysis.get("sections", []):
        cat = CATEGORY_LABELS.get(sec.get("category", ""), sec.get("category", ""))
        bullets = "；".join(sec.get("summary_bullets", [])[:2])
        lines.append(
            f"| **`{sec['section_id']}`** | {sec['title']} | {cat} | "
            f"`{sec['start_paragraph']}–{sec['end_paragraph']}` | {bullets} |"
        )
    lines.append("")
    lines.append(f"> 💡 調閱原文指令：`python scripts/run_gooaye_pipeline.py --episode {ep} --raw S2`")

    direct = [s for s in analysis.get("stock_analyses", []) if s.get("origin") == "direct_mention"]
    inferred = [s for s in analysis.get("stock_analyses", []) if s.get("origin") == "ai_inferred"]

    lines.extend(["", "---", "", "## 3️⃣ 股票重點深度分析與潛在標的整理", ""])
    if direct:
        lines.extend(
            [
                "### A. 主委直接點名標的（`direct_mention`）",
                "",
                "| 標的 | 立場 | 核心論點 | 關鍵觀察 / 風險 | 段落 |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for item in direct:
            label = f"**{item['name']}** (`{item['ticker']}`)" if item.get("ticker") else f"**{item['name']}**"
            stance = STANCE_LABELS.get(item.get("stance", ""), item.get("stance", ""))
            triggers = "；".join(item.get("watch_triggers", []))
            lines.append(
                f"| {label} | `{stance}` | {item['thesis']} | {triggers} | "
                f"`[{item.get('section_ref')}/{item.get('paragraph_ref')}]` |"
            )
        lines.append("")

    if inferred:
        lines.append("### B. 依邏輯延伸之潛在候選方向（`ai_inferred`，⚠️ 非主委原話點名）")
        lines.append("")
        for idx, item in enumerate(inferred, start=1):
            stance = STANCE_LABELS.get(item.get("stance", ""), item.get("stance", ""))
            lines.append(
                f"{idx}. **{item['name']}**（`{stance}` · 延伸自 `[{item.get('section_ref')}/{item.get('paragraph_ref')}]`）"
            )
            lines.append(f"   - **研究邏輯**：{item['thesis']}")
            if item.get("watch_triggers"):
                lines.append(f"   - **驗證指標／風險**：{'；'.join(item['watch_triggers'])}")
        lines.append("")

    if analysis.get("investment_takeaways"):
        lines.append("### C. 研究筆記與觀察清單")
        lines.append("")
        for note in analysis["investment_takeaways"]:
            lines.append(f"- {note}")
        lines.append("")

    cd = analysis.get("community_diff")
    if cd:
        lines.extend(
            [
                "---",
                "",
                "## 4️⃣ 網路社群討論交叉比對（Threads 優先 + 財經筆記補充）",
                "",
                f"- **查核時間**：{cd.get('checked_at', '')}",
                f"- **總覆蓋度**：`{cd.get('coverage')}` ｜ **Threads 收錄度**：`{cd.get('threads_coverage')}`",
                "",
                "### ✅ 一致共識",
            ]
        )
        for a in cd.get("agreements", []):
            lines.append(f"- {a}")
        lines.extend(["", "### 🔍 社群額外補充／解碼"])
        for c in cd.get("community_additions", []):
            lines.append(f"- {c}")
        lines.extend(["", "### ⚠️ 分歧與原文勘誤"])
        for d in cd.get("discrepancies", []):
            lines.append(f"- {d}")
        if cd.get("sources"):
            lines.extend(["", "### 參考來源"])
            for src in cd["sources"]:
                lines.append(f"- [{src.get('platform')}] {src.get('title')} — {src.get('url')}")

    return "\n".join(lines).strip() + "\n"
