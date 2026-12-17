"""Unified CLI to list or invoke any registered Stock Platform capability."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.core.capabilities import CapabilityRegistry  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Invoke any Stock Platform capability via CLI.")
    parser.add_argument("capability", nargs="?", help="Capability name (omit with --list to list all)")
    parser.add_argument("--args", default="{}", help="JSON object string of arguments")
    parser.add_argument("--list", action="store_true", help="List all registered capabilities")
    args = parser.parse_args()

    reg = CapabilityRegistry(ROOT)
    if args.list or not args.capability:
        for spec in reg.list_specs():
            print(f"- {spec['name']}: {spec['description']}")
        return

    parsed_args = json.loads(args.args)
    result = reg.call(args.capability, parsed_args)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
