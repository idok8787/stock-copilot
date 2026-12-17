"""Run the local Discord Stock Investment Assistant bridged to host `agy.exe`."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from stock_platform.channels.discord_bot import StockDiscordBot  # noqa: E402


async def _main() -> None:
    bot = StockDiscordBot(ROOT)
    await bot.start()


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        print("\n[STOP] Discord Bot stopped.")
