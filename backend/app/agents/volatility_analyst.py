from __future__ import annotations

from typing import Any

import numpy as np

from ..indicators import bollinger_bands
from .base import AgentResult, BaseAgent


class VolatilityAnalystAgent(BaseAgent):
    agent_id = "volatility_analyst"
    agent_name = "Volatility Analyst"
    weight = 0.10

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        if not asset:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No asset for volatility analysis",
            )

        spark = asset.get("sparkline_7d") or []
        if len(spark) < 20:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="Insufficient series for Bollinger / HV",
            )

        bb = bollinger_bands(spark, 20, 2.0)
        arr = np.asarray(spark, dtype=float)
        returns = np.diff(arr) / arr[:-1]
        hv = float(np.std(returns) * np.sqrt(365)) if len(returns) > 5 else None

        price = spark[-1]
        signal = "HOLD"
        confidence = 0.4
        note = "Normal volatility"

        if bb.get("bandwidth") is not None and bb["bandwidth"] > 0.15:
            signal = "NO_TRADE"
            confidence = 0.6
            note = "Elevated Bollinger bandwidth — unstable conditions"
        elif bb.get("upper") and price >= bb["upper"]:
            signal = "SELL"
            confidence = 0.55
            note = "Price at/above upper Bollinger band"
        elif bb.get("lower") and price <= bb["lower"]:
            signal = "BUY"
            confidence = 0.55
            note = "Price at/below lower Bollinger band"

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,  # type: ignore
            confidence=round(confidence, 3),
            explanation=note,
            supporting_indicators={"bollinger": bb, "historical_volatility_ann": hv, "price": price},
            input_summary={"symbol": asset.get("symbol")},
            timeframe="7d",
        )
