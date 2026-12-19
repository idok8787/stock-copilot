"""Centralized hot-reloadable tiered & per-task model routing policy for `agy.exe`.

Priority order:
  1. Explicit CLI / caller override (e.g. `--model`, `--effort`)
  2. `config/models.yaml` (hot-reloaded automatically on mtime change, no Bot restart needed)
  3. `.env` / environment variables (`AGY_MODEL_TEXT`, `AGY_MODEL_CHAT`, `AGY_MODEL_DECISION`, `AGY_MODEL_CLAUDE`, `AGY_EFFORT`, `DISCORD_AUTO_DEEP`)
  4. Built-in defaults

Future Web Backend / SQLite note:
  `ModelPolicyManager` is intentionally isolated so a future dashboard API can read/write
  `config/models.yaml` or attach an override store without changing any caller.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

DEFAULT_TEXT_MODEL = "gemini-4-hydrogen-low"
DEFAULT_CHAT_MODEL = "gemini-4-hydrogen-medium"
DEFAULT_DECISION_MODEL = "gemini-4-neon-medium"
DEFAULT_CLAUDE_MODEL = "claude-sonnet-5-5-medium"

DEFAULT_TEXT_EFFORT = "low"
DEFAULT_CHAT_EFFORT = "low"
DEFAULT_DECISION_EFFORT = "medium"
DEFAULT_CLAUDE_EFFORT = "low"

VALID_EFFORTS = frozenset({"low", "medium", "high"})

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

DEFAULT_TASK_TIERS: dict[str, str] = {
    "gooaye.turn1": "text",
    "gooaye.turn2": "text",
    "gooaye.turn3": "decision",
    "macro_brief": "text",
    "stock_decision": "decision",
    "tw_flow_commentary": "text",
    "discord.chat": "chat",
    "discord.fast": "text",
    "discord.deep": "decision",
    "discord.claude": "claude",
}


def _strip_inline_comment(line: str) -> str:
    """Strip `# ...` comments that are outside single/double quotes."""
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            return line[:idx].rstrip()
    return line.rstrip()


def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    lower = val.lower()
    if lower in ("true", "yes", "on"):
        return True
    if lower in ("false", "no", "off"):
        return False
    if lower in ("null", "none", "~"):
        return None
    return val


def _parse_simple_yaml(text: str) -> dict[str, Any]:
    """Minimal zero-dependency parser for the 3-level mapping structure of `config/models.yaml`."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]

    for raw_line in text.splitlines():
        cleaned = _strip_inline_comment(raw_line)
        if not cleaned.strip():
            continue
        if ":" not in cleaned:
            raise ValueError(f"Invalid YAML line (missing ':'): {raw_line!r}")

        indent = len(cleaned) - len(cleaned.lstrip(" "))
        key, rest = cleaned.lstrip(" ").split(":", 1)
        key = key.strip().strip('"').strip("'")
        val_str = rest.strip()

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]

        if not val_str:
            child: dict[str, Any] = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = _parse_scalar(val_str)

    return root


def load_models_yaml(path: Path) -> dict[str, Any]:
    """Read and parse `config/models.yaml` into a dict."""
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8")
    data = _parse_simple_yaml(raw)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a top-level mapping")
    return data


def _yaml_scalar_str(val: str) -> str:
    s = str(val).strip()
    if any(ch in s for ch in (":", "#", '"', "'", "\n", "\r")):
        escaped = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")
        return f'"{escaped}"'
    return s


def save_models_yaml(
    path: Path,
    *,
    tiers: dict[str, dict[str, str]],
    tasks: dict[str, dict[str, Any]],
    auto_deep: bool = True,
) -> None:
    """Persist tiers, per-task overrides, and discord flags to `config/models.yaml` safely."""
    lines: list[str] = [
        "# 熱載入 AGY 模型路由設定（修改後免重啟 Discord Bot，下次呼叫自動生效）",
        "# 優先順序：config/models.yaml > .env（AGY_MODEL_* / AGY_EFFORT / DISCORD_AUTO_DEEP）> 內建預設值",
        "# effort 可選值：low | medium | high",
        "",
        "tiers:",
    ]
    for tier_name in ("text", "chat", "decision", "claude"):
        t = tiers.get(tier_name) or {}
        m = str(t.get("model") or "").strip()
        e = _normalize_effort(t.get("effort"), "low")
        lines.append(f"  {tier_name}:")
        lines.append(f"    model: {_yaml_scalar_str(m)}")
        lines.append(f"    effort: {e}")

    lines.extend(["", "# 各任務獨立設定：預設繼承 tier，如需單獨覆寫可填入 model / effort", "tasks:"])
    all_task_keys = list(DEFAULT_TASK_TIERS.keys()) + [k for k in tasks.keys() if k not in DEFAULT_TASK_TIERS]
    for task_key in all_task_keys:
        cfg = tasks.get(task_key) or {}
        tier_val = _normalize_tier_name(str(cfg.get("tier") or DEFAULT_TASK_TIERS.get(task_key, "chat")))
        model_val = str(cfg.get("model") or "").strip()
        effort_val = str(cfg.get("effort") or "").strip().lower()
        desc_val = str(cfg.get("description") or "").strip()
        lines.append(f"  {task_key}:")
        lines.append(f"    tier: {tier_val}")
        if model_val:
            lines.append(f"    model: {_yaml_scalar_str(model_val)}")
        if effort_val in VALID_EFFORTS:
            lines.append(f"    effort: {effort_val}")
        if desc_val:
            lines.append(f"    description: {_yaml_scalar_str(desc_val)}")

    lines.extend(["", "discord:", f"  auto_deep: {'true' if auto_deep else 'false'}", ""])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text("\n".join(lines), encoding="utf-8")
    tmp_path.replace(path)


def _normalize_tier_name(tier: str) -> str:
    t = tier.strip().lower()
    if t in ("text", "cheap", "fast"):
        return "text"
    if t in ("chat", "balanced", "default"):
        return "chat"
    if t in ("decision", "deep", "heavy"):
        return "decision"
    if t == "claude":
        return "claude"
    return t


def _normalize_effort(effort: str | None, fallback: str = "low") -> str:
    e = (effort or "").strip().lower()
    if e in VALID_EFFORTS:
        return e
    return fallback if fallback in VALID_EFFORTS else "low"


@dataclass(frozen=True, slots=True)
class TaskModelConfig:
    """Resolved model + reasoning effort for a specific task or tier."""

    model: str
    effort: str
    tier: str
    task: str | None = None
    source: str = "default"


@dataclass(frozen=True, slots=True)
class ModelPolicy:
    text_model: str = DEFAULT_TEXT_MODEL
    chat_model: str = DEFAULT_CHAT_MODEL
    decision_model: str = DEFAULT_DECISION_MODEL
    claude_model: str = DEFAULT_CLAUDE_MODEL
    text_effort: str = DEFAULT_TEXT_EFFORT
    chat_effort: str = DEFAULT_CHAT_EFFORT
    decision_effort: str = DEFAULT_DECISION_EFFORT
    claude_effort: str = DEFAULT_CLAUDE_EFFORT
    auto_deep_in_discord: bool = True
    tasks: dict[str, dict[str, Any]] = field(default_factory=dict)
    source_path: str | None = None

    @classmethod
    def from_env(cls, root: Path | None = None) -> "ModelPolicy":
        """Build policy from `.env` / env vars and overlay `config/models.yaml` if present."""
        return cls.from_config(root)

    @classmethod
    def from_config(
        cls,
        root: Path | None = None,
        *,
        config_path: Path | None = None,
    ) -> "ModelPolicy":
        if root is not None:
            env_path = root / ".env"
            if env_path.exists():
                load_dotenv(env_path, override=False)

        env_effort = os.environ.get("AGY_EFFORT", "").strip().lower()
        base_tiers = {
            "text": {
                "model": os.environ.get("AGY_MODEL_TEXT", "").strip() or DEFAULT_TEXT_MODEL,
                "effort": _normalize_effort(env_effort, DEFAULT_TEXT_EFFORT) if env_effort else DEFAULT_TEXT_EFFORT,
            },
            "chat": {
                "model": os.environ.get("AGY_MODEL_CHAT", "").strip() or DEFAULT_CHAT_MODEL,
                "effort": _normalize_effort(env_effort, DEFAULT_CHAT_EFFORT) if env_effort else DEFAULT_CHAT_EFFORT,
            },
            "decision": {
                "model": os.environ.get("AGY_MODEL_DECISION", "").strip() or DEFAULT_DECISION_MODEL,
                "effort": DEFAULT_DECISION_EFFORT,
            },
            "claude": {
                "model": os.environ.get("AGY_MODEL_CLAUDE", "").strip() or DEFAULT_CLAUDE_MODEL,
                "effort": _normalize_effort(env_effort, DEFAULT_CLAUDE_EFFORT) if env_effort else DEFAULT_CLAUDE_EFFORT,
            },
        }
        auto_deep = os.environ.get("DISCORD_AUTO_DEEP", "true").strip().lower() != "false"
        tasks: dict[str, dict[str, Any]] = {}
        resolved_cfg_path = config_path or (root / "config" / "models.yaml" if root is not None else None)
        source_path: str | None = None

        if resolved_cfg_path is not None and resolved_cfg_path.exists():
            data = load_models_yaml(resolved_cfg_path)
            source_path = str(resolved_cfg_path)
            yaml_tiers = data.get("tiers") or {}
            if isinstance(yaml_tiers, dict):
                for name in ("text", "chat", "decision", "claude"):
                    entry = yaml_tiers.get(name)
                    if isinstance(entry, dict):
                        m = str(entry.get("model") or "").strip()
                        e = str(entry.get("effort") or "").strip()
                        if m:
                            base_tiers[name]["model"] = m
                        if e:
                            base_tiers[name]["effort"] = _normalize_effort(e, base_tiers[name]["effort"])
                    elif isinstance(entry, str) and entry.strip():
                        base_tiers[name]["model"] = entry.strip()

            yaml_tasks = data.get("tasks") or {}
            if isinstance(yaml_tasks, dict):
                for task_key, cfg in yaml_tasks.items():
                    if isinstance(cfg, dict):
                        tasks[str(task_key)] = dict(cfg)

            yaml_discord = data.get("discord") or {}
            if isinstance(yaml_discord, dict) and "auto_deep" in yaml_discord:
                val = yaml_discord["auto_deep"]
                if isinstance(val, bool):
                    auto_deep = val
                elif isinstance(val, str):
                    auto_deep = val.strip().lower() not in ("false", "0", "no", "off")

        return cls(
            text_model=base_tiers["text"]["model"],
            chat_model=base_tiers["chat"]["model"],
            decision_model=base_tiers["decision"]["model"],
            claude_model=base_tiers["claude"]["model"],
            text_effort=base_tiers["text"]["effort"],
            chat_effort=base_tiers["chat"]["effort"],
            decision_effort=base_tiers["decision"]["effort"],
            claude_effort=base_tiers["claude"]["effort"],
            auto_deep_in_discord=auto_deep,
            tasks=tasks,
            source_path=source_path,
        )

    def tier_model(self, tier: str) -> str:
        t = _normalize_tier_name(tier)
        if t == "text":
            return self.text_model
        if t == "chat":
            return self.chat_model
        if t == "decision":
            return self.decision_model
        if t == "claude":
            return self.claude_model
        return tier

    def tier_effort(self, tier: str) -> str:
        t = _normalize_tier_name(tier)
        if t == "text":
            return self.text_effort
        if t == "chat":
            return self.chat_effort
        if t == "decision":
            return self.decision_effort
        if t == "claude":
            return self.claude_effort
        return "low"

    def resolve(self, tier: str) -> str:
        return self.tier_model(tier)

    def resolve_task(
        self,
        task_key: str,
        *,
        model_override: str | None = None,
        effort_override: str | None = None,
    ) -> TaskModelConfig:
        """Resolve `(model, effort)` for a named task, with optional CLI/caller override."""
        task_cfg = self.tasks.get(task_key) or {}
        raw_tier = str(task_cfg.get("tier") or DEFAULT_TASK_TIERS.get(task_key, "chat")).strip()
        tier_name = _normalize_tier_name(raw_tier)

        explicit_model = str(task_cfg.get("model") or "").strip()
        explicit_effort = str(task_cfg.get("effort") or "").strip()

        model = explicit_model or self.tier_model(tier_name)
        effort = _normalize_effort(explicit_effort, self.tier_effort(tier_name)) if explicit_effort else self.tier_effort(tier_name)
        source = "task" if explicit_model or explicit_effort else ("tier" if self.source_path else "default")

        if model_override is not None and str(model_override).strip():
            model = self.resolve(str(model_override).strip())
            source = "override"
        if effort_override is not None and str(effort_override).strip():
            effort = _normalize_effort(str(effort_override).strip(), effort)

        return TaskModelConfig(model=model, effort=effort, tier=tier_name, task=task_key, source=source)

    def should_escalate_to_decision(self, user_text: str) -> bool:
        """Heuristic: escalate Discord messages asking for synthesis/buy-sell decisions to flagship tier."""
        if not self.auto_deep_in_discord:
            return False
        cleaned = re.sub(r"\s+", "", user_text)
        return any(kw in cleaned for kw in DECISION_TRIGGER_PATTERNS)

    def to_dict(self) -> dict[str, Any]:
        """Serialize current effective policy for API / Web Dashboard inspection."""
        all_tasks = sorted(set(DEFAULT_TASK_TIERS.keys()) | set(self.tasks.keys()))
        return {
            "source_path": self.source_path,
            "tiers": {
                "text": {"model": self.text_model, "effort": self.text_effort},
                "chat": {"model": self.chat_model, "effort": self.chat_effort},
                "decision": {"model": self.decision_model, "effort": self.decision_effort},
                "claude": {"model": self.claude_model, "effort": self.claude_effort},
            },
            "tasks": {
                key: {
                    "model": (cfg := self.resolve_task(key)).model,
                    "effort": cfg.effort,
                    "tier": cfg.tier,
                    "source": cfg.source,
                    "description": str((self.tasks.get(key) or {}).get("description") or ""),
                }
                for key in all_tasks
            },
            "discord": {"auto_deep": self.auto_deep_in_discord},
        }


class ModelPolicyManager:
    """Thread-safe hot-reloading wrapper around `ModelPolicy`.

    Watches `config/models.yaml` (and `.env` as fallback) via `mtime_ns`.
    If a file is edited while the user is saving or contains invalid syntax,
    it keeps the last known-good policy and logs a warning instead of crashing.
    """

    def __init__(self, root: Path, *, config_path: Path | None = None) -> None:
        self.root = root.resolve()
        self.config_path = (config_path or (self.root / "config" / "models.yaml")).resolve()
        self._lock = threading.Lock()
        self._cached_mtime_ns: int | None = None
        self._cached_policy: ModelPolicy = ModelPolicy.from_config(self.root, config_path=self.config_path)
        self._cached_mtime_ns = self._stat_mtime_ns()

    def _stat_mtime_ns(self) -> int | None:
        try:
            return self.config_path.stat().st_mtime_ns
        except OSError:
            return None

    def current(self) -> ModelPolicy:
        with self._lock:
            cur_mtime = self._stat_mtime_ns()
            if cur_mtime != self._cached_mtime_ns:
                try:
                    new_policy = ModelPolicy.from_config(self.root, config_path=self.config_path)
                    self._cached_policy = new_policy
                    self._cached_mtime_ns = cur_mtime
                    logger.info("Hot-reloaded model policy from %s", self.config_path)
                except Exception as exc:
                    logger.warning(
                        "Failed to reload %s (%s); keeping previous model policy",
                        self.config_path,
                        exc,
                    )
                    # Keep _cached_mtime_ns updated only if file disappears? Better keep old mtime
                    # so after user fixes syntax it reloads on next call.
                    self._cached_mtime_ns = cur_mtime
            return self._cached_policy

    def reload(self) -> ModelPolicy:
        """Force an immediate reload from disk (useful for future Web API endpoints)."""
        with self._lock:
            new_policy = ModelPolicy.from_config(self.root, config_path=self.config_path)
            self._cached_policy = new_policy
            self._cached_mtime_ns = self._stat_mtime_ns()
            return self._cached_policy

    def resolve_task(
        self,
        task_key: str,
        *,
        model_override: str | None = None,
        effort_override: str | None = None,
    ) -> TaskModelConfig:
        return self.current().resolve_task(
            task_key,
            model_override=model_override,
            effort_override=effort_override,
        )


def infer_quota_group(model_name: str | None) -> str:
    """Map an `agy` model ID to its corresponding `agy usage` quota bucket."""
    if not model_name:
        return "Gemini Models"
    m = model_name.lower()
    if "claude" in m or "gpt" in m:
        return "Claude and GPT models"
    return "Gemini Models"
