"""Hierarchical signal aggregation with Risk veto + research trade plan.

Final result includes directional consensus, evidence, conflicts, regime,
timeframe alignment, data freshness and invalidation conditions.
Score is NEVER presented as probability of profit.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..agents.base import AgentResult
from .levels import build_trade_plan

FinalSignal = Literal["BUY", "SELL", "HOLD", "NO_TRADE"]

WEIGHTS = {
    "market_scout": 0.04,
    "trend_analyst": 0.12,
    "volume_analyst": 0.08,
    "momentum_analyst": 0.12,
    "volatility_analyst": 0.08,
    "price_structure": 0.12,
    "liquidity_analyst": 0.08,
    "sentiment_analyst": 0.04,
    "journal_analyst": 0.03,
    "market_regime": 0.08,
    "mtf_confluence": 0.10,
    "order_flow": 0.08,
    "strategy_validation": 0.06,
    "news_fundamental": 0.04,
    "chief_intelligence": 0.0,
    "risk_analyst": 0.0,
}

SCORE = {"BUY": 1.0, "SELL": -1.0, "HOLD": 0.0, "NO_TRADE": 0.0, "INSUFFICIENT_DATA": 0.0}


class AggregationResult(BaseModel):
    signal: FinalSignal
    score: float
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str
    contributing_agents: list[dict[str, Any]] = Field(default_factory=list)
    risk_veto: bool = False
    risk_explanation: str | None = None
    trade_plan: dict[str, Any] = Field(default_factory=dict)
    directional_consensus_score: float = 0.0
    evidence_supporting: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    participating_agents: list[str] = Field(default_factory=list)
    skipped_agents: list[dict[str, Any]] = Field(default_factory=list)
    data_freshness: str | None = None
    market_regime: str | None = None
    timeframe_alignment: float | None = None
    invalidation_conditions: list[str] = Field(default_factory=list)
    chief_classification: str | None = None
    market_type: str | None = None
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    disclaimer: str = (
        "Directional consensus score is weighted agent agreement, NOT a calibrated "
        "probability of profit. trade_plan levels are RESEARCH ONLY and never auto-executed. "
        "NO_TRADE when evidence is insufficient or risk veto is active."
    )


def aggregate_signals(
    results: list[AgentResult],
    asset: dict[str, Any] | None = None,
) -> AggregationResult:
    contributing: list[dict[str, Any]] = []
    weighted_sum = 0.0
    weight_total = 0.0
    risk_veto = False
    risk_explanation = None
    skipped: list[dict[str, Any]] = []
    participating: list[str] = []
    evidence_supporting: list[str] = []
    conflicting: list[str] = []
    regime = None
    mtf_alignment = None
    freshness = None
    invalidation: list[str] = []
    chief_class = None
    market_type = (asset or {}).get("market") or (asset or {}).get("market_type")

    for r in results:
        if r.agent_id == "risk_analyst":
            if r.signal == "NO_TRADE" and (r.supporting_indicators or {}).get("veto"):
                risk_veto = True
                risk_explanation = r.explanation
            continue

        if r.agent_id == "chief_intelligence":
            si = r.supporting_indicators or {}
            chief_class = si.get("classification") or r.signal
            freshness = si.get("freshness")
            regime = regime or si.get("regime")
            mtf_alignment = mtf_alignment if mtf_alignment is not None else si.get("mtf_alignment")
            invalidation.extend(si.get("invalidation_conditions") or [])
            for a in si.get("agreements") or []:
                evidence_supporting.append(f"chief:{a}")
            for d in si.get("disagreements") or []:
                conflicting.append(f"chief:{d}")
            contributing.append({
                "agent_id": r.agent_id,
                "agent_name": r.agent_name,
                "signal": r.signal,
                "confidence": r.confidence,
                "weight": 0.0,
                "included": False,
                "reason": "orchestrator",
                "explanation": r.explanation,
            })
            continue

        if r.agent_id == "market_regime" and r.supporting_indicators:
            regime = r.supporting_indicators.get("regime") or regime
        if r.agent_id == "mtf_confluence" and r.supporting_indicators:
            mtf_alignment = r.supporting_indicators.get("alignment_score")

        if r.status != "ok" or r.signal == "INSUFFICIENT_DATA":
            skipped.append({"agent_id": r.agent_id, "reason": r.error or r.explanation or r.signal})
            contributing.append({
                "agent_id": r.agent_id,
                "signal": r.signal,
                "confidence": r.confidence,
                "weight": 0.0,
                "included": False,
                "reason": r.error or "insufficient/skipped",
            })
            continue

        w = WEIGHTS.get(r.agent_id, 0.05) * max(r.confidence, 0.05)
        weighted_sum += SCORE.get(r.signal, 0.0) * w
        weight_total += w
        participating.append(r.agent_id)
        contributing.append({
            "agent_id": r.agent_id,
            "agent_name": r.agent_name,
            "signal": r.signal,
            "confidence": r.confidence,
            "weight": round(w, 4),
            "included": True,
            "explanation": r.explanation,
        })
        if r.signal in ("BUY", "SELL") and r.confidence >= 0.45:
            evidence_supporting.append(f"{r.agent_id}:{r.signal}@{r.confidence:.2f}")

    if risk_veto:
        plan = build_trade_plan("NO_TRADE", asset)
        if isinstance(plan.get("notes"), list):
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
            directional_consensus_score=0.0,
            evidence_supporting=evidence_supporting,
            conflicting_evidence=conflicting,
            participating_agents=participating,
            skipped_agents=skipped,
            data_freshness=freshness,
            market_regime=regime,
            timeframe_alignment=mtf_alignment,
            invalidation_conditions=invalidation + ["risk_veto"],
            chief_classification=chief_class,
            market_type=market_type,
        )

    if weight_total < 0.12:
        plan = build_trade_plan("NO_TRADE", asset)
        if isinstance(plan.get("notes"), list):
            plan["notes"].append("Insufficient agent weight — no directional plan.")
        return AggregationResult(
            signal="NO_TRADE",
            score=0.0,
            confidence=0.0,
            explanation="Insufficient agent consensus weight for a trade signal.",
            contributing_agents=contributing,
            trade_plan=plan,
            directional_consensus_score=0.0,
            participating_agents=participating,
            skipped_agents=skipped,
            data_freshness=freshness,
            market_regime=regime,
            timeframe_alignment=mtf_alignment,
            invalidation_conditions=invalidation + ["insufficient_weight"],
            chief_classification=chief_class,
            market_type=market_type,
        )

    score = weighted_sum / weight_total
    conf = min(1.0, weight_total / 0.85)

    if chief_class in ("BUY", "SELL", "HOLD", "NO_TRADE"):
        if chief_class == "NO_TRADE":
            final: FinalSignal = "NO_TRADE"
        elif abs(score) < 0.25 and chief_class in ("HOLD", "NO_TRADE"):
            final = "HOLD" if chief_class == "HOLD" else "NO_TRADE"
        elif chief_class == "BUY" and score >= 0.15:
            final = "BUY"
        elif chief_class == "SELL" and score <= -0.15:
            final = "SELL"
        elif score >= 0.35:
            final = "BUY"
        elif score <= -0.35:
            final = "SELL"
        else:
            final = "HOLD"
    else:
        if score >= 0.35:
            final = "BUY"
        elif score <= -0.35:
            final = "SELL"
        else:
            final = "HOLD"

    if market_type in ("spot", "crypto_spot") and final == "SELL":
        final = "NO_TRADE"
        invalidation.append("Spot market: short recommendations disabled")
        conf = min(conf, 0.5)

    if freshness == "stale":
        final = "NO_TRADE"
        invalidation.append("Stale market data")
        conf = 0.2

    plan = build_trade_plan(final, asset)

    buy_ids = [c["agent_id"] for c in contributing if c.get("included") and c.get("signal") == "BUY"]
    sell_ids = [c["agent_id"] for c in contributing if c.get("included") and c.get("signal") == "SELL"]
    if buy_ids and sell_ids:
        conflicting.append(f"agent_conflict BUY={buy_ids} vs SELL={sell_ids}")

    return AggregationResult(
        signal=final,
        score=round(score, 4),
        confidence=round(conf, 3),
        explanation=(
            f"Weighted consensus score={score:.3f} (not a profit probability). "
            f"Final={final}. Chief={chief_class}. Regime={regime}. "
            f"MTF alignment={mtf_alignment}. "
            f"From {len(participating)} agents; skipped={len(skipped)}."
        ),
        contributing_agents=contributing,
        risk_veto=False,
        trade_plan=plan,
        directional_consensus_score=round(score, 4),
        evidence_supporting=evidence_supporting,
        conflicting_evidence=conflicting,
        participating_agents=participating,
        skipped_agents=skipped,
        data_freshness=freshness,
        market_regime=regime,
        timeframe_alignment=mtf_alignment,
        invalidation_conditions=invalidation,
        chief_classification=chief_class,
        market_type=market_type,
    )
