"""Centralized tiered model routing policy for `agy.exe` (save quota on text tasks, reserve flagship for decisions).

Reads overrides from `.env` (or environment variables):
  AGY_MODEL_TEXT=gemini-4-hydrogen-low         # Bulk text parsing, denoising, transcript summarization, flow blurb
  AGY_MODEL_CHAT=gemini-4-hydrogen-medium      # Daily Discord Q&A & MCP data lookups
  AGY_MODEL_DECISION=gemini-4-neon-medium      # Deep synthesis, stock entry/exit decisions, !deep
  AGY_MODEL_CLAUDE=claude-sonnet-5-5-medium    # Optional separate Claude/GPT quota bucket (!claude / !mode claude)
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_TEXT_MODEL = "gemini-4-hydrogen-low"
DEFAULT_CHAT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_DECISION_MODEL = "gemini-4-neon-medium"
DEFAULT_CLAUDE_MODEL = "claude-sonnet-5-5-medium"

# Keywords that trigger automatic escalation from `chat` -> `decision` in Discord `auto` mode
DECISION_TRIGGER_PATTERNS = (
    "決策",
    "進場",
    "出場",
    "買點",
    "賣點",
    "加碼",
    "減碼",
    "停損",
    "停利",
    "倉位",
    "配置",
    "值不值得",
    "適合買",
    "適合進",
    "可以買嗎",
    "要買嗎",
    "要賣嗎",
    "深度分析",
    "完整分析",
    "綜合分析",
    "綜合整理",
    "幫我整理",
    "總結整理",
    "統整",
    "幫我判斷",
    "評估一下",
    "投資建議",
    "策略",
    "比較一下",
    "對比",
)


@dataclass(frozen=True, slots=True)
class ModelPolicy:
    text_model: str = DEFAULT_TEXT_MODEL
    chat_model: str = DEFAULT_CHAT_MODEL
    decision_model: str = DEFAULT_DECISION_MODEL
    claude_model: str = DEFAULT_CLAUDE_MODEL
    auto_deep_in_discord: bool = True

    @classmethod
    def from_env(cls, root: Path | None = None) -> "ModelPolicy":
        if root is not None:
            env_path = root / ".env"
            if env_path.exists():
                load_dotenv(env_path, override=False)
        return cls(
            text_model=os.environ.get("AGY_MODEL_TEXT", "").strip() or DEFAULT_TEXT_MODEL,
            chat_model=os.environ.get("AGY_MODEL_CHAT", "").strip() or DEFAULT_CHAT_MODEL,
            decision_model=os.environ.get("AGY_MODEL_DECISION", "").strip() or DEFAULT_DECISION_MODEL,
            claude_model=os.environ.get("AGY_MODEL_CLAUDE", "").strip() or DEFAULT_CLAUDE_MODEL,
            auto_deep_in_discord=os.environ.get("DISCORD_AUTO_DEEP", "true").strip().lower() != "false",
        )

    def resolve(self, tier: str) -> str:
        t = tier.strip().lower()
        if t in ("text", "cheap", "fast"):
            return self.text_model
        if t in ("chat", "balanced", "default"):
            return self.chat_model
        if t in ("decision", "deep", "heavy"):
            return self.decision_model
        if t == "claude":
            return self.claude_model
        # Allow passing an explicit agy model ID directly
        return tier

    def should_escalate_to_decision(self, user_text: str) -> bool:
        """Heuristic: escalate Discord messages asking for synthesis/buy-sell decisions to flagship tier."""
        if not self.auto_deep_in_discord:
            return False
        cleaned = re.sub(r"\s+", "", user_text)
        return any(kw in cleaned for kw in DECISION_TRIGGER_PATTERNS)


def infer_quota_group(model_name: str | None) -> str:
    """Map an `agy` model ID to its corresponding `agy usage` quota bucket."""
    if not model_name:
        return "Gemini Models"
    m = model_name.lower()
    if "claude" in m or "gpt" in m:
        return "Claude and GPT models"
    return "Gemini Models"
