from __future__ import annotations

from typing import Any

from ..indicators import ema
from .base import AgentResult, BaseAgent


class TrendAnalystAgent(BaseAgent):
    agent_id = "trend_analyst"
    agent_name = "Trend Analyst"
    weight = 0.15

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        if not asset:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No asset provided for trend analysis",
            )

        spark = asset.get("sparkline_7d") or []
        if len(spark) < 50:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="Sparkline too short for EMA 20/50 analysis",
                input_summary={"symbol": asset.get("symbol"), "sparkline_len": len(spark)},
            )

        e20 = ema(spark, 20)
        e50 = ema(spark, 50)
        e200 = ema(spark, 200) if len(spark) >= 200 else None
        price = spark[-1]

        trend = "sideways"
        signal = "HOLD"
        confidence = 0.4

        if e20 is not None and e50 is not None:
            if e20 > e50 and price > e20:
                trend = "bullish"
                signal = "BUY"
                confidence = 0.65
            elif e20 < e50 and price < e20:
                trend = "bearish"
                signal = "SELL"
                confidence = 0.65

        if e200 is not None:
            if trend == "bullish" and price > e200:
                confidence = min(0.85, confidence + 0.1)
            elif trend == "bearish" and price < e200:
                confidence = min(0.85, confidence + 0.1)

        e20_s = f"{e20:.4f}" if e20 is not None else "n/a"
        e50_s = f"{e50:.4f}" if e50 is not None else "n/a"

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,
            confidence=round(confidence, 3),
            explanation=f"Trend {trend}. EMA20={e20_s}, EMA50={e50_s}, price={price:.4f}.",
            supporting_indicators={
                "ema_20": e20,
                "ema_50": e50,
                "ema_200": e200,
                "price": price,
                "trend": trend,
            },
            input_summary={"symbol": asset.get("symbol"), "sparkline_len": len(spark)},
            timeframe="7d",
        )
