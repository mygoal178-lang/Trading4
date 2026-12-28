from __future__ import annotations

from typing import Any

from .base import AgentResult, BaseAgent


class MarketScoutAgent(BaseAgent):
    agent_id = "market_scout"
    agent_name = "Market Scout"
    weight = 0.05

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        assets = market_data.get("assets") or []
        if not assets:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No market assets available",
            )

        # Rank by absolute 24h change and volume
        ranked = sorted(
            assets,
            key=lambda a: abs(a.get("change_24h_pct") or 0) * (a.get("volume_24h_usd") or 0),
            reverse=True,
        )
        top = ranked[:5]
        avg_change = sum((a.get("change_24h_pct") or 0) for a in assets) / len(assets)
        high_activity = [
            {"symbol": a.get("symbol"), "change_24h_pct": a.get("change_24h_pct"), "volume_24h_usd": a.get("volume_24h_usd")}
            for a in top
        ]

        signal = "HOLD"
        confidence = 0.4
        if avg_change > 3:
            signal = "BUY"
            confidence = min(0.7, 0.4 + abs(avg_change) / 50)
        elif avg_change < -3:
            signal = "SELL"
            confidence = min(0.7, 0.4 + abs(avg_change) / 50)

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,
            confidence=round(confidence, 3),
            explanation=f"Market-wide avg 24h change {avg_change:.2f}%. Top activity: {', '.join(t['symbol'] for t in high_activity[:3])}.",
            supporting_indicators={
                "avg_change_24h_pct": round(avg_change, 3),
                "asset_count": len(assets),
                "high_activity": high_activity,
            },
            input_summary={"assets_analyzed": len(assets)},
            timeframe="24h",
        )
