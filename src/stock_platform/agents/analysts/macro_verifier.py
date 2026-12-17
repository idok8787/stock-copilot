"""Phase 4 AGY Macro & Fed News Noise-Reduction Verifier (single agy.exe session)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from stock_platform.agents.runner import AgentRunner, AgentTurnResult


SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "macro_verifier_schema.json"


class MacroNewsVerifier:
    """Clusters, deduplicates, fact-checks and grades daily Fed/macro/semi news via agy.exe."""

    def __init__(self, runner: AgentRunner, workspace_root: Path) -> None:
        self.runner = runner
        self.workspace_root = workspace_root

    def verify_daily_feed(
        self,
        *,
        brief_date: str,
        raw_packet_path: Path,
        effort: str = "low",
        model: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        prompt = (
            f"你是專業的總經與台美股新聞查核分析師，負責產出 {brief_date} 的『去雜訊總經早報』。\n"
            f"請先使用 read_file 完整讀取今日的總經定價快照與原始新聞候選池：{raw_packet_path}\n"
            "【核心查核與去雜訊規則】\n"
            "1. 先看 market_snapshot（費半 SOX、台積電 ADR、美債 10Y、DXY、VIX、台幣匯率）的真實價格反應，作為檢驗新聞影響力的客觀基準，絕不可編造任何價格數字。\n"
            "2. 將候選池中講同一件事的多篇報導聚類成 5-8 個核心事件（verified_events），並對其中最關鍵的 Fed／經濟數據／半導體／地緣事件，使用 search_web 交叉查證官方公告或第二家權威媒體（最多執行 2-4 次精準搜尋即可）。\n"
            "3. 強制執行三級可信度標註：\n"
            "   - Grade A：央行官方聲明（如 Fed 官網）、政府正式數據（CPI/PCE/非農）或公司正式財報／公告直接證實。\n"
            "   - Grade B：兩家以上主流權威財經媒體（Reuters / Bloomberg / CNBC / WSJ 等）獨立報導印證。\n"
            "   - Grade C：單一匿名消息、分析師預測、市場未證實傳聞（必須於 verification_note 提醒尚未證實）。\n"
            "4. 務必挑出 4-8 則候選池中的『雜訊文章』（標題黨、重複炒作、無實質新資訊、過度情緒評論），填入 filtered_noise 並說明剔除理由。\n"
            "5. 在 affected_tw_themes 與 tw_sector_impacts 中，對應到台股實戰細分板塊（如：晶圓代工、AI伺服器ODM、IC設計/ASIC、光通訊/CPO、記憶體/模組、金控防禦、航運、電信/高息防禦、重電/電力電網等）。\n"
            "6. 用 search_web 順手確認未來 7-14 天內最重要的總經行事曆（FOMC、CPI/PCE、非農、重大財報）填入 upcoming_calendar。\n"
            "7. 全程使用繁體中文，嚴格輸出符合 JSON Schema 的純 JSON。"
        )
        res: AgentTurnResult = self.runner.run_turn(
            prompt,
            json_schema_path=SCHEMA_PATH,
            effort=effort,
            model=model,
            timeout_seconds=300,
            cwd=self.workspace_root,
        )
        assert res.parsed_json is not None, "MacroNewsVerifier did not return structured JSON."
        meta = {
            "conversation_id": res.conversation_id,
            "model": model,
            "duration_seconds": round(res.duration_seconds, 2),
            "usage": res.usage,
        }
        return res.parsed_json, meta
