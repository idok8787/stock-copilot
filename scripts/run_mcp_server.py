"""Entrypoint for the Stock Platform stdio MCP server (used by `agy mcp add stock-platform ...`)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.channels.mcp_server import run_stdio_server  # noqa: E402


if __name__ == "__main__":
    run_stdio_server(ROOT)
