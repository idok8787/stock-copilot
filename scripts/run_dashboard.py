"""Launch the local one-click Stock Platform HTML Overview Dashboard Server (default: http://127.0.0.1:8787)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.channels.dashboard_server import run_dashboard_server  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Run local Stock Platform Overview Dashboard Server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (use 127.0.0.1 for local/Cloudflare Tunnel).")
    parser.add_argument("--port", type=int, default=8787, help="Port (default: 8787).")
    args = parser.parse_args()
    run_dashboard_server(ROOT, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
