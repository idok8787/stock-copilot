"""Manage Stock Platform background services (start / stop / restart / status)."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS_DIR = ROOT / "logs"
STATE_FILE = LOGS_DIR / "services_state.json"
STOP_FILE = LOGS_DIR / ".stop_requested"
VBS_LAUNCHER = ROOT / "scripts" / "start_stock_platform.vbs"


def _is_pid_running(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill_pid(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/F", "/T"],
            capture_output=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def _load_state() -> dict | None:
    if not STATE_FILE.exists():
        return None
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def cmd_status() -> int:
    print("=== Stock Platform Background Services ===")
    state = _load_state()
    if state:
        sup_pid = state.get("supervisor_pid")
        sup_alive = _is_pid_running(sup_pid)
        print(f"Supervisor : {'RUNNING' if sup_alive else 'STOPPED'} (PID {sup_pid})")
        print(f"Updated At : {state.get('updated_at')}")
        for svc in state.get("services", []):
            pid = svc.get("pid")
            alive = _is_pid_running(pid)
            status = (
                f"RUNNING (PID {pid}, restarts={svc.get('restart_count', 0)})"
                if alive
                else f"STOPPED ({svc.get('status')})"
            )
            print(f"{svc.get('name', '?'):<10} : {status}")
    else:
        print("Supervisor : NOT STARTED (no services_state.json)")

    try:
        with urllib.request.urlopen("http://127.0.0.1:8787/health", timeout=3) as resp:
            print(f"Dashboard  : HTTP {resp.status} -> http://127.0.0.1:8787/")
    except Exception:
        print("Dashboard  : UNREACHABLE (http://127.0.0.1:8787/health)")

    for log_name in ("supervisor.log", "dashboard.log", "discord_bot.log"):
        p = LOGS_DIR / log_name
        if p.exists():
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            print(f"\n--- {log_name} (last 5 lines) ---")
            for line in lines[-5:]:
                print(line)
    return 0


def cmd_stop() -> int:
    state = _load_state()
    if not state:
        print("[INFO] No services_state.json found. Services may not be running.")
        return 0

    sup_pid = state.get("supervisor_pid")
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    STOP_FILE.write_text("stop", encoding="utf-8")
    print(f"[STOP] Sent graceful stop signal to supervisor (PID {sup_pid})...")

    deadline = time.time() + 8.0
    while time.time() < deadline and _is_pid_running(sup_pid):
        time.sleep(0.4)

    pids = []
    if sup_pid:
        pids.append(int(sup_pid))
    for svc in state.get("services", []):
        if svc.get("pid"):
            pids.append(int(svc["pid"]))

    for pid in sorted(set(pids)):
        if _is_pid_running(pid):
            print(f"[WARN] Force stopping remaining PID {pid}...")
            _kill_pid(pid)

    if STOP_FILE.exists():
        try:
            STOP_FILE.unlink()
        except OSError:
            pass

    print("[OK] Stock Platform background services stopped.")
    return 0


def cmd_start() -> int:
    if not VBS_LAUNCHER.exists():
        print(f"[ERROR] Missing launcher: {VBS_LAUNCHER}")
        return 1
    subprocess.Popen(
        ["wscript.exe", str(VBS_LAUNCHER)],
        cwd=str(ROOT),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    print("[START] Launched start_stock_platform.vbs in background. Waiting 4s...")
    time.sleep(4.0)
    return cmd_status()


def cmd_restart() -> int:
    cmd_stop()
    time.sleep(1.0)
    return cmd_start()


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage Stock Platform background services.")
    parser.add_argument("action", choices=["start", "stop", "restart", "status"])
    args = parser.parse_args()

    handlers = {
        "start": cmd_start,
        "stop": cmd_stop,
        "restart": cmd_restart,
        "status": cmd_status,
    }
    sys.exit(handlers[args.action]())


if __name__ == "__main__":
    main()
