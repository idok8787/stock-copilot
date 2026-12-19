"""Discord Bot Channel Adapter bridged to host `agy.exe` + Stock Platform Capabilities.

Features:
- Connects via Discord Gateway WebSocket (runs 100% locally, no public IP / HTTPS needed).
- Whitelist protection via DISCORD_ALLOWED_USER_IDS / DISCORD_ALLOWED_CHANNEL_IDS.
- Per-channel persistent AGY session (`--resume <conversation_id>`) with asyncio.Lock serialization.
- 0-token fast-path commands (!help, !usage, !reset, !flow, !margin, !kline, !chips, !raw, !watchlist, !sync).
- Natural-language assistant mode powered by `agy.exe` + native `stock-platform` MCP tools.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

import discord
from dotenv import load_dotenv

from stock_platform.agents.model_policy import ModelPolicyManager
from stock_platform.agents.runner import AgyCliRunner, AgentTurnResult
from stock_platform.channels.base import ChannelAdapter, OutboundMessage
from stock_platform.core.capabilities import CapabilityRegistry


TZ_TW = timezone(timedelta(hours=8))


def _parse_id_set(raw: str | None) -> set[int]:
    if not raw:
        return set()
    out: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        s = part.strip()
        if s.isdigit():
            out.add(int(s))
    return out


def chunk_discord_text(text: str, max_len: int = 1900) -> list[str]:
    """Split long Markdown messages cleanly along newline boundaries under Discord's 2000-char limit."""
    text = text.strip()
    if not text:
        return ["(無內容)"]
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_len:
        cut = remaining.rfind("\n\n", 0, max_len)
        if cut < max_len // 3:
            cut = remaining.rfind("\n", 0, max_len)
        if cut < max_len // 3:
            cut = max_len
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


def _fmt_utc_to_tw(utc_str: str | None) -> str:
    if not utc_str:
        return "—"
    try:
        dt = datetime.fromisoformat(utc_str.replace("Z", "+00:00"))
        return dt.astimezone(TZ_TW).strftime("%m/%d %H:%M")
    except Exception:
        return utc_str


def _fmt_compact_args(args: dict[str, Any] | None, max_len: int = 72) -> str:
    if not args or not isinstance(args, dict):
        return ""
    parts: list[str] = []
    for k, v in args.items():
        if k == "html_content":
            parts.append(f"{k}=<HTML {len(str(v))} chars>")
            continue
        vs = json.dumps(v, ensure_ascii=False)
        if len(vs) > 32:
            vs = vs[:29] + "..."
        parts.append(f"{k}={vs}")
    joined = ", ".join(parts)
    if len(joined) > max_len:
        joined = joined[: max_len - 3] + "..."
    return f"({joined})" if joined else ""


def _fmt_tokens(n: int) -> str:
    if n >= 1000:
        return f"{n / 1000:.1f}k"
    return str(n)


def _fmt_quota_window(before: int | None, after: int | None, used: int | None, reset_detected: bool) -> str:
    if before is None or after is None:
        return f"{after}%" if after is not None else "—"
    if reset_detected:
        return f"`{before}% → {after}%`（已重置）"
    if used and used > 0:
        return f"`{before}% → {after}%`（**-{used}%**）"
    return f"`{before}% → {after}%`（`<1%`）"


def _format_usage_receipt(
    *,
    model_name: str,
    tier_label: str,
    duration_seconds: float,
    usage: dict[str, Any],
    quota_diff: dict[str, Any] | None,
    daily_summary: dict[str, Any] | None,
) -> str:
    inp = int(usage.get("input_tokens") or 0)
    cache = int(usage.get("cache_read_tokens") or 0)
    think = int(usage.get("thinking_tokens") or 0)
    out = int(usage.get("output_tokens") or 0)

    lines = [f"> 📊 **本次額度消耗**｜`{model_name}`（{tier_label} · {duration_seconds:.1f}s）"]
    if quota_diff:
        grp = quota_diff.get("model_group") or "Gemini Models"
        w5 = _fmt_quota_window(
            quota_diff.get("five_hour_before"),
            quota_diff.get("five_hour_after"),
            quota_diff.get("five_hour_used"),
            bool(quota_diff.get("five_hour_reset_detected")),
        )
        ww = _fmt_quota_window(
            quota_diff.get("weekly_before"),
            quota_diff.get("weekly_after"),
            quota_diff.get("weekly_used"),
            bool(quota_diff.get("weekly_reset_detected")),
        )
        lines.append(f"> • **{grp}**：5h {w5}｜每週 {ww}")

    cache_part = f"（快取 `{_fmt_tokens(cache)}`）" if cache else ""
    think_part = f"｜思考 `{_fmt_tokens(think)}`" if think else ""
    lines.append(f"> • **Token**：輸入 `{_fmt_tokens(inp)}`{cache_part}{think_part}｜輸出 `{_fmt_tokens(out)}`")

    if daily_summary and daily_summary.get("totals"):
        t = daily_summary["totals"]
        q_cnt = int(t.get("query_count") or 0)
        d_in = int(t.get("input_tokens") or 0)
        d_out = int(t.get("output_tokens") or 0)
        d_5h = int(t.get("five_hour_used_sum") or 0)
        pct_note = f"｜累計扣 5h `-{d_5h}%`" if d_5h > 0 else ""
        lines.append(f"> • **今日 DC 累計**：第 `{q_cnt}` 題（輸入 `{_fmt_tokens(d_in)}` / 輸出 `{_fmt_tokens(d_out)}`{pct_note}）")

    return "\n".join(lines)


class _LiveTraceTracker:
    """Collects live NDJSON `stream-json` events from `agy.exe` and renders a clean Discord Embed."""

    def __init__(self, *, model_name: str = "", tier_label: str = "") -> None:
        self.started_at = time.monotonic()
        self.model_name = model_name
        self.tier_label = tier_label
        self.entries: dict[int, dict[str, Any]] = {}
        self.order: list[int] = []
        self.step_tool_label: dict[int, str] = {}
        self.thinking_rounds = 0
        self.mcp_calls = 0
        self.web_searches = 0
        self.files_read = 0
        self.writing_response = False
        self._text_steps: set[int] = set()

    def ingest(self, evt: dict[str, Any]) -> bool:
        """Process one stream-json event. Returns True if visual trace state changed."""
        if evt.get("event") != "step_update":
            return False
        upd = evt.get("step_update") or {}
        step_idx = upd.get("step_index")
        if step_idx is None:
            return False
        step_idx = int(step_idx)
        step_type = str(upd.get("step_type") or "")
        state = str(upd.get("state") or "")
        dur = float(upd.get("duration_seconds") or 0.0)

        if step_type == "agent_response":
            if upd.get("text_delta"):
                self._text_steps.add(step_idx)
                if not self.writing_response:
                    self.writing_response = True
                    return True
                return False

            if state == "DONE" and step_idx not in self._text_steps:
                usage = upd.get("usage") or {}
                think_tok = int(usage.get("thinking_tokens") or 0)
                if step_idx not in self.entries:
                    self.thinking_rounds += 1
                    self.order.append(step_idx)
                    self.entries[step_idx] = {
                        "kind": "thinking",
                        "state": "DONE",
                        "label": f"🧠 思考與決策 #{self.thinking_rounds}",
                        "detail": f"thinking {think_tok} tok" if think_tok else "",
                        "duration": dur,
                    }
                    return True
            return False

        if step_type != "tool":
            return False

        tool_name = str(upd.get("tool_name") or "")
        info = upd.get("tool_info") or {}
        params = info.get("parameters") or {}
        output_summary = str(info.get("output") or "").strip()

        parsed = self._describe_tool(step_idx, tool_name, params, output_summary)
        if parsed is None:
            return False

        kind, label, detail = parsed
        is_new = step_idx not in self.entries
        if is_new:
            self.order.append(step_idx)
            if kind == "mcp":
                self.mcp_calls += 1
            elif kind == "web":
                self.web_searches += 1
            elif kind == "file":
                self.files_read += 1

        self.entries[step_idx] = {
            "kind": kind,
            "state": state,
            "label": label,
            "detail": detail,
            "duration": dur,
        }
        return True

    def _describe_tool(
        self,
        step_idx: int,
        tool_name: str,
        params: dict[str, Any],
        output_summary: str,
    ) -> tuple[str, str, str] | None:
        if tool_name == "call_mcp_tool":
            mcp_tool = str(params.get("ToolName") or "unknown")
            mcp_args = params.get("Arguments")
            if isinstance(mcp_args, str):
                try:
                    mcp_args = json.loads(mcp_args)
                except Exception:
                    mcp_args = {}
            self.step_tool_label[step_idx] = mcp_tool
            arg_str = _fmt_compact_args(mcp_args if isinstance(mcp_args, dict) else {})
            out_note = ""
            if output_summary:
                if output_summary.startswith(("{", "[")):
                    out_note = f"回傳 {len(output_summary):,} 字元"
                else:
                    out_note = re.sub(r"\s+", " ", output_summary)[:56]
            return ("mcp", f"🔌 MCP **`{mcp_tool}`**{arg_str}", out_note)

        if tool_name == "search_web":
            q = str(params.get("query") or "").strip()
            if len(q) > 64:
                q = q[:61] + "..."
            self.step_tool_label[step_idx] = "search_web"
            return ("web", f"🌐 網路查證：`{q}`", "")

        if tool_name in ("read_file", "view_file"):
            raw_path = str(params.get("Path") or params.get("AbsolutePath") or "")
            norm = raw_path.replace("/", "\\").lower()
            # Skip internal MCP JSON schema lookups (noise right before the real MCP call)
            if "\\mcp\\" in norm and norm.endswith(".json"):
                return None
            # Detect Skill activation
            if norm.endswith("\\skill.md"):
                skill_name = Path(raw_path).parent.name
                return ("skill", f"🧩 載入 Skill：**`{skill_name}`**", "")
            # Detect reading large tool output saved by agy
            m_step = re.search(r"\\steps\\(\d+)\\output\.txt$", norm)
            if m_step:
                ref_idx = int(m_step.group(1))
                ref_name = self.step_tool_label.get(ref_idx, f"步驟#{ref_idx}")
                s_ln = params.get("StartLine")
                e_ln = params.get("EndLine")
                ln_txt = f"第 {s_ln}–{e_ln} 行" if s_ln and e_ln else ""
                detail = f"{ln_txt} / {output_summary}" if ln_txt and output_summary else (ln_txt or output_summary)
                return ("expand", f"📖 展開 **`{ref_name}`** 回傳資料", detail[:64])
            fname = Path(raw_path).name if raw_path else "檔案"
            return ("file", f"📄 讀取檔案：`{fname}`", output_summary[:48])

        arg_str = _fmt_compact_args(params, max_len=56)
        return ("other", f"🛠️ `{tool_name}`{arg_str}", output_summary[:48])

    def build_embed(
        self,
        *,
        final_result: AgentTurnResult | None = None,
        error_text: str | None = None,
    ) -> discord.Embed:
        elapsed = final_result.duration_seconds if final_result else (time.monotonic() - self.started_at)

        lines: list[str] = []
        for idx in self.order:
            e = self.entries[idx]
            icon = "✅" if e["state"] == "DONE" else "⏳"
            meta_parts: list[str] = []
            if e["detail"]:
                meta_parts.append(e["detail"])
            if e["state"] == "DONE" and e["duration"] > 0:
                meta_parts.append(f"{e['duration']:.1f}s")
            meta = f" *({' · '.join(meta_parts)})*" if meta_parts else ""
            lines.append(f"{icon} {e['label']}{meta}")

        if final_result is None and error_text is None:
            if self.writing_response:
                lines.append("✍️ 正在整理資料並撰寫最終回覆…")
            elif not lines:
                lines.append("⏳ 正在理解問題並規劃需查詢的資料來源…")

        # Keep under Discord Embed description limit (4096 chars)
        desc = "\n".join(lines[-20:])
        if len(lines) > 20:
            desc = f"*…（前略 {len(lines) - 20} 個步驟）*\n" + desc
        if len(desc) > 3600:
            desc = desc[-3550:]

        if error_text:
            embed = discord.Embed(
                title=f"❌ AGY 處理中斷（{elapsed:.1f}s）",
                description=desc or "尚無執行步驟",
                color=0xEF4444,
            )
            embed.set_footer(text=f"MCP {self.mcp_calls} 次｜搜尋 {self.web_searches} 次")
            return embed

        if final_result is not None:
            usage = final_result.usage or {}
            think_tok = int(usage.get("thinking_tokens") or 0)
            cache_tok = int(usage.get("cache_read_tokens") or 0)
            out_tok = int(usage.get("output_tokens") or 0)
            footer_parts = []
            if self.model_name:
                tag = f" [{self.tier_label}]" if self.tier_label else ""
                footer_parts.append(f"模型 {self.model_name}{tag}")
            footer_parts.append(f"耗時 {elapsed:.1f}s")
            if self.mcp_calls:
                footer_parts.append(f"MCP {self.mcp_calls} 次")
            if self.web_searches:
                footer_parts.append(f"搜尋 {self.web_searches} 次")
            if think_tok:
                footer_parts.append(f"思考 {_fmt_tokens(think_tok)}")
            if cache_tok:
                footer_parts.append(f"快取 {_fmt_tokens(cache_tok)}")
            if out_tok:
                footer_parts.append(f"輸出 {_fmt_tokens(out_tok)}")

            embed = discord.Embed(
                title="🔍 思考與資料調用軌跡",
                description=desc or "（直接依對話上下文回覆，未呼叫外部工具）",
                color=0x22C55E,
            )
            embed.set_footer(text="｜".join(footer_parts))
            return embed

        model_hint = f"｜{self.model_name} [{self.tier_label}]" if self.model_name else ""
        embed = discord.Embed(
            title=f"🧠 AGY 正在分析思考中…（{elapsed:.1f}s）",
            description=desc,
            color=0x38BDF8,
        )
        embed.set_footer(text=f"即時追蹤 MCP 與資料來源{model_hint}｜!trace off 可關閉")
        return embed


class StockDiscordBot(ChannelAdapter):
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        load_dotenv(self.root / ".env")

        self.token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
        self.allowed_users = _parse_id_set(os.environ.get("DISCORD_ALLOWED_USER_IDS"))
        self.allowed_channels = _parse_id_set(os.environ.get("DISCORD_ALLOWED_CHANNEL_IDS"))
        self.require_mention = os.environ.get("DISCORD_REQUIRE_MENTION", "false").lower() == "true"
        self.agy_effort = os.environ.get("AGY_EFFORT", "low").strip() or "low"
        self.policy_manager = ModelPolicyManager(self.root)
        # Keep backward compatibility for startup display / legacy AGY_MODEL
        self.model_policy = self.policy_manager.current()
        self.agy_model = os.environ.get("AGY_MODEL", "").strip() or self.model_policy.chat_model
        self.min_five_hour_pct = int(os.environ.get("AGY_MIN_FIVE_HOUR_PCT", "10"))
        self.default_show_trace = os.environ.get("DISCORD_SHOW_TRACE", "true").strip().lower() != "false"
        self._channel_trace_override: dict[str, bool] = {}
        self._channel_mode: dict[str, str] = {}  # auto | fast | deep | claude

        ws_env = os.environ.get("AGY_WORKSPACE_DIR", "").strip()
        self.agy_workspace = Path(ws_env).resolve() if ws_env else (self.root / "workspace").resolve()
        self.agy_workspace.mkdir(parents=True, exist_ok=True)
        (self.agy_workspace / "exports").mkdir(parents=True, exist_ok=True)

        self.registry = CapabilityRegistry(self.root)
        self.runner = AgyCliRunner(
            default_cwd=self.agy_workspace,
            default_effort=self.agy_effort,
            default_model=self.agy_model,
            default_settings_path=self.root / "config" / "agy_mcp_settings.json",
            disable_slash_commands=False,  # allow `.agents/skills/discord-html-report/SKILL.md`!
        )
        self._channel_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

        intents = discord.Intents.default()
        intents.message_content = True
        self.client = discord.Client(intents=intents)
        self._wire_events()

    def _is_authorized(self, message: discord.Message) -> bool:
        if message.author.bot:
            return False
        if self.allowed_users and message.author.id not in self.allowed_users:
            return False
        if self.allowed_channels and message.channel.id not in self.allowed_channels:
            return False
        return True

    def _build_assistant_bootstrap_prompt(self, user_text: str) -> str:
        wl = self.registry.platform_store.list_watchlist()
        wl_str = ", ".join(f"{w['symbol']}({w['note']})" if w["note"] else w["symbol"] for w in wl) or "尚無自選股"
        py_exe = sys.executable
        tool_script = self.root / "scripts" / "platform_tool.py"
        return (
            "你是使用者的專屬本機台股投資研究助理（類似本機版 Meta Muse），透過 Discord 與使用者對話。\n"
            f"使用者目前自選股：{wl_str}\n"
            "【你可以使用的平台能力】\n"
            "1. 你已掛載 `stock-platform` MCP 工具（包含 `tw_get_money_flow`, `tw_get_theme_detail`, `tw_get_margin_highlights`, "
            "`market_analyze_kline`, `stock_get_full_packet`, `gooaye_list_episodes`, `gooaye_get_episode`, `gooaye_get_section_text`, "
            "`gooaye_search_opinions`, `macro_get_daily_brief`, `watchlist_manage`, `platform_trigger_sync`, `platform_prepare_html_report`）。\n"
            "2. 你具備 `discord-html-report` Skill：當使用者需要看視覺化圖表、儀表板、K 線圖、或明確要求傳 `.html` 檔案在手機看時，"
            "請呼叫 `platform_prepare_html_report` 取得檔案路徑，並在回覆最後加上 `[[ATTACH: <file_path>]]`，Discord Bot 會自動把該 `.html` 檔以附件傳給使用者！\n"
            "3. **嚴禁繞過官方管線**：當使用者要求「整理最新股癌／某集股癌」、「跑今日總經早報」、「更新資金流」或「做某檔個股完整決策」時，"
            "如果 SQLite 尚無最新資料（先用 `gooaye_list_episodes` / `macro_get_daily_brief` 檢查），"
            "**必須呼叫 `platform_trigger_sync(target=\"gooaye\" | \"macro\" | \"tw_flow\" | \"stock_decision\")`** 跑完整官方管線並產生正式報告存入 `data/reports/`，"
            "之後再用對應的 `report_type` 附加 HTML；**禁止用 `search_web` + `custom_html` 自己拼簡版替代官方報告**。\n"
            "【回答紀律】\n"
            "- 所有股價、指標、外資/投信金額、融資、集保千張大戶、營收財報與股癌觀點必須 100% 來自工具真實回傳，嚴禁編造數字。\n"
            "- 涉及分析判斷時，請先用 2–3 行精簡列出 `🧭 研判脈絡`（說明你交叉比對了哪幾個維度的數據、為何得出結論），再給出重點結論與價位/行動建議，讓使用者清楚你的思考邏輯。\n"
            "- 回答請精簡、有條理、適合 Discord 手機閱讀（善用重點條列與粗體，通常控制在 1,200 字內，除非使用者明確要求拉原文）。\n"
            "- 若問題涉及最新突發消息，可搭配 `search_web` 查證並標註可信度。\n"
            "- 最後簡短註明僅供研究參考非投資建議。\n\n"
            f"使用者訊息：\n{user_text}"
        )

    def _extract_safe_attachments(self, raw_text: str) -> tuple[str, list[Path]]:
        """Extract [[ATTACH: <path>]] markers, validate safe directories/extensions, and strip tags."""
        allowed_roots = [
            (self.root / "data" / "reports").resolve(),
            self.agy_workspace.resolve(),
        ]
        allowed_exts = {".html", ".md", ".png", ".jpg", ".csv", ".json"}
        files: list[Path] = []
        seen: set[str] = set()

        def _repl(match: re.Match[str]) -> str:
            cand_str = match.group(1).strip().strip('"').strip("'")
            try:
                p = Path(cand_str).resolve()
            except Exception:
                return ""
            in_allowed = any(root in p.parents or p == root for root in allowed_roots)
            if (
                in_allowed
                and p.is_file()
                and p.suffix.lower() in allowed_exts
                and p.stat().st_size <= 8 * 1024 * 1024
                and str(p) not in seen
            ):
                seen.add(str(p))
                files.append(p)
            return ""

        cleaned = re.sub(r"\[\[ATTACH:\s*([^\]]+?)\s*\]\]", _repl, raw_text).strip()
        return cleaned, files

    async def _send_chunks(
        self,
        channel: discord.abc.Messageable,
        text: str,
        attachments: list[Path] | None = None,
    ) -> None:
        chunks = chunk_discord_text(text)
        for i, chunk in enumerate(chunks):
            if i == len(chunks) - 1 and attachments:
                dc_files = [discord.File(str(p), filename=p.name) for p in attachments[:5]]
                await channel.send(chunk, files=dc_files)
            else:
                await channel.send(chunk)

    # ------------------------------------------------------------------
    # 0-Token Fast-Path Commands
    # ------------------------------------------------------------------
    async def _handle_fast_command(self, message: discord.Message, text: str) -> bool:
        parts = text.split()
        cmd = parts[0].lower()
        args = parts[1:]
        channel_key = f"discord:{message.channel.id}"

        if cmd in ("!help", "/help"):
            help_txt = (
                "🤖 **台股投資助理指令表**\n\n"
                "**💬 自然語言模式（直接打字即可喚醒 `agy.exe` 助理，已啟用分級省額度路由）**\n"
                f"• 預設 `auto`：日常查詢用輕量 `{self.model_policy.chat_model}`，遇到進出場／決策／整理關鍵字自動升級 `{self.model_policy.decision_model}`！\n"
                "• 單次指定：`!fast <問題>`（最省流）、`!deep <問題>`（高階決策）、`!claude <問題>`（切到獨立 Claude 額度池）\n"
                "• 頻道模式：`!mode [auto|fast|deep|claude]`\n"
                "• 同頻道自動延續多輪記憶（`--resume`），想開新話題請打 `!reset`。\n\n"
                "**⚡ 0 Token 快捷指令（秒回）**\n"
                "• `!flow` — 今日台股資金潮汐、外資期貨/散戶小台、全市場廣度\n"
                "• `!margin` — 融資大減斷頭 Top 5 ＋ 高資使用率警戒 Top 5\n"
                "• `!kline <代號>` — 獨立 K 線技術分析與進出場價位框（例：`!kline 2330`）\n"
                "• `!chips <代號>` — 個股法人、融資、借券與集保 TDCC 千張大戶\n"
                "• `!html <flow|macro|ep710|kline 2330|2330>` — 秒傳互動 `.html` 報告附件到手機（0 Token）\n"
                "• `!raw <集數> <段號>` — 拉股癌未改寫原文（例：`!raw 710 S2`）\n"
                "• `!watchlist [add|remove|list] [代號] [備註]` — 管理個人自選股\n"
                "• `!sync <tw_flow|macro|gooaye>` — 手動觸發背景資料更新\n"
                "• `!usage` — 查詢本機 `agy.exe` 剩餘額度與重置時間\n"
                "• `!trace [on|off]` — 開啟／關閉「即時思考與 MCP 工具調用軌跡卡」（預設開啟）\n"
                "• `!reset` — 重置本頻道 AGY 對話記憶"
            )
            await self._send_chunks(message.channel, help_txt)
            return True

        if cmd == "!reset":
            cleared = self.registry.platform_store.clear_session(channel_key)
            await message.channel.send("🧹 已重置此頻道的 AGY Session，下一句話會開啟全新對話！" if cleared else "目前此頻道沒有進行中的 Session。")
            return True

        if cmd == "!trace":
            if args and args[0].lower() in ("on", "true", "1"):
                self._channel_trace_override[channel_key] = True
                await message.channel.send("🔍 已**開啟**此頻道的「即時思考與 MCP 工具軌跡卡」。")
            elif args and args[0].lower() in ("off", "false", "0"):
                self._channel_trace_override[channel_key] = False
                await message.channel.send("🔇 已**關閉**此頻道的思考軌跡卡（僅回傳最終答案）。")
            else:
                cur = self._channel_trace_override.get(channel_key, self.default_show_trace)
                await message.channel.send(
                    f"🔍 目前思考與工具軌跡卡狀態：**{'開啟' if cur else '關閉'}**（可用 `!trace on` 或 `!trace off` 切換）。"
                )
            return True

        if cmd == "!mode":
            policy = self.policy_manager.current()
            self.model_policy = policy
            if args and args[0].lower() in ("auto", "fast", "deep", "claude"):
                new_mode = args[0].lower()
                self._channel_mode[channel_key] = new_mode
                labels = {
                    "auto": f"自動分級（日常 `{policy.resolve_task('discord.chat').model}`，決策自動升 `{policy.resolve_task('discord.deep').model}`）",
                    "fast": f"極致省流（一律 `{policy.resolve_task('discord.fast').model}`）",
                    "deep": f"深度決策（一律 `{policy.resolve_task('discord.deep').model}`）",
                    "claude": f"Claude 獨立額度池（一律 `{policy.resolve_task('discord.claude').model}`）",
                }
                await message.channel.send(f"🎛️ 本頻道模型模式已切換為 **`{new_mode}`**：{labels[new_mode]}")
            else:
                cur = self._channel_mode.get(channel_key, "auto")
                await message.channel.send(
                    f"🎛️ **目前本頻道模型模式：`{cur}`**（已熱載入 `config/models.yaml`）\n"
                    f"• `auto`：日常 `{policy.resolve_task('discord.chat').model}` ＋ 決策/整理自動升 `{policy.resolve_task('discord.deep').model}`（推薦）\n"
                    f"• `fast`：極致省額度 `{policy.resolve_task('discord.fast').model}`\n"
                    f"• `deep`：一律深度模型 `{policy.resolve_task('discord.deep').model}`\n"
                    f"• `claude`：改用獨立額度池 `{policy.resolve_task('discord.claude').model}`\n"
                    "切換指令：`!mode auto` / `!mode fast` / `!mode deep` / `!mode claude`（也可單次用 `!fast`、`!deep`、`!claude` 前綴）"
                )
            return True

        if cmd == "!usage":
            async with message.channel.typing():
                entries = await asyncio.to_thread(self.runner.get_usage)
            tw_today = datetime.now(TZ_TW).strftime("%Y-%m-%d")
            summary = self.registry.platform_store.get_daily_usage_summary(tw_today)
            lines = ["📊 **本機 `agy.exe` 帳戶額度狀態（台灣時間）**"]
            for e in entries:
                lines.append(f"• **{e.model_group}**｜{e.window_type}：**{e.remaining_pct}%**（重置：`{_fmt_utc_to_tw(e.reset_at_utc)}`）")
            tot = summary.get("totals") or {}
            if int(tot.get("query_count") or 0) > 0:
                lines.append(
                    f"\n📈 **今日 Discord 問答用量統計（{tw_today}）**：共 **`{tot['query_count']}`** 題｜"
                    f"輸入 `{_fmt_tokens(int(tot['input_tokens']))}`（快取 `{_fmt_tokens(int(tot['cache_read_tokens']))}`）｜"
                    f"輸出 `{_fmt_tokens(int(tot['output_tokens']))}`"
                )
                for row in summary.get("by_model", []):
                    used_txt = f"，觀測扣 5h `-{row['five_hour_used_sum']}%`" if row.get("five_hour_used_sum") else ""
                    lines.append(
                        f"• `{row['model_name']}`（{row['quota_group']}）：**{row['query_count']} 次**｜"
                        f"輸入 `{_fmt_tokens(int(row['input_tokens']))}` / 輸出 `{_fmt_tokens(int(row['output_tokens']))}`{used_txt}"
                    )
            else:
                lines.append(f"\n📈 今日（{tw_today}）尚無 Discord AI 問答消耗紀錄。")
            await self._send_chunks(message.channel, "\n".join(lines))
            return True

        if cmd == "!flow":
            async with message.channel.typing():
                data = await asyncio.to_thread(self.registry.call, "tw_get_money_flow", {"lookback_days": 10})
            m = data["latest_market"]
            d = data.get("derivatives_latest") or {}
            b = data.get("breadth_latest") or {}
            lines = [
                f"🌊 **台股資金潮汐快報｜{data['latest_date']}**",
                f"• **加權**：`{m['taiex_close']:,.2f}`（`{m['taiex_pct']:+.2f}%`）｜成交 `{m['total_turnover_yi']:,.0f}` 億｜電子 `{m['electronic_share_pct']:.1f}%`",
                f"• **現貨法人**：外資 `{m['foreign_net_yi']:+.1f}` 億｜投信 `{m['trust_net_yi']:+.1f}` 億｜融資 `{m['margin_change_yi']:+.1f}` 億",
            ]
            if d:
                lines.append(
                    f"• **期權籌碼**：外資大台 `{d['foreign_tx_net_oi']:+,d}` 口（日 `{d['foreign_tx_oi_change']:+,d}`）｜散戶小台 `{d['retail_mtx_ratio_pct']:+.1f}%`｜P/C `{d.get('pc_oi_ratio_pct', '-')}%`"
                )
            if b:
                lines.append(
                    f"• **市場廣度**：漲 `{b['advancers']}` / 跌 `{b['decliners']}`（漲停 `{b['limit_up']}` / 跌停 `{b['limit_down']}`）｜站上 20MA **`{b.get('above_ma20_pct', '-')}%`**"
                )
            top_up = "、".join(f"{t['name']}({t['total_yi']:+.1f}億)" for t in data["top_rising_themes"][:3])
            top_dn = "、".join(f"{t['name']}({t['total_yi']:+.1f}億)" for t in data["top_ebbing_themes"][:3])
            lines.append(f"• **🔥 買超板塊**：{top_up}")
            lines.append(f"• **❄️ 賣超板塊**：{top_dn}")
            if data.get("signals"):
                lines.append("\n**⚡ 重點訊號**")
                lines.extend(f"- {s}" for s in data["signals"][:5])
            await self._send_chunks(message.channel, "\n".join(lines))
            return True

        if cmd == "!margin":
            async with message.channel.typing():
                data = await asyncio.to_thread(self.registry.call, "tw_get_margin_highlights", {})
            lines = [f"💥 **個股融資與集保大戶快報（融資日：{data.get('trade_date')} · TDCC：{data.get('tdcc_week_date')}）**"]
            lines.append("\n**📉 融資大減斷頭 Top 5（約當金額）**")
            for s in data.get("margin_flush_top", [])[:5]:
                w = f"{s['whale_1000_pct']:.1f}%" if s.get("whale_1000_pct") is not None else "-"
                lines.append(f"• `{s['symbol']}` {s['name']}：`{s['margin_chg_lots']:+,d}` 張（`{s['margin_chg_yi']:+.2f}` 億）｜使用率 `{s['margin_usage_pct']:.1f}%`｜千張大戶 `{w}`")
            lines.append("\n**🚨 高融資使用率警戒 Top 5**")
            for s in data.get("high_usage_top", [])[:5]:
                lines.append(f"• `{s['symbol']}` {s['name']}：使用率 **`{s['margin_usage_pct']:.1f}%`**（餘額 `{s['margin_bal_lots']:,d}` 張，日 `{s['margin_chg_lots']:+,d}`）")
            await self._send_chunks(message.channel, "\n".join(lines))
            return True

        if cmd == "!kline" and args:
            sym = args[0]
            async with message.channel.typing():
                k = await asyncio.to_thread(self.registry.call, "market_analyze_kline", {"symbol": sym})
            lt, ma, ind, plan, sc = k["latest"], k["moving_averages"], k["indicators"], k["price_plan"], k["score"]
            txt = (
                f"📈 **{k['symbol']} ({k['yahoo_symbol']}) 獨立 K 線分析｜{k['as_of_date']}**\n"
                f"• **收盤**：`{lt['close']:,.2f}`（`{lt['pct_change']:+.2f}%`）｜量比(20MA) `{lt['vol_ratio_ma20']}x`｜技術分 **`{sc['technical_score']}/100`**\n"
                f"• **均線**：{ma['alignment']}（MA5 `{ma['ma5']}` / MA20 `{ma['ma20']}` / MA60 `{ma['ma60']}`）\n"
                f"• **動能**：RSI14 `{ind['rsi14']}`｜KD `({ind['k9']}, {ind['d9']})` {ind['kd_signal']}｜MACD {ind['macd_signal']}\n"
                f"• **型態**：{'、'.join(k['patterns'])}\n"
                f"• **價位框**：拉回低接 `{plan['pullback_entry_zone'][0]}–{plan['pullback_entry_zone'][1]}`｜停損 `{plan['pullback_stop_loss']}`｜突破 `{plan['breakout_trigger']}`｜R:R `{plan['pullback_rr']}x`"
            )
            await self._send_chunks(message.channel, txt)
            return True

        if cmd == "!chips" and args:
            sym = args[0].upper().replace(".TW", "").replace(".TWO", "")
            async with message.channel.typing():
                pkt = await asyncio.to_thread(self.registry.call, "stock_get_full_packet", {"symbol": sym})
            ch = pkt.get("chips_and_tide") or {}
            deep = ch.get("deep_chips") or {}
            lm = deep.get("latest_margin") or {}
            td = deep.get("latest_tdcc") or {}
            lines = [f"🏦 **{pkt['symbol']} {pkt['stock_name']} 深層籌碼快報**"]
            if ch.get("available"):
                lines.append(
                    f"• **近 5 日法人**：外資 `{ch['cum5_foreign_yi']:+.2f}` 億（連 `{ch['foreign_streak']:+d}` 日）｜投信 `{ch['cum5_trust_yi']:+.2f}` 億（連 `{ch['trust_streak']:+d}` 日）"
                )
                if ch.get("themes"):
                    th_str = "、".join(f"{t['name']}({t['tide_label']})" for t in ch["themes"])
                    lines.append(f"• **所屬板塊潮汐**：{th_str}")
            if lm:
                lines.append(
                    f"• **融資／借券（{lm['trade_date']}）**：融資 `{lm['margin_bal_lots']:,d}` 張（日 `{lm['margin_chg_lots']:+,d}` / 5日 `{deep.get('margin_5d_chg_lots', 0):+,d}`）｜使用率 `{lm['margin_usage_pct']:.1f}%`｜借券賣出 `{lm['sbl_short_bal_lots']:,d}` 張（日 `{lm['sbl_short_chg_lots']:+,d}`）"
                )
            if td:
                lines.append(
                    f"• **集保大戶（{td['week_date']}）**：千張大戶 **`{td['whale_1000_pct']:.2f}%`**（{td['whale_1000_holders']}人）｜400張以上 `{td['whale_400_pct']:.2f}%`｜散戶(<50張) `{td['retail_under50_pct']:.2f}%`"
                )
            await self._send_chunks(message.channel, "\n".join(lines))
            return True

        if cmd == "!html" and args:
            sub = args[0].lower()
            if sub in ("flow", "tw_flow", "tide"):
                req = {"report_type": "tw_flow"}
            elif sub in ("macro", "fed", "news"):
                req = {"report_type": "macro"}
            elif sub == "gooaye" or sub.startswith("ep"):
                tgt = args[1] if (sub == "gooaye" and len(args) >= 2) else (sub if sub.startswith("ep") else "latest")
                req = {"report_type": "gooaye", "target": tgt}
            elif sub == "kline" and len(args) >= 2:
                req = {"report_type": "kline", "target": args[1]}
            else:
                # Default: stock decision html, fallback to instant kline html
                req = {"report_type": "stock_decision", "target": args[0]}
            async with message.channel.typing():
                res = await asyncio.to_thread(self.registry.call, "platform_prepare_html_report", req)
                if not res.get("ready") and req["report_type"] == "stock_decision":
                    res = await asyncio.to_thread(
                        self.registry.call,
                        "platform_prepare_html_report",
                        {"report_type": "kline", "target": args[0]},
                    )
            if not res.get("ready"):
                await message.channel.send(f"❌ {res.get('error', '找不到對應 HTML 報告')}")
                return True
            fpath = Path(res["file_path"])
            await self._send_chunks(
                message.channel,
                f"📎 已附上互動 HTML 報告：**`{res['file_name']}`**（{res['size_kb']} KB，下載後手機瀏覽器直接離線開啟）",
                attachments=[fpath],
            )
            return True

        if cmd == "!raw" and len(args) >= 2:
            ep, sec_id = int(args[0]), args[1].upper()
            res = await asyncio.to_thread(self.registry.call, "gooaye_get_section_text", {"episode": ep, "section_id": sec_id})
            if "error" in res:
                await message.channel.send(f"❌ {res['error']}")
                return True
            sec = res["section"]
            header = f"📖 **EP{ep} {sec['section_id']}｜{sec['title']}（{sec['start_paragraph']}–{sec['end_paragraph']}）**\n{res['source_url']}\n\n"
            body = "\n\n".join(f"**[{p['paragraph_id']}]** {p['content']}" for p in res["paragraphs"])
            await self._send_chunks(message.channel, header + body)
            return True

        if cmd == "!watchlist":
            sub = args[0].lower() if args else "list"
            if sub == "add" and len(args) >= 2:
                note = " ".join(args[2:])
                res = self.registry.call("watchlist_manage", {"action": "add", "symbol": args[1], "note": note})
                await message.channel.send(f"⭐ 已加入自選股：`{res['symbol']}` {res['note']}")
            elif sub in ("remove", "del", "rm") and len(args) >= 2:
                res = self.registry.call("watchlist_manage", {"action": "remove", "symbol": args[1]})
                await message.channel.send(f"🗑️ 已移除 `{res['symbol']}`" if res["deleted"] else f"清單中沒有 `{res['symbol']}`")
            else:
                wl = self.registry.call("watchlist_manage", {"action": "list"})["watchlist"]
                if not wl:
                    await message.channel.send("目前自選股清單為空，可用 `!watchlist add 2330 台積電` 新增。")
                else:
                    lines = ["⭐ **個人自選股清單**"] + [f"• `{w['symbol']}` {w['note']}" for w in wl]
                    await self._send_chunks(message.channel, "\n".join(lines))
            return True

        if cmd == "!sync" and args:
            target = args[0].lower()
            extra: dict[str, Any] = {"target": target}
            if target == "stock_decision" and len(args) >= 2:
                extra["symbol"] = args[1]
            elif target == "gooaye" and len(args) >= 2 and args[1].isdigit():
                extra["episode"] = int(args[1])
            await message.channel.send(f"⏳ 開始背景執行資料同步 `{target}`，完成後會通知你...")
            res = await asyncio.to_thread(self.registry.call, "platform_trigger_sync", extra)
            if res.get("returncode") == 0:
                await self._send_chunks(message.channel, f"✅ `{target}` 同步完成！\n```\n{res.get('stdout_tail', '')[-900:]}\n```")
            else:
                await self._send_chunks(message.channel, f"❌ `{target}` 失敗：\n```\n{res.get('stderr_tail', '')}\n```")
            return True

        return False

    # ------------------------------------------------------------------
    # Discord Event Handlers
    # ------------------------------------------------------------------
    def _wire_events(self) -> None:
        @self.client.event
        async def on_ready() -> None:
            print(f"[DISCORD READY] Logged in as {self.client.user} (ID: {self.client.user.id})")
            print(f"                AGY workspace   : {self.agy_workspace}")
            print(
                f"                Model policy    : text={self.model_policy.text_model} | "
                f"chat={self.model_policy.chat_model} | decision={self.model_policy.decision_model} | "
                f"claude={self.model_policy.claude_model}"
            )
            print(f"                Allowed users   : {self.allowed_users or 'ALL (warning: set DISCORD_ALLOWED_USER_IDS!)'}")
            print(f"                Allowed channels: {self.allowed_channels or 'ALL'}")

        @self.client.event
        async def on_message(message: discord.Message) -> None:
            if not self._is_authorized(message):
                return

            content = message.content.strip()
            if not content:
                return

            # Optional mention requirement (except fast ! commands)
            is_fast_prefix = content.startswith("!") or content.startswith("/help")
            if self.require_mention and not is_fast_prefix:
                if self.client.user not in message.mentions:
                    return
                content = content.replace(f"<@{self.client.user.id}>", "").replace(f"<@!{self.client.user.id}>", "").strip()
                if not content:
                    return

            # Try 0-token fast-path command first
            try:
                if await self._handle_fast_command(message, content):
                    return
            except Exception as exc:
                await message.channel.send(f"❌ 指令執行錯誤：{exc}")
                return

            # Natural Language Mode -> Route into persistent per-channel `agy.exe` Session with Tiered Model Routing!
            channel_key = f"discord:{message.channel.id}"
            lock = self._channel_locks[channel_key]

            # Check one-shot tier prefixes (!deep / !fast / !claude)
            forced_tier: str | None = None
            lower_content = content.lower()
            if lower_content.startswith("!deep ") and len(content) > 6:
                forced_tier = "deep"
                content = content[6:].strip()
            elif lower_content.startswith("!fast ") and len(content) > 6:
                forced_tier = "fast"
                content = content[6:].strip()
            elif lower_content.startswith("!claude ") and len(content) > 8:
                forced_tier = "claude"
                content = content[8:].strip()

            policy = self.policy_manager.current()
            self.model_policy = policy
            ch_mode = forced_tier or self._channel_mode.get(channel_key, "auto")
            if ch_mode == "fast":
                task_cfg = policy.resolve_task("discord.fast")
                tier_label = "極速省流"
            elif ch_mode == "deep":
                task_cfg = policy.resolve_task("discord.deep")
                tier_label = "深度決策"
            elif ch_mode == "claude":
                task_cfg = policy.resolve_task("discord.claude")
                tier_label = "Claude獨立池"
            else:
                if policy.should_escalate_to_decision(content):
                    task_cfg = policy.resolve_task("discord.deep")
                    tier_label = "自動升級·決策"
                else:
                    task_cfg = policy.resolve_task("discord.chat")
                    tier_label = "日常省流"
            turn_model = task_cfg.model
            turn_effort = task_cfg.effort

            async with lock:
                show_trace = self._channel_trace_override.get(channel_key, self.default_show_trace)
                tracker = _LiveTraceTracker(model_name=turn_model, tier_label=tier_label)
                status_msg: discord.Message | None = None
                update_event = asyncio.Event()
                updater_done = False
                loop = asyncio.get_running_loop()

                async def _live_embed_updater() -> None:
                    nonlocal status_msg
                    while not updater_done:
                        try:
                            await asyncio.wait_for(update_event.wait(), timeout=2.5)
                        except asyncio.TimeoutError:
                            pass
                        update_event.clear()
                        if updater_done or status_msg is None:
                            break
                        try:
                            await status_msg.edit(embed=tracker.build_embed())
                        except Exception:
                            pass
                        # Throttle Discord message edits (~1.3s) to avoid rate limits
                        await asyncio.sleep(1.3)

                def _on_stream_event(evt: dict[str, Any]) -> None:
                    changed = tracker.ingest(evt)
                    if changed and show_trace:
                        loop.call_soon_threadsafe(update_event.set)

                updater_task: asyncio.Task[None] | None = None
                try:
                    async with message.channel.typing():
                        # 1) Snapshot quota BEFORE turn & run Quota Guard on the exact bucket
                        before_snap = await asyncio.to_thread(
                            self.runner.get_bucket_snapshot,
                            model_name=turn_model,
                        )
                        ok, quota_msg = self.runner.check_quota_from_snapshot(
                            before_snap,
                            min_five_hour_pct=self.min_five_hour_pct,
                            min_weekly_pct=5,
                        )
                        if not ok:
                            await message.channel.send(
                                f"⚠️ 觸發配額保護（Quota Guard）：{quota_msg}。\n"
                                "你可以用 `!claude <問題>` 切到獨立的 Claude 額度池，或先用 `!flow`、`!kline`、`!chips`、`!html` 等 0 Token 指令。"
                            )
                            return

                        if show_trace:
                            status_msg = await message.channel.send(embed=tracker.build_embed())
                            updater_task = asyncio.create_task(_live_embed_updater())

                        existing = self.registry.platform_store.get_session(channel_key)
                        conv_id = existing["conversation_id"] if existing else None
                        prompt = content if conv_id else self._build_assistant_bootstrap_prompt(content)

                        try:
                            result = await asyncio.to_thread(
                                self.runner.run_turn_stream,
                                prompt,
                                on_event=_on_stream_event,
                                conversation_id=conv_id,
                                model=turn_model,
                                effort=turn_effort,
                                timeout_seconds=240,
                                cwd=self.agy_workspace,
                            )
                        except RuntimeError as exc:
                            err_lower = str(exc).lower()
                            if conv_id and "conversation" in err_lower and "not found" in err_lower:
                                self.registry.platform_store.clear_session(channel_key)
                                fresh_prompt = self._build_assistant_bootstrap_prompt(content)
                                result = await asyncio.to_thread(
                                    self.runner.run_turn_stream,
                                    fresh_prompt,
                                    on_event=_on_stream_event,
                                    conversation_id=None,
                                    model=turn_model,
                                    effort=turn_effort,
                                    timeout_seconds=240,
                                    cwd=self.agy_workspace,
                                )
                            else:
                                raise
                        self.registry.platform_store.upsert_session(channel_key, result.conversation_id)

                        # 2) Snapshot quota AFTER turn & compute exact per-question consumption
                        try:
                            after_snap = await asyncio.to_thread(
                                self.runner.get_bucket_snapshot,
                                model_name=turn_model,
                            )
                            quota_diff = self.runner.compute_quota_diff(before_snap, after_snap)
                        except Exception:
                            quota_diff = self.runner.compute_quota_diff(before_snap, None)

                        tw_today = datetime.now(TZ_TW).strftime("%Y-%m-%d")
                        try:
                            self.registry.platform_store.record_usage(
                                tw_date=tw_today,
                                channel_key=channel_key,
                                model_name=turn_model,
                                tier_label=tier_label,
                                quota_group=str((quota_diff or before_snap).get("model_group") or "Gemini Models"),
                                duration_seconds=result.duration_seconds,
                                usage=result.usage,
                                quota_diff=quota_diff,
                                question_preview=content,
                            )
                            daily_summary = self.registry.platform_store.get_daily_usage_summary(tw_today)
                        except Exception:
                            daily_summary = None

                    updater_done = True
                    update_event.set()
                    if updater_task is not None:
                        await updater_task
                    if status_msg is not None:
                        try:
                            await status_msg.edit(embed=tracker.build_embed(final_result=result))
                        except Exception:
                            pass

                    clean_text, attachments = self._extract_safe_attachments(result.response_text)
                    receipt = _format_usage_receipt(
                        model_name=turn_model,
                        tier_label=tier_label,
                        duration_seconds=result.duration_seconds,
                        usage=result.usage,
                        quota_diff=quota_diff,
                        daily_summary=daily_summary,
                    )
                    final_message = f"{clean_text}\n\n{receipt}" if clean_text else receipt
                    await self._send_chunks(message.channel, final_message, attachments=attachments)
                except Exception as exc:
                    updater_done = True
                    update_event.set()
                    if updater_task is not None:
                        await updater_task
                    if status_msg is not None:
                        try:
                            await status_msg.edit(embed=tracker.build_embed(error_text=str(exc)))
                        except Exception:
                            pass
                    await message.channel.send(f"❌ AGY 助理處理失敗：{exc}\n（若為舊 Session 失效，請先輸入 `!reset` 再重試）")

    async def start(self) -> None:
        if not self.token:
            raise RuntimeError("Missing DISCORD_BOT_TOKEN in .env! Please copy .env.example to .env and set your Bot Token.")
        await self.client.start(self.token)

    async def stop(self) -> None:
        await self.client.close()

    async def send(self, message: OutboundMessage) -> None:
        ch = self.client.get_channel(int(message.target_id))
        if ch is None:
            ch = await self.client.fetch_channel(int(message.target_id))
        await self._send_chunks(ch, message.markdown_body)
