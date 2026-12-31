"""Chief Market Intelligence Agent.

Reviews specialist results, identifies agreement/disagreement, challenges
unsupported conclusions, assesses data freshness and evidence quality.
Produces one consolidated research classification. Never treats LLM prose
as verified market evidence.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .base import AgentResult, BaseAgent


class ChiefMarketIntelligenceAgent(BaseAgent):
    agent_id = "chief_intelligence"
    agent_name = "Chief Market Intelligence"
    weight = 0.0

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        prior: list[AgentResult] = list(kwargs.get("prior_results") or [])
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        symbol = (asset or {}).get("symbol") or "unknown"
        market = ((asset or {}).get("market") or kwargs.get("market") or "spot").lower()
        data_ts = (asset or {}).get("updated_at") or market_data.get("updated_at")
        stale_seconds = float(kwargs.get("stale_data_seconds") or 180)

        freshness = "unknown"
        age_sec = None
        if data_ts:
            try:
                if isinstance(data_ts, (int, float)):
                    dt = datetime.fromtimestamp(data_ts, tz=timezone.utc)
                else:
                    dt = datetime.fromisoformat(str(data_ts).replace("Z", "+00:00"))
                age_sec = (datetime.now(timezone.utc) - dt).total_seconds()
                if age_sec <= stale_seconds:
                    freshness = "fresh"
                elif age_sec <= stale_seconds * 3:
                    freshness = "aging"
                else:
                    freshness = "stale"
            except Exception:
                freshness = "unknown"

        ok_results = [r for r in prior if r.status == "ok" and r.signal != "INSUFFICIENT_DATA"]
        skipped = [
            {"agent_id": r.agent_id, "reason": r.error or r.explanation or r.signal}
            for r in prior
            if r.status in ("skipped", "error") or r.signal == "INSUFFICIENT_DATA"
        ]

        buys = [r for r in ok_results if r.signal == "BUY"]
        sells = [r for r in ok_results if r.signal == "SELL"]
        holds = [r for r in ok_results if r.signal in ("HOLD", "NO_TRADE")]

        strong = [
            r for r in ok_results
            if r.supporting_indicators and r.confidence >= 0.45
        ]

        agreements: list[str] = []
        disagreements: list[str] = []
        if len(buys) >= 3 and len(sells) == 0:
            agreements.append(f"{len(buys)} agents lean BUY with no opposing SELL")
        if len(sells) >= 3 and len(buys) == 0:
            agreements.append(f"{len(sells)} agents lean SELL with no opposing BUY")
        if buys and sells:
            disagreements.append(
                f"Conflict: {len(buys)} BUY vs {len(sells)} SELL "
                f"(buy agents={[b.agent_id for b in buys]}, sell={[s.agent_id for s in sells]})"
            )

        challenges: list[str] = []
        for r in ok_results:
            if r.confidence >= 0.6 and not r.supporting_indicators:
                challenges.append(f"{r.agent_id}: high confidence without indicators")
            if r.signal in ("BUY", "SELL") and r.confidence < 0.35:
                challenges.append(f"{r.agent_id}: directional with low confidence")

        regime = None
        mtf_score = None
        for r in prior:
            if r.agent_id == "market_regime" and r.supporting_indicators:
                regime = r.supporting_indicators.get("regime")
            if r.agent_id == "mtf_confluence" and r.supporting_indicators:
                mtf_score = r.supporting_indicators.get("alignment_score")

        invalidation: list[str] = []
        if freshness == "stale":
            invalidation.append("Market data is stale")
        if market in ("spot", "crypto_spot") and len(sells) > len(buys):
            invalidation.append("Spot market: short lean mapped away from SELL recommendation")

        directional_score = 0.0
        if ok_results:
            score_map = {"BUY": 1.0, "SELL": -1.0, "HOLD": 0.0, "NO_TRADE": 0.0}
            wsum = 0.0
            wtot = 0.0
            for r in ok_results:
                w = max(r.confidence, 0.05)
                wsum += score_map.get(r.signal, 0.0) * w
                wtot += w
            directional_score = wsum / wtot if wtot else 0.0

        classification = "HOLD"
        conf = 0.35
        if freshness == "stale" or len(ok_results) < 2:
            classification = "NO_TRADE"
            conf = 0.2
            invalidation.append("Insufficient or stale specialist coverage")
        elif disagreements and abs(directional_score) < 0.35:
            classification = "NO_TRADE"
            conf = 0.3
        elif directional_score >= 0.35:
            classification = "BUY"
            conf = min(0.75, 0.4 + abs(directional_score) * 0.3)
        elif directional_score <= -0.35:
            if market in ("spot", "crypto_spot"):
                classification = "NO_TRADE"
                conf = 0.4
                invalidation.append("Spot: no short recommendation")
            else:
                classification = "SELL"
                conf = min(0.75, 0.4 + abs(directional_score) * 0.3)
        else:
            classification = "HOLD"
            conf = 0.4

        if challenges and classification in ("BUY", "SELL"):
            conf = max(0.25, conf - 0.1)

        explanation = (
            f"Chief review for {symbol} ({market}). "
            f"Classification={classification}, directional_consensus={directional_score:.3f}. "
            f"Agreements: {agreements or 'none'}. Disagreements: {disagreements or 'none'}. "
            f"Challenges: {challenges or 'none'}. Freshness={freshness}. "
            f"Regime={regime}, MTF_alignment={mtf_score}. "
            f"Invalidation: {invalidation or 'none'}. "
            "This is research consensus, not a verified edge or probability of profit."
        )

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=classification,
            confidence=round(conf, 3),
            explanation=explanation,
            supporting_indicators={
                "classification": classification,
                "directional_consensus_score": round(directional_score, 3),
                "agreements": agreements,
                "disagreements": disagreements,
                "challenges": challenges,
                "freshness": freshness,
                "data_age_seconds": age_sec,
                "regime": regime,
                "mtf_alignment": mtf_score,
                "invalidation_conditions": invalidation,
                "participating": [r.agent_id for r in ok_results],
                "skipped": skipped,
                "buy_count": len(buys),
                "sell_count": len(sells),
                "hold_count": len(holds),
                "strong_evidence_agents": [r.agent_id for r in strong],
            },
            input_summary={"symbol": symbol, "market": market, "n_prior": len(prior)},
        )
