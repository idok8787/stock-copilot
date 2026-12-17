"""Zero-dependency JSON-RPC 2.0 stdio MCP Server backed by CapabilityRegistry.

Register with `agy.exe` so AGY can call all Stock Platform tools natively:
  agy mcp add stock-platform <python.exe> <repo>/scripts/run_mcp_server.py
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path
from typing import Any

from stock_platform.core.capabilities import CapabilityRegistry


PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "stock-platform", "version": "0.4.0"}


class StdioMcpServer:
    def __init__(self, registry: CapabilityRegistry) -> None:
        self.registry = registry

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        method = req.get("method", "")
        req_id = req.get("id")
        params = req.get("params") or {}

        # Notifications have no id and require no response
        if req_id is None:
            return None

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.registry.list_specs()}
            elif method == "tools/call":
                tool_name = str(params.get("name", ""))
                tool_args = params.get("arguments") or {}
                output = self.registry.call(tool_name, tool_args)
                result = {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(output, ensure_ascii=False, indent=2),
                        }
                    ],
                    "isError": False,
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }

            return {"jsonrpc": "2.0", "id": req_id, "result": result}

        except Exception as exc:
            sys.stderr.write(f"[MCP ERROR] {method}: {exc}\n{traceback.format_exc()}\n")
            sys.stderr.flush()
            if method == "tools/call":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Tool execution error: {exc}"}],
                        "isError": True,
                    },
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": str(exc)},
            }

    def serve_forever(self) -> None:
        # Ensure UTF-8 stdio on Windows
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
                sys.stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
                sys.stdout.flush()
                continue

            resp = self.handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()


def run_stdio_server(root: Path) -> None:
    registry = CapabilityRegistry(root)
    server = StdioMcpServer(registry)
    server.serve_forever()
