"""Weighted signal aggregation with Risk Analyst veto + research trade plan."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..agents.base import AgentResult
from .levels import build_trade_plan

FinalSignal = Literal["BUY", "SELL", "HOLD", "NO_TRADE"]

WEIGHTS = {
    "market_scout": 0.05,
    "trend_analyst": 0.15,
    "volume_analyst": 0.10,
    "momentum_analyst": 0.15,
    "volatility_analyst": 0.10,
    "price_structure": 0.15,
    "liquidity_analyst": 0.10,
    "sentiment_analyst": 0.05,
    "journal_analyst": 0.05,
}

SCORE = {"BUY": 1.0, "SELL": -1.0, "HOLD": 0.0, "NO_TRADE": 0.0, "INSUFFICIENT_DATA": 0.0}


class AggregationResult(BaseModel):
    signal: FinalSignal
    score: float  # normalized -1..1, NOT a probability of profit
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str
    contributing_agents: list[dict[str, Any]] = Field(default_factory=list)
    risk_veto: bool = False
    risk_explanation: str | None = None
    trade_plan: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    disclaimer: str = (
        "Score is a weighted directional consensus, not a probability of profit. "
        "trade_plan levels are RESEARCH ONLY and never auto-executed."
    )


def aggregate_signals(
    results: list[AgentResult],
    asset: dict[str, Any] | None = None,
) -> AggregationResult:
    contributing = []
    weighted_sum = 0.0
    weight_total = 0.0
    risk_veto = False
    risk_explanation = None

    for r in results:
        if r.agent_id == "risk_analyst":
            if r.signal == "NO_TRADE" and (r.supporting_indicators or {}).get("veto"):
                risk_veto = True
                risk_explanation = r.explanation
            continue

        if r.status != "ok" or r.signal == "INSUFFICIENT_DATA":
            contributing.append({
                "agent_id": r.agent_id,
                "signal": r.signal,
                "confidence": r.confidence,
                "weight": 0.0,
                "included": False,
                "reason": r.error or "insufficient/skipped",
            })
            continue

        w = WEIGHTS.get(r.agent_id, 0.0) * max(r.confidence, 0.05)
        weighted_sum += SCORE.get(r.signal, 0.0) * w
        weight_total += w
        contributing.append({
            "agent_id": r.agent_id,
            "agent_name": r.agent_name,
            "signal": r.signal,
            "confidence": r.confidence,
            "weight": round(w, 4),
            "included": True,
            "explanation": r.explanation,
        })

    if risk_veto:
        plan = build_trade_plan("NO_TRADE", asset)
        plan["notes"].append("Risk veto active — no trade plan levels issued.")
        return AggregationResult(
            signal="NO_TRADE",
            score=0.0,
            confidence=1.0,
            explanation=f"Blocked by Risk Analyst veto. {risk_explanation}",
            contributing_agents=contributing,
            risk_veto=True,
            risk_explanation=risk_explanation,
            trade_plan=plan,
        )

    if weight_total < 0.15:
        plan = build_trade_plan("NO_TRADE", asset)
        plan["notes"].append("Insufficient agent weight — no directional plan.")
        return AggregationResult(
            signal="NO_TRADE",
            score=0.0,
            confidence=0.0,
            explanation="Insufficient agent consensus weight for a trade signal.",
            contributing_agents=contributing,
            trade_plan=plan,
        )

    score = weighted_sum / weight_total
    conf = min(1.0, weight_total / 0.7)

    if score >= 0.35:
        final: FinalSignal = "BUY"
    elif score <= -0.35:
        final = "SELL"
    else:
        final = "HOLD"

    plan = build_trade_plan(final, asset)

    return AggregationResult(
        signal=final,
        score=round(score, 4),
        confidence=round(conf, 3),
        explanation=(
            f"Weighted consensus score={score:.3f} (not a profit probability). "
            f"Final signal={final} from {sum(1 for c in contributing if c['included'])} agents."
        ),
        contributing_agents=contributing,
        risk_veto=False,
        trade_plan=plan,
    )
