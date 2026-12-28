from __future__ import annotations

from typing import Any

from ..indicators import rsi, macd, stochastic_rsi
from .base import AgentResult, BaseAgent


class MomentumAnalystAgent(BaseAgent):
    agent_id = "momentum_analyst"
    agent_name = "Momentum Analyst"
    weight = 0.15

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        if not asset:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No asset for momentum analysis",
            )

        spark = asset.get("sparkline_7d") or []
        if len(spark) < 30:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="Insufficient price series for RSI/MACD",
            )

        r = rsi(spark, 14)
        m = macd(spark)
        stoch = stochastic_rsi(spark, 14)

        votes = {"BUY": 0, "SELL": 0, "HOLD": 0}
        if r is not None:
            if r < 30:
                votes["BUY"] += 1
            elif r > 70:
                votes["SELL"] += 1
            else:
                votes["HOLD"] += 1
        if m.get("histogram") is not None:
            if m["histogram"] > 0:
                votes["BUY"] += 1
            elif m["histogram"] < 0:
                votes["SELL"] += 1
            else:
                votes["HOLD"] += 1
        if stoch is not None:
            if stoch < 20:
                votes["BUY"] += 1
            elif stoch > 80:
                votes["SELL"] += 1
            else:
                votes["HOLD"] += 1

        signal = max(votes, key=votes.get)  # type: ignore
        confidence = 0.3 + 0.15 * max(votes.values())

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,  # type: ignore
            confidence=round(min(confidence, 0.9), 3),
            explanation=f"RSI={r}, MACD hist={m.get('histogram')}, StochRSI={stoch}. Votes={votes}.",
            supporting_indicators={"rsi": r, "macd": m, "stoch_rsi": stoch, "votes": votes},
            input_summary={"symbol": asset.get("symbol")},
            timeframe="7d",
        )
