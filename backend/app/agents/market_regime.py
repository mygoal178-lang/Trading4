"""Market Regime Detection Agent.

Detects trending, ranging, high-volatility and low-volatility regimes.
Uses ADX, ATR, Bollinger bandwidth and price structure. Never invents data.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from ..indicators.technical import atr, ema
from .base import AgentResult, BaseAgent


def _adx_proxy(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> float | None:
    """Simplified ADX proxy from true-range and directional movement."""
    n = min(len(highs), len(lows), len(closes))
    if n < period + 2:
        return None
    h = np.array(highs[-n:], dtype=float)
    l = np.array(lows[-n:], dtype=float)
    c = np.array(closes[-n:], dtype=float)
    up = h[1:] - h[:-1]
    down = l[:-1] - l[1:]
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    if len(tr) < period:
        return None
    atr_v = float(np.mean(tr[-period:]))
    if atr_v <= 0:
        return None
    plus_di = 100.0 * float(np.mean(plus_dm[-period:])) / atr_v
    minus_di = 100.0 * float(np.mean(minus_dm[-period:])) / atr_v
    dx = 100.0 * abs(plus_di - minus_di) / max(plus_di + minus_di, 1e-9)
    return float(dx)


def _bollinger_bandwidth(closes: list[float], period: int = 20, num_std: float = 2.0) -> float | None:
    if len(closes) < period:
        return None
    arr = np.array(closes[-period:], dtype=float)
    mid = float(np.mean(arr))
    std = float(np.std(arr, ddof=0))
    if mid <= 0:
        return None
    upper = mid + num_std * std
    lower = mid - num_std * std
    return (upper - lower) / mid


class MarketRegimeAgent(BaseAgent):
    agent_id = "market_regime"
    agent_name = "Market Regime Detection"
    weight = 0.08

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        if not asset:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No asset provided for regime detection",
            )

        symbol = asset.get("symbol") or asset.get("id") or "unknown"
        ohlcv = asset.get("ohlcv") or {}
        closes = list(ohlcv.get("closes") or asset.get("sparkline_7d") or [])
        highs = list(ohlcv.get("highs") or [])
        lows = list(ohlcv.get("lows") or [])
        interval = ohlcv.get("interval") or kwargs.get("interval") or "1h"

        if len(closes) < 30:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation=f"Insufficient closes ({len(closes)}) for regime detection on {symbol}",
                input_summary={"symbol": symbol, "closes_len": len(closes)},
                timeframe=interval,
            )

        if len(highs) < 20 or len(lows) < 20:
            highs = closes
            lows = closes

        adx = _adx_proxy(highs, lows, closes, 14)
        atr_val = atr(highs, lows, closes, 14)
        atr_pct = (atr_val / closes[-1] * 100.0) if atr_val and closes[-1] else None
        bb_bw = _bollinger_bandwidth(closes, 20)
        e20 = ema(closes, 20)
        e50 = ema(closes, 50)

        regime = "ranging"
        transition_risk = "low"
        confidence = 0.45
        evidence: list[str] = []

        if adx is not None:
            evidence.append(f"ADX_proxy={adx:.1f}")
            if adx >= 25:
                regime = "trending"
                confidence = 0.6
            elif adx < 18:
                regime = "ranging"
                confidence = 0.55

        if atr_pct is not None:
            evidence.append(f"ATR%={atr_pct:.3f}")
            if atr_pct >= 3.0:
                if regime == "trending":
                    regime = "high_volatility_trending"
                else:
                    regime = "high_volatility"
                confidence = min(0.75, confidence + 0.1)
            elif atr_pct <= 0.8:
                if regime == "ranging":
                    regime = "low_volatility_ranging"
                else:
                    regime = "low_volatility"
                confidence = min(0.7, confidence + 0.05)

        if bb_bw is not None:
            evidence.append(f"BB_bandwidth={bb_bw:.4f}")
            if bb_bw < 0.02 and regime in ("ranging", "low_volatility_ranging"):
                regime = "low_volatility_ranging"
                confidence = min(0.72, confidence + 0.05)
            elif bb_bw > 0.08:
                transition_risk = "elevated"
                evidence.append("wide_bands_possible_breakout")

        if e20 is not None and e50 is not None:
            slope = (e20 - e50) / max(abs(e50), 1e-9)
            evidence.append(f"ema20_vs_50_slope={slope:.5f}")
            if abs(slope) > 0.01 and regime.startswith("ranging"):
                transition_risk = "possible_trend_start"
                evidence.append("EMA separation suggests potential regime transition")

        signal = "HOLD"
        if "trending" in regime:
            if e20 is not None and e50 is not None and e20 > e50:
                signal = "BUY"
            elif e20 is not None and e50 is not None and e20 < e50:
                signal = "SELL"

        explanation = (
            f"Regime={regime} on {interval}. Transition risk={transition_risk}. "
            f"Evidence: {'; '.join(evidence)}. "
            "Regime label is descriptive; not a standalone trade recommendation."
        )

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,
            confidence=round(confidence, 3),
            explanation=explanation,
            supporting_indicators={
                "regime": regime,
                "transition_risk": transition_risk,
                "adx_proxy": adx,
                "atr": atr_val,
                "atr_pct": atr_pct,
                "bollinger_bandwidth": bb_bw,
                "ema_20": e20,
                "ema_50": e50,
                "evidence": evidence,
            },
            timeframe=interval,
            input_summary={"symbol": symbol, "closes_len": len(closes), "interval": interval},
        )
