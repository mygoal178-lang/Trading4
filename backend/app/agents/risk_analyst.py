from __future__ import annotations

from typing import Any

from ..config import settings
from .base import AgentResult, BaseAgent


class RiskAnalystAgent(BaseAgent):
    """Independent veto authority. No other agent can override."""

    agent_id = "risk_analyst"
    agent_name = "Risk Analyst"
    weight = 0.0  # not in weighted vote; absolute veto

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        prior_results = kwargs.get("prior_results") or []
        portfolio = kwargs.get("portfolio") or {}

        open_positions = portfolio.get("open_positions", 0)
        daily_pnl_pct = portfolio.get("daily_pnl_pct", 0.0)
        proposed_signal = kwargs.get("proposed_signal")

        # Derive proposed signal from majority if not supplied
        if proposed_signal is None and prior_results:
            buys = sum(1 for r in prior_results if getattr(r, "signal", None) == "BUY")
            sells = sum(1 for r in prior_results if getattr(r, "signal", None) == "SELL")
            if buys > sells and buys > 0:
                proposed_signal = "BUY"
            elif sells > buys and sells > 0:
                proposed_signal = "SELL"
            else:
                proposed_signal = "HOLD"

        veto = False
        reasons: list[str] = []

        if open_positions >= settings.paper_max_positions and proposed_signal == "BUY":
            veto = True
            reasons.append(f"Max concurrent positions ({settings.paper_max_positions}) reached")

        if daily_pnl_pct <= -settings.paper_daily_loss_limit_pct:
            veto = True
            reasons.append(f"Daily loss limit {settings.paper_daily_loss_limit_pct}% breached")

        # Market-level: if feed is unavailable, veto new entries
        status = market_data.get("status")
        if status in ("unavailable", "waiting") and proposed_signal in ("BUY", "SELL"):
            veto = True
            reasons.append("Market data unavailable or waiting")

        if market_data.get("stale"):
            veto = True
            reasons.append("Market data is stale")

        # Incomplete prior agent set
        usable = [r for r in prior_results if getattr(r, "status", "ok") == "ok"]
        if len(usable) < 3 and proposed_signal in ("BUY", "SELL"):
            veto = True
            reasons.append("Fewer than 3 agents produced usable analysis")

        if veto:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                signal="NO_TRADE",
                confidence=1.0,
                explanation="RISK VETO: " + "; ".join(reasons),
                supporting_indicators={
                    "veto": True,
                    "reasons": reasons,
                    "open_positions": open_positions,
                    "daily_pnl_pct": daily_pnl_pct,
                    "proposed_signal": proposed_signal,
                },
                timeframe="session",
            )

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=proposed_signal or "HOLD",  # type: ignore
            confidence=0.5,
            explanation="Risk checks passed. No veto.",
            supporting_indicators={
                "veto": False,
                "open_positions": open_positions,
                "daily_pnl_pct": daily_pnl_pct,
                "proposed_signal": proposed_signal,
            },
            timeframe="session",
        )
