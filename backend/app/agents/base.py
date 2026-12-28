"""Base agent contract. Every agent returns structured JSON-compatible results."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

SignalType = Literal["BUY", "SELL", "HOLD", "NO_TRADE", "INSUFFICIENT_DATA"]


class AgentResult(BaseModel):
    agent_id: str
    agent_name: str
    status: Literal["ok", "error", "skipped"] = "ok"
    signal: SignalType = "NO_TRADE"
    confidence: float = Field(ge=0.0, le=1.0, default=0.0)
    explanation: str = ""
    supporting_indicators: dict[str, Any] = Field(default_factory=dict)
    timeframe: str = "1d"
    input_summary: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    duration_ms: float = 0.0
    error: str | None = None


class BaseAgent(ABC):
    agent_id: str = "base"
    agent_name: str = "Base Agent"
    weight: float = 0.0  # used by aggregation engine

    @abstractmethod
    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        """Run analysis on provided market snapshot / asset series."""

    async def run(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        started = time.perf_counter()
        try:
            result = await self.analyze(market_data, **kwargs)
            result.duration_ms = (time.perf_counter() - started) * 1000
            return result
        except Exception as exc:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="error",
                signal="NO_TRADE",
                confidence=0.0,
                explanation="Agent execution failed",
                error=str(exc),
                duration_ms=(time.perf_counter() - started) * 1000,
            )
