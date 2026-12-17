"""AgentRunner abstraction and local `agy.exe` headless CLI runner (Approach B).

Uses the host's existing `agy` login & quota via:
  agy --print <prompt> --output-format json [--json-schema <file>] [--resume <conversation_id>]
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


from stock_platform.agents.model_policy import infer_quota_group


@dataclass(slots=True)
class QuotaEntry:
    model_group: str
    window_type: str
    remaining_pct: int
    reset_at_utc: str | None = None


@dataclass(slots=True)
class AgentTurnResult:
    conversation_id: str
    status: str
    response_text: str
    parsed_json: dict[str, Any] | None = None
    duration_seconds: float = 0.0
    num_turns: int = 1
    usage: dict[str, Any] = field(default_factory=dict)
    steps: list[dict[str, Any]] = field(default_factory=list)


class AgentRunner(ABC):
    """Abstract interface so we can swap between AgyCliRunner (Approach B) and AgySdkRunner (Approach A)."""

    @abstractmethod
    def run_turn(
        self,
        prompt: str,
        *,
        conversation_id: str | None = None,
        json_schema_path: Path | None = None,
        settings_path: Path | None = None,
        effort: str | None = None,
        model: str | None = None,
        timeout_seconds: int = 300,
        cwd: Path | None = None,
    ) -> AgentTurnResult: ...


def _resolve_agy_binary() -> str:
    env_bin = os.environ.get("AGY_BIN")
    if env_bin and Path(env_bin).exists():
        return env_bin
    found = shutil.which("agy")
    if found:
        return found
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidate = Path(local_app_data) / "agy" / "bin" / "agy.exe"
        if candidate.exists():
            return str(candidate)
    raise FileNotFoundError(
        "Could not locate `agy` CLI binary. Ensure Antigravity CLI is installed or set AGY_BIN."
    )


def _extract_json_envelope(stdout: str) -> dict[str, Any]:
    """Extract the final JSON envelope printed by `agy --output-format json`."""
    text = stdout.strip()
    if not text:
        raise RuntimeError("Empty stdout from `agy --print`.")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Fallback: scan lines from the bottom for a JSON object containing conversation_id/response
    for line in reversed(text.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                obj = json.loads(s)
                if isinstance(obj, dict) and ("response" in obj or "conversation_id" in obj):
                    return obj
            except json.JSONDecodeError:
                continue
    raise RuntimeError(f"Failed to parse JSON envelope from agy stdout:\n{text[:1000]}")


def _extract_inner_json(response_text: str) -> dict[str, Any]:
    """Parse structured JSON from model response, stripping optional markdown fences."""
    cleaned = response_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    else:
        first_brace = cleaned.find("{")
        last_brace = cleaned.rfind("}")
        if first_brace != -1 and last_brace > first_brace:
            cleaned = cleaned[first_brace : last_brace + 1]
    return json.loads(cleaned)


class AgyCliRunner(AgentRunner):
    """Runs single- or multi-turn agent sessions via host `agy --print --output-format json`."""

    def __init__(
        self,
        agy_bin: str | None = None,
        default_cwd: Path | None = None,
        default_effort: str = "medium",
        default_model: str | None = None,
        default_settings_path: Path | None = None,
        disable_slash_commands: bool = True,
    ) -> None:
        self.agy_bin = agy_bin or _resolve_agy_binary()
        self.default_cwd = default_cwd
        self.default_effort = default_effort
        self.default_model = default_model
        self.default_settings_path = default_settings_path
        self.disable_slash_commands = disable_slash_commands

    def get_usage(self, timeout_seconds: int = 30) -> list[QuotaEntry]:
        """Query remaining account quota via `agy usage`."""
        proc = subprocess.run(
            [self.agy_bin, "usage"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            raise RuntimeError(f"`agy usage` exited with code {proc.returncode}:\n{proc.stderr[:1000]}")
        entries: list[QuotaEntry] = []
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            parts = [p.strip() for p in line.split("\t")]
            if len(parts) < 3:
                continue
            pct_str = parts[2].rstrip("%")
            if not pct_str.isdigit():
                continue
            reset = parts[3] if len(parts) >= 4 and parts[3] else None
            entries.append(QuotaEntry(parts[0], parts[1], int(pct_str), reset))
        return entries

    def get_bucket_snapshot(
        self,
        *,
        model_group: str | None = None,
        model_name: str | None = None,
        timeout_seconds: int = 30,
    ) -> dict[str, Any]:
        """Return current 5-hour and weekly remaining percentages for a model's quota bucket."""
        group = model_group or infer_quota_group(model_name or self.default_model)
        entries = self.get_usage(timeout_seconds=timeout_seconds)
        snap: dict[str, Any] = {
            "model_group": group,
            "five_hour_pct": None,
            "five_hour_reset": None,
            "weekly_pct": None,
            "weekly_reset": None,
        }
        for e in entries:
            if e.model_group != group:
                continue
            if "Five Hour" in e.window_type:
                snap["five_hour_pct"] = e.remaining_pct
                snap["five_hour_reset"] = e.reset_at_utc
            elif "Weekly" in e.window_type:
                snap["weekly_pct"] = e.remaining_pct
                snap["weekly_reset"] = e.reset_at_utc
        return snap

    @staticmethod
    def check_quota_from_snapshot(
        snap: dict[str, Any],
        *,
        min_five_hour_pct: int = 20,
        min_weekly_pct: int = 10,
    ) -> tuple[bool, str]:
        group = str(snap.get("model_group") or "Gemini Models")
        five_h = snap.get("five_hour_pct")
        weekly = snap.get("weekly_pct")
        if five_h is not None and five_h < min_five_hour_pct:
            return False, f"{group} 5 小時額度僅剩 {five_h}% (重置: {snap.get('five_hour_reset')})"
        if weekly is not None and weekly < min_weekly_pct:
            return False, f"{group} 每週額度僅剩 {weekly}% (重置: {snap.get('weekly_reset')})"
        return True, "OK"

    @staticmethod
    def compute_quota_diff(before: dict[str, Any] | None, after: dict[str, Any] | None) -> dict[str, Any]:
        """Compute per-turn percentage consumption between before/after `agy usage` snapshots."""
        group = (after or before or {}).get("model_group") or "Gemini Models"
        b5 = (before or {}).get("five_hour_pct")
        a5 = (after or {}).get("five_hour_pct")
        bw = (before or {}).get("weekly_pct")
        aw = (after or {}).get("weekly_pct")

        def _delta(b: int | None, a: int | None) -> tuple[int | None, bool]:
            if b is None or a is None:
                return None, False
            if a > b:
                return None, True  # quota window reset mid-turn
            return b - a, False

        d5, r5 = _delta(b5, a5)
        dw, rw = _delta(bw, aw)
        return {
            "model_group": group,
            "five_hour_before": b5,
            "five_hour_after": a5,
            "five_hour_used": d5,
            "five_hour_reset_detected": r5,
            "five_hour_reset": (after or before or {}).get("five_hour_reset"),
            "weekly_before": bw,
            "weekly_after": aw,
            "weekly_used": dw,
            "weekly_reset_detected": rw,
            "weekly_reset": (after or before or {}).get("weekly_reset"),
        }

    def check_quota(
        self,
        *,
        model_group: str | None = None,
        model_name: str | None = None,
        min_five_hour_pct: int = 20,
        min_weekly_pct: int = 10,
    ) -> tuple[bool, str]:
        snap = self.get_bucket_snapshot(model_group=model_group, model_name=model_name)
        return self.check_quota_from_snapshot(
            snap,
            min_five_hour_pct=min_five_hour_pct,
            min_weekly_pct=min_weekly_pct,
        )

    def _build_print_cmd(
        self,
        prompt: str,
        *,
        output_format: str = "json",
        conversation_id: str | None = None,
        json_schema_path: Path | None = None,
        settings_path: Path | None = None,
        effort: str | None = None,
        model: str | None = None,
        timeout_seconds: int = 300,
    ) -> list[str]:
        cmd: list[str] = [
            self.agy_bin,
            "--print",
            prompt,
            "--output-format",
            output_format,
            "--print-timeout",
            f"{timeout_seconds}s",
        ]
        if self.disable_slash_commands:
            cmd.append("--disable-slash-commands")

        chosen_model = model or self.default_model
        if chosen_model:
            cmd.extend(["--model", chosen_model])

        # Only pass --effort if the model ID doesn't already encode a thinking tier suffix
        chosen_effort = effort or self.default_effort
        has_inline_tier = bool(
            chosen_model and chosen_model.lower().endswith(("-low", "-medium", "-high", "-xhigh"))
        )
        if chosen_effort and not has_inline_tier:
            cmd.extend(["--effort", chosen_effort])

        if conversation_id:
            cmd.extend(["--resume", conversation_id])

        if json_schema_path:
            cmd.extend(["--json-schema", str(json_schema_path.resolve())])

        chosen_settings = settings_path or self.default_settings_path
        if chosen_settings and chosen_settings.exists():
            cmd.extend(["--settings", str(chosen_settings.resolve())])
        return cmd

    def run_turn(
        self,
        prompt: str,
        *,
        conversation_id: str | None = None,
        json_schema_path: Path | None = None,
        settings_path: Path | None = None,
        effort: str | None = None,
        model: str | None = None,
        timeout_seconds: int = 300,
        cwd: Path | None = None,
    ) -> AgentTurnResult:
        cmd = self._build_print_cmd(
            prompt,
            output_format="json",
            conversation_id=conversation_id,
            json_schema_path=json_schema_path,
            settings_path=settings_path,
            effort=effort,
            model=model,
            timeout_seconds=timeout_seconds,
        )

        work_dir = str((cwd or self.default_cwd or Path.cwd()).resolve())
        proc = subprocess.run(
            cmd,
            cwd=work_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds + 30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        if proc.returncode != 0:
            raise RuntimeError(
                f"`agy` exited with code {proc.returncode}.\n"
                f"STDERR:\n{proc.stderr[:1500]}\nSTDOUT:\n{proc.stdout[:1000]}"
            )

        envelope = _extract_json_envelope(proc.stdout)
        status = str(envelope.get("status", "UNKNOWN"))
        response_text = str(envelope.get("response", ""))
        conv_id = str(envelope.get("conversation_id", conversation_id or ""))

        if status != "SUCCESS":
            raise RuntimeError(f"`agy` turn returned non-SUCCESS status={status}: {envelope}")

        parsed: dict[str, Any] | None = None
        if json_schema_path is not None:
            parsed = _extract_inner_json(response_text)

        return AgentTurnResult(
            conversation_id=conv_id,
            status=status,
            response_text=response_text,
            parsed_json=parsed,
            duration_seconds=float(envelope.get("duration_seconds", 0.0)),
            num_turns=int(envelope.get("num_turns", 1)),
            usage=dict(envelope.get("usage") or {}),
        )

    def run_turn_stream(
        self,
        prompt: str,
        *,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        conversation_id: str | None = None,
        json_schema_path: Path | None = None,
        settings_path: Path | None = None,
        effort: str | None = None,
        model: str | None = None,
        timeout_seconds: int = 300,
        cwd: Path | None = None,
    ) -> AgentTurnResult:
        """Stream live NDJSON step events (`--output-format stream-json`) while running a turn."""
        cmd = self._build_print_cmd(
            prompt,
            output_format="stream-json",
            conversation_id=conversation_id,
            json_schema_path=json_schema_path,
            settings_path=settings_path,
            effort=effort,
            model=model,
            timeout_seconds=timeout_seconds,
        )
        work_dir = str((cwd or self.default_cwd or Path.cwd()).resolve())
        proc = subprocess.Popen(
            cmd,
            cwd=work_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        stderr_chunks: list[str] = []

        def _drain_stderr() -> None:
            if proc.stderr is None:
                return
            try:
                for line in proc.stderr:
                    stderr_chunks.append(line)
            except OSError:
                pass

        stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_thread.start()

        timed_out = False

        def _kill_on_timeout() -> None:
            nonlocal timed_out
            if proc.poll() is None:
                timed_out = True
                try:
                    proc.kill()
                except OSError:
                    pass

        timer = threading.Timer(timeout_seconds + 30, _kill_on_timeout)
        timer.daemon = True
        timer.start()

        steps: list[dict[str, Any]] = []
        result_envelope: dict[str, Any] | None = None
        conv_id = conversation_id or ""
        raw_tail: list[str] = []

        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                s = line.strip()
                if not s:
                    continue
                raw_tail.append(s)
                if len(raw_tail) > 20:
                    raw_tail.pop(0)
                try:
                    evt = json.loads(s)
                except json.JSONDecodeError:
                    continue
                if not isinstance(evt, dict):
                    continue

                etype = evt.get("event")
                if etype == "init":
                    conv_id = str(evt.get("conversation_id") or conv_id)
                elif etype == "step_update":
                    upd = evt.get("step_update") or {}
                    if upd.get("conversation_id"):
                        conv_id = str(upd["conversation_id"])
                    steps.append(upd)
                elif etype == "result":
                    result_envelope = evt.get("result") or {}
                    if result_envelope.get("conversation_id"):
                        conv_id = str(result_envelope["conversation_id"])

                if on_event is not None:
                    try:
                        on_event(evt)
                    except Exception:
                        pass
            proc.wait(timeout=15)
        finally:
            timer.cancel()
            stderr_thread.join(timeout=2)

        if timed_out:
            raise TimeoutError(f"`agy` stream turn exceeded timeout ({timeout_seconds}s).")

        stderr_text = "".join(stderr_chunks)
        if proc.returncode != 0:
            raise RuntimeError(
                f"`agy` exited with code {proc.returncode}.\n"
                f"STDERR:\n{stderr_text[:1500]}\nSTDOUT:\n{' '.join(raw_tail)[-1000:]}"
            )

        if not result_envelope:
            raise RuntimeError(f"Missing final `result` event in `agy --output-format stream-json` output.")

        status = str(result_envelope.get("status", "UNKNOWN"))
        response_text = str(result_envelope.get("response", ""))
        conv_id = str(result_envelope.get("conversation_id", conv_id))

        if status != "SUCCESS":
            raise RuntimeError(f"`agy` turn returned non-SUCCESS status={status}: {result_envelope}")

        parsed: dict[str, Any] | None = None
        if json_schema_path is not None:
            parsed = _extract_inner_json(response_text)

        return AgentTurnResult(
            conversation_id=conv_id,
            status=status,
            response_text=response_text,
            parsed_json=parsed,
            duration_seconds=float(result_envelope.get("duration_seconds", 0.0)),
            num_turns=int(result_envelope.get("num_turns", 1)),
            usage=dict(result_envelope.get("usage") or {}),
            steps=steps,
        )
