"""Background supervisor for Stock Platform services (Dashboard Server + Discord Bot).

Designed to be launched hidden via `pythonw.exe` from Windows Startup (`.vbs`):
- Single-instance protection using a Windows Named Mutex (immune to stale PID files).
- Auto-restarts crashed services with capped exponential backoff (handles delayed Wi-Fi on boot).
- Writes UTF-8 rotating logs to `logs/supervisor.log`, `logs/dashboard.log`, `logs/discord_bot.log`.
- Tracks live PIDs and status in `logs/services_state.json`.
- Supports graceful shutdown via `logs/.stop_requested` or SIGTERM/SIGINT.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LOGS_DIR = ROOT / "logs"
STATE_FILE = LOGS_DIR / "services_state.json"
STOP_FILE = LOGS_DIR / ".stop_requested"
MUTEX_NAME = "Local\\StockPlatformServicesSupervisorMutex_v1"
MAX_LOG_BYTES = 5 * 1024 * 1024  # 5 MB per service log


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _rotate_if_large(path: Path) -> None:
    try:
        if path.exists() and path.stat().st_size > MAX_LOG_BYTES:
            backup = path.with_suffix(path.suffix + ".1")
            if backup.exists():
                backup.unlink()
            path.rename(backup)
    except OSError:
        pass


class _SupervisorLogger:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _rotate_if_large(self.path)

    def log(self, message: str) -> None:
        line = f"[{_now_str()}] {message}\n"
        try:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError:
            pass


def _acquire_single_instance_mutex() -> int | None:
    """Return Windows mutex handle if acquired, or None if another instance is already running."""
    if os.name != "nt":
        return 1
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return None
    err = kernel32.GetLastError()
    ERROR_ALREADY_EXISTS = 183
    if err == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return int(handle)


def _resolve_console_python() -> str:
    """Resolve `python.exe` sibling to current `pythonw.exe` for child processes (hidden via CREATE_NO_WINDOW)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        cand = exe.with_name("python.exe")
        if cand.exists():
            return str(cand)
    return str(exe)


@dataclass
class ManagedService:
    name: str
    args: list[str]
    log_path: Path
    proc: subprocess.Popen[bytes] | None = None
    log_handle: Any = None
    started_at: float | None = None
    restart_count: int = 0
    backoff_seconds: float = 5.0
    next_start_at: float = 0.0
    last_exit_code: int | None = None
    status: str = "pending"

    def start(self, python_exe: str, env: dict[str, str], logger: _SupervisorLogger) -> None:
        self.close_log()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        _rotate_if_large(self.log_path)
        self.log_handle = self.log_path.open("a", encoding="utf-8", errors="replace")
        self.log_handle.write(f"\n=== [{_now_str()}] Starting {self.name} ===\n")
        self.log_handle.flush()

        cmd = [python_exe, *self.args]
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=self.log_handle,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.started_at = time.time()
        self.status = "running"
        logger.log(f"Started {self.name} (pid={self.proc.pid}): {' '.join(cmd)}")

    def poll(self) -> int | None:
        if self.proc is None:
            return None
        return self.proc.poll()

    def stop(self, logger: _SupervisorLogger, timeout: float = 6.0) -> None:
        if self.proc is not None and self.proc.poll() is None:
            pid = self.proc.pid
            logger.log(f"Stopping {self.name} (pid={pid})...")
            try:
                self.proc.terminate()
                self.proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                logger.log(f"Force killing {self.name} (pid={pid}) after timeout.")
                self.proc.kill()
                try:
                    self.proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    pass
            except OSError as exc:
                logger.log(f"Error stopping {self.name}: {exc}")
        self.status = "stopped"
        self.proc = None
        self.close_log()

    def close_log(self) -> None:
        if self.log_handle is not None:
            try:
                self.log_handle.flush()
                self.log_handle.close()
            except OSError:
                pass
            self.log_handle = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "pid": self.proc.pid if self.proc and self.proc.poll() is None else None,
            "status": self.status,
            "started_at": datetime.fromtimestamp(self.started_at).strftime("%Y-%m-%d %H:%M:%S")
            if self.started_at
            else None,
            "restart_count": self.restart_count,
            "last_exit_code": self.last_exit_code,
            "log_path": str(self.log_path),
        }


def _write_state(services: list[ManagedService], status: str = "running") -> None:
    payload = {
        "supervisor_pid": os.getpid(),
        "status": status,
        "updated_at": _now_str(),
        "root": str(ROOT),
        "dashboard_url": "http://127.0.0.1:8787/",
        "services": [s.to_dict() for s in services],
    }
    tmp = STATE_FILE.with_suffix(".json.tmp")
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(STATE_FILE)
    except OSError:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Supervise Stock Platform Dashboard + Discord Bot in background.")
    parser.add_argument("--delay", type=float, default=0.0, help="Initial startup delay in seconds (e.g. 8 on boot).")
    parser.add_argument("--dashboard-port", type=int, default=8787, help="Dashboard HTTP port (default 8787).")
    parser.add_argument("--no-discord", action="store_true", help="Skip Discord Bot (debug/dashboard-only mode).")
    args = parser.parse_args()

    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    logger = _SupervisorLogger(LOGS_DIR / "supervisor.log")

    mutex_handle = _acquire_single_instance_mutex()
    if mutex_handle is None:
        logger.log("Another StockPlatform supervisor instance is already running. Exiting cleanly.")
        return

    # Clear any stale stop sentinel left from a previous shutdown
    if STOP_FILE.exists():
        try:
            STOP_FILE.unlink()
        except OSError:
            pass

    stop_requested = False

    def _handle_signal(signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        logger.log(f"Received signal {signum}; shutting down services...")
        stop_requested = True

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.log(f"Supervisor started (pid={os.getpid()}, delay={args.delay}s, root={ROOT})")

    if args.delay > 0:
        logger.log(f"Waiting {args.delay:.1f}s for system/network startup...")
        deadline = time.time() + args.delay
        while time.time() < deadline and not stop_requested and not STOP_FILE.exists():
            time.sleep(0.5)

    python_exe = _resolve_console_python()
    child_env = os.environ.copy()
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["PYTHONUNBUFFERED"] = "1"

    services: list[ManagedService] = [
        ManagedService(
            name="dashboard",
            args=[str(ROOT / "scripts" / "run_dashboard.py"), "--host", "127.0.0.1", "--port", str(args.dashboard_port)],
            log_path=LOGS_DIR / "dashboard.log",
        )
    ]
    if not args.no_discord:
        services.append(
            ManagedService(
                name="discord_bot",
                args=[str(ROOT / "scripts" / "run_discord_bot.py")],
                log_path=LOGS_DIR / "discord_bot.log",
            )
        )

    try:
        while not stop_requested and not STOP_FILE.exists():
            now = time.time()
            state_dirty = False

            for svc in services:
                if svc.proc is None:
                    if now >= svc.next_start_at:
                        try:
                            svc.start(python_exe, child_env, logger)
                        except Exception as exc:
                            svc.status = f"error: {exc}"
                            svc.restart_count += 1
                            svc.next_start_at = now + svc.backoff_seconds
                            svc.backoff_seconds = min(svc.backoff_seconds * 2.0, 60.0)
                            logger.log(f"Failed to start {svc.name}: {exc}; retry in {svc.backoff_seconds:.0f}s")
                        state_dirty = True
                else:
                    rc = svc.poll()
                    if rc is not None:
                        uptime = (now - svc.started_at) if svc.started_at else 0.0
                        svc.last_exit_code = rc
                        svc.proc = None
                        svc.close_log()
                        if uptime >= 120.0:
                            svc.backoff_seconds = 5.0
                        wait = svc.backoff_seconds
                        svc.backoff_seconds = min(svc.backoff_seconds * 2.0, 60.0)
                        svc.restart_count += 1
                        svc.next_start_at = now + wait
                        svc.status = f"restarting_in_{int(wait)}s"
                        logger.log(
                            f"Service {svc.name} exited with code {rc} after {uptime:.1f}s "
                            f"(restarts={svc.restart_count}). Restarting in {wait:.0f}s."
                        )
                        state_dirty = True

            if state_dirty or not STATE_FILE.exists():
                _write_state(services, status="running")

            time.sleep(2.0)

    finally:
        logger.log("Shutting down all managed services...")
        for svc in services:
            svc.stop(logger)
        _write_state(services, status="stopped")
        if STOP_FILE.exists():
            try:
                STOP_FILE.unlink()
            except OSError:
                pass
        if os.name == "nt" and mutex_handle:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(mutex_handle))
        logger.log("Supervisor exited cleanly.")


if __name__ == "__main__":
    main()
