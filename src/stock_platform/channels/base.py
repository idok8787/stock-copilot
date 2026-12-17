"""Channel Abstraction Layer base contracts (AI-capable MCP vs Non-AI messaging adapters)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(slots=True)
class InboundMessage:
    channel: str          # "discord" | "telegram" | "cli"
    user_id: str
    conversation_key: str # e.g. "discord:1234567890"
    text: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(slots=True)
class OutboundMessage:
    channel: str
    target_id: str
    markdown_body: str
    title: str | None = None
    structured_data: dict[str, Any] | None = None


class ChannelAdapter(ABC):
    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    @abstractmethod
    async def send(self, message: OutboundMessage) -> None: ...
