from __future__ import annotations

from typing import Any

from .base import AgentResult, BaseAgent


class PriceStructureAgent(BaseAgent):
    agent_id = "price_structure"
    agent_name = "Price Structure Analyst"
    weight = 0.15

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        if not asset:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No asset for structure analysis",
            )

        spark = asset.get("sparkline_7d") or []
        if len(spark) < 10:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="Sparkline too short for swing analysis",
            )

        high = max(spark)
        low = min(spark)
        price = spark[-1]
        mid = (high + low) / 2
        range_pct = ((high - low) / mid * 100) if mid else 0

        # Simple breakout detection vs recent range
        recent = spark[-max(5, len(spark) // 5) :]
        recent_high = max(recent)
        recent_low = min(recent)

        signal = "HOLD"
        confidence = 0.4
        structure = "consolidation" if range_pct < 8 else "trending"

        if price >= recent_high and price > mid:
            signal = "BUY"
            confidence = 0.55
            structure = "breakout"
        elif price <= recent_low and price < mid:
            signal = "SELL"
            confidence = 0.55
            structure = "breakdown"

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,  # type: ignore
            confidence=round(confidence, 3),
            explanation=f"Structure={structure}. Range={range_pct:.1f}%. Support≈{low:.4f} Resistance≈{high:.4f}.",
            supporting_indicators={
                "support": low,
                "resistance": high,
                "range_pct": range_pct,
                "structure": structure,
                "price": price,
            },
            input_summary={"symbol": asset.get("symbol")},
            timeframe="7d",
        )
