from __future__ import annotations

from typing import Any

from .base import AgentResult, BaseAgent


class VolumeAnalystAgent(BaseAgent):
    agent_id = "volume_analyst"
    agent_name = "Volume Analyst"
    weight = 0.10

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        assets = market_data.get("assets") or []
        asset = kwargs.get("asset")
        if asset:
            assets = [asset]
        if not assets:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No assets for volume analysis",
            )

        volumes = [a.get("volume_24h_usd") or 0 for a in assets]
        changes = [a.get("change_24h_pct") or 0 for a in assets]
        avg_vol = sum(volumes) / len(volumes) if volumes else 0

        # Simple volume-price divergence scan across universe
        divergences = 0
        for a in assets:
            ch = a.get("change_24h_pct") or 0
            vol = a.get("volume_24h_usd") or 0
            if abs(ch) > 5 and vol < avg_vol * 0.3:
                divergences += 1

        signal = "HOLD"
        confidence = 0.35
        if divergences > len(assets) * 0.15:
            signal = "NO_TRADE"
            confidence = 0.55
            explanation = f"Volume-price divergence on {divergences} assets — low conviction."
        else:
            explanation = f"Volume profile normal. Avg 24h volume ${avg_vol:,.0f}."

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,
            confidence=round(confidence, 3),
            explanation=explanation,
            supporting_indicators={
                "avg_volume_24h": avg_vol,
                "divergence_count": divergences,
                "assets_checked": len(assets),
            },
            timeframe="24h",
        )
