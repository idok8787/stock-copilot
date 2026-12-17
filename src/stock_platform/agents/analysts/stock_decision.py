"""Phase 3 AGY 5-Dimension Stock Decision Analyst (single agy.exe session)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from stock_platform.agents.runner import AgentRunner, AgentTurnResult


SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "stock_decision_schema.json"


class StockDecisionAnalyst:
    """Synthesizes deterministic 3A+3B+3C packet + recent 14-day news into an If-Then entry/exit decision."""

    def __init__(self, runner: AgentRunner, workspace_root: Path) -> None:
        self.runner = runner
        self.workspace_root = workspace_root

    def synthesize(
        self,
        *,
        symbol: str,
        stock_name: str,
        packet_summary_path: Path,
        effort: str = "medium",
        model: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        prompt = (
            f"你是資深台股買方投資研究員，專長結合技術面 K 線、法人籌碼、月營收財報、估值與輿情做紀律化進出場決策。\n"
            f"請先使用 read_file 完整讀取標的 {symbol}（{stock_name}）的確定性五維數據檔：{packet_summary_path}\n"
            "【嚴格紀律（務必遵守）】\n"
            "1. 所有收盤價、均線、支撐壓力、停損價、營收 YoY、毛利率、EPS、本益比、外資投信買賣超金額，必須 100% 忠實引用檔案中的真實數值，嚴禁自行捏造或心算錯誤數字。\n"
            "2. 請接著使用 search_web 搜尋近 14 天關於 "
            f"「{symbol} {stock_name}」的最新法說會、月營收解讀、外資動向、半導體／大盤催化劑或重大利空新聞（最多搜 2-3 次精準查詢即可），"
            "並在 recent_catalysts 中標註可信度分級（A=官方/財報公告、B=主流財經媒體多源、C=單一傳聞或分析師觀點）。\n"
            "3. 撰寫 scenarios（pullback_buy / breakout_buy / exit_invalidation）時，必須以檔案中 kline.price_plan 與 kline.key_levels 的真實價位為基準，"
            "明確寫出「條件觸發（量縮止跌 / 帶量突破 / 籌碼轉買）、具體價位區間、嚴格停損價、目標區與分批倉位紀律」。\n"
            "4. 若檔案顯示技術面偏弱或外資連續大賣／所屬板塊正在退潮，切勿盲目喊多，應誠實給出 hold_watch 或 scale_in_pullback 等務實定調，並在 devils_advocate_risks 列出至少 3 條最可能看錯的具體風險。\n"
            "5. 全程使用繁體中文，嚴格輸出符合 JSON Schema 的純 JSON。"
        )
        res: AgentTurnResult = self.runner.run_turn(
            prompt,
            json_schema_path=SCHEMA_PATH,
            effort=effort,
            model=model,
            timeout_seconds=300,
            cwd=self.workspace_root,
        )
        assert res.parsed_json is not None, "StockDecisionAnalyst did not return structured JSON."
        meta = {
            "conversation_id": res.conversation_id,
            "model": model,
            "duration_seconds": round(res.duration_seconds, 2),
            "usage": res.usage,
        }
        return res.parsed_json, meta
