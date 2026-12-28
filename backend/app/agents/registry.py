"""Agent registry and parallel execution helper."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from .base import AgentResult, BaseAgent
from .market_scout import MarketScoutAgent
from .trend_analyst import TrendAnalystAgent
from .volume_analyst import VolumeAnalystAgent
from .momentum_analyst import MomentumAnalystAgent
from .volatility_analyst import VolatilityAnalystAgent
from .price_structure import PriceStructureAgent
from .liquidity_analyst import LiquidityAnalystAgent
from .sentiment_analyst import SentimentAnalystAgent
from .risk_analyst import RiskAnalystAgent
from .journal_analyst import JournalAnalystAgent

logger = logging.getLogger("groktrade.agents")

AGENT_REGISTRY: dict[str, BaseAgent] = {
    "market_scout": MarketScoutAgent(),
    "trend_analyst": TrendAnalystAgent(),
    "volume_analyst": VolumeAnalystAgent(),
    "momentum_analyst": MomentumAnalystAgent(),
    "volatility_analyst": VolatilityAnalystAgent(),
    "price_structure": PriceStructureAgent(),
    "liquidity_analyst": LiquidityAnalystAgent(),
    "sentiment_analyst": SentimentAnalystAgent(),
    "risk_analyst": RiskAnalystAgent(),
    "journal_analyst": JournalAnalystAgent(),
}


def get_agent(agent_id: str) -> BaseAgent | None:
    return AGENT_REGISTRY.get(agent_id)


def list_agents() -> list[dict[str, Any]]:
    return [
        {
            "agent_id": a.agent_id,
            "agent_name": a.agent_name,
            "weight": a.weight,
        }
        for a in AGENT_REGISTRY.values()
    ]


async def run_all_agents(market_data: dict[str, Any], **kwargs: Any) -> list[AgentResult]:
    """Execute all agents concurrently. Risk agent runs last for veto context."""
    non_risk = [a for aid, a in AGENT_REGISTRY.items() if aid != "risk_analyst"]
    risk = AGENT_REGISTRY.get("risk_analyst")

    tasks = [a.run(market_data, **kwargs) for a in non_risk]
    results = list(await asyncio.gather(*tasks, return_exceptions=False))

    if risk:
        risk_result = await risk.run(market_data, prior_results=results, **kwargs)
        results.append(risk_result)

    return results
