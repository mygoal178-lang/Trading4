from __future__ import annotations

from typing import Any

from .base import AgentResult, BaseAgent


class SentimentAnalystAgent(BaseAgent):
    agent_id = "sentiment_analyst"
    agent_name = "Sentiment Analyst"
    weight = 0.05

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        """
        External news/sentiment feeds are not configured in Phase 1/2.
        Per requirements: do not invent sentiment. Return INSUFFICIENT_DATA.
        """
        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            status="skipped",
            signal="INSUFFICIENT_DATA",
            confidence=0.0,
            explanation=(
                "No public news/sentiment provider configured. "
                "Agent refuses to fabricate sentiment scores."
            ),
            supporting_indicators={"sources": [], "configured": False},
            timeframe="n/a",
        )
