"""Multi-Timeframe Confluence Agent.

Analyzes available timeframes (5m, 15m, 1h, 4h, 1d). Never assumes missing data.
Returns alignment score based only on timeframes present in the payload.
"""

from __future__ import annotations

from typing import Any

from ..indicators.technical import ema, trend_direction
from .base import AgentResult, BaseAgent

SUPPORTED_TFS = ("5m", "15m", "1h", "4h", "1d")


def _trend_from_closes(closes: list[float]) -> dict[str, Any]:
    if len(closes) < 30:
        return {"direction": "unknown", "strength": 0.0, "reason": "too_few_bars"}
    td = trend_direction(closes)
    return {
        "direction": td.get("direction", "neutral"),
        "strength": float(td.get("strength") or 0.0),
        "ema9": td.get("ema9"),
        "ema21": td.get("ema21"),
        "ema50": td.get("ema50"),
    }


class MultiTimeframeConfluenceAgent(BaseAgent):
    agent_id = "mtf_confluence"
    agent_name = "Multi-Timeframe Confluence"
    weight = 0.12

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        if not asset:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No asset provided for multi-timeframe analysis",
            )

        symbol = asset.get("symbol") or asset.get("id") or "unknown"
        multi_tf = asset.get("multi_tf") or kwargs.get("multi_tf") or {}
        primary_ohlcv = asset.get("ohlcv") or {}
        primary_interval = primary_ohlcv.get("interval") or kwargs.get("interval") or "1h"
        primary_closes = list(primary_ohlcv.get("closes") or asset.get("sparkline_7d") or [])

        available: dict[str, list[float]] = {}
        if primary_closes and len(primary_closes) >= 20:
            available[primary_interval] = primary_closes
        for tf in SUPPORTED_TFS:
            payload = multi_tf.get(tf)
            if not payload:
                continue
            closes = list(payload.get("closes") or [])
            if len(closes) >= 20:
                available[tf] = closes

        if not available:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation=f"No usable timeframe series for {symbol}. Missing multi_tf and primary OHLCV.",
                input_summary={"symbol": symbol, "available_tfs": []},
            )

        trends: dict[str, dict[str, Any]] = {}
        for tf, closes in available.items():
            trends[tf] = _trend_from_closes(closes)

        directions = [t["direction"] for t in trends.values() if t["direction"] not in ("unknown",)]
        bullish = sum(1 for d in directions if d == "bullish")
        bearish = sum(1 for d in directions if d == "bearish")
        neutral = sum(1 for d in directions if d == "neutral")
        n = len(directions)

        alignment_score = 0.0
        if n > 0:
            alignment_score = (bullish - bearish) / n

        conflicts: list[str] = []
        ordered = [tf for tf in SUPPORTED_TFS if tf in trends]
        for i in range(len(ordered) - 1):
            a, b = ordered[i], ordered[i + 1]
            da, db = trends[a]["direction"], trends[b]["direction"]
            if da in ("bullish", "bearish") and db in ("bullish", "bearish") and da != db:
                conflicts.append(f"{a}={da} vs {b}={db}")

        higher = [tf for tf in ("1d", "4h", "1h") if tf in trends]
        higher_dir = None
        if higher:
            higher_dir = trends[higher[0]]["direction"]

        signal = "HOLD"
        confidence = 0.35
        if n >= 2 and abs(alignment_score) >= 0.6 and not conflicts:
            signal = "BUY" if alignment_score > 0 else "SELL"
            confidence = min(0.8, 0.4 + 0.15 * n)
        elif n >= 2 and abs(alignment_score) >= 0.5:
            signal = "BUY" if alignment_score > 0 else "SELL"
            confidence = 0.5
        elif conflicts:
            signal = "HOLD"
            confidence = 0.3

        skipped_tfs = [tf for tf in SUPPORTED_TFS if tf not in available]
        explanation = (
            f"MTF alignment_score={alignment_score:.2f} from {list(available.keys())}. "
            f"Bullish={bullish}, Bearish={bearish}, Neutral={neutral}. "
            f"Conflicts={conflicts or 'none'}. "
            f"Skipped (no data): {skipped_tfs or 'none'}. "
            "Score is directional agreement only, not probability of profit."
        )

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,
            confidence=round(confidence, 3),
            explanation=explanation,
            supporting_indicators={
                "alignment_score": round(alignment_score, 3),
                "trends": trends,
                "conflicts": conflicts,
                "available_timeframes": list(available.keys()),
                "skipped_timeframes": skipped_tfs,
                "higher_tf_direction": higher_dir,
                "n_timeframes": n,
            },
            timeframe=primary_interval,
            input_summary={
                "symbol": symbol,
                "available_tfs": list(available.keys()),
                "skipped_tfs": skipped_tfs,
            },
        )
