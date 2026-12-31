"""Order Flow & Liquidity Intelligence Agent.

Uses actual order-book, spread, volume, funding rate and open interest when present.
Clearly labels inferred vs observed evidence. Never fabricates book levels.
"""

from __future__ import annotations

from typing import Any

from .base import AgentResult, BaseAgent


class OrderFlowLiquidityAgent(BaseAgent):
    agent_id = "order_flow"
    agent_name = "Order Flow & Liquidity Intelligence"
    weight = 0.10

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        if not asset:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No asset provided for order-flow analysis",
            )

        symbol = asset.get("symbol") or asset.get("id") or "unknown"
        market = (asset.get("market") or kwargs.get("market") or "spot").lower()
        order_book = asset.get("order_book") or kwargs.get("order_book") or {}
        funding = asset.get("funding_rate")
        open_interest = asset.get("open_interest")
        volume_24h = asset.get("volume_24h_usd") or asset.get("total_volume")
        ohlcv = asset.get("ohlcv") or {}
        volumes = list(ohlcv.get("volumes") or [])

        evidence: list[str] = []
        inferred: list[str] = []
        observed: list[str] = []
        issues: list[str] = []

        imbalance = None
        spread_bps = order_book.get("spread_bps")
        bid_vol = None
        ask_vol = None

        bids = order_book.get("bids") or []
        asks = order_book.get("asks") or []
        if bids and asks:
            try:
                bid_vol = sum(float(b[1]) for b in bids[:10] if len(b) >= 2)
                ask_vol = sum(float(a[1]) for a in asks[:10] if len(a) >= 2)
                total = bid_vol + ask_vol
                if total > 0:
                    imbalance = (bid_vol - ask_vol) / total
                    observed.append(f"book_imbalance={imbalance:.3f}")
                    observed.append(f"bid_vol_top10={bid_vol:.4f}")
                    observed.append(f"ask_vol_top10={ask_vol:.4f}")
            except (TypeError, ValueError, IndexError):
                issues.append("order_book_parse_error")
        else:
            issues.append("no_order_book")

        if spread_bps is not None:
            observed.append(f"spread_bps={spread_bps}")
            if float(spread_bps) > 20:
                issues.append("wide_spread")
        else:
            issues.append("no_spread")

        if volumes and len(volumes) >= 10:
            recent = float(sum(volumes[-5:])) / 5
            older = float(sum(volumes[-10:-5])) / 5 if len(volumes) >= 10 else recent
            if older > 0:
                vol_ratio = recent / older
                observed.append(f"volume_ratio_recent_vs_prior={vol_ratio:.2f}")
                if vol_ratio > 2.0:
                    evidence.append("volume_surge")
                elif vol_ratio < 0.5:
                    evidence.append("volume_dryup")
        else:
            issues.append("no_volume_series")

        if volume_24h is not None:
            observed.append(f"volume_24h={volume_24h}")

        if market in ("futures", "usdtm", "perp"):
            if funding is not None:
                try:
                    fr = float(funding)
                    observed.append(f"funding_rate={fr}")
                    if abs(fr) > 0.001:
                        evidence.append("elevated_funding")
                except (TypeError, ValueError):
                    issues.append("funding_parse_error")
            else:
                issues.append("no_funding_rate")

            if open_interest is not None:
                observed.append(f"open_interest={open_interest}")
            else:
                issues.append("no_open_interest")
        else:
            if funding is not None or open_interest is not None:
                inferred.append("funding/OI present but market is not futures — ignored for signal")

        signal = "HOLD"
        confidence = 0.3
        if imbalance is not None and abs(imbalance) >= 0.25:
            signal = "BUY" if imbalance > 0 else "SELL"
            confidence = min(0.65, 0.4 + abs(imbalance) * 0.4)
            evidence.append("order_book_imbalance_directional")
        if market in ("futures", "usdtm", "perp") and funding is not None:
            try:
                fr = float(funding)
                if fr > 0.0015 and signal == "BUY":
                    confidence = max(0.25, confidence - 0.15)
                    evidence.append("funding_crowded_long_caution")
                elif fr < -0.0015 and signal == "SELL":
                    confidence = max(0.25, confidence - 0.15)
                    evidence.append("funding_crowded_short_caution")
            except (TypeError, ValueError):
                pass

        if "no_order_book" in issues and "no_volume_series" in issues:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation=f"No order-book or volume series for {symbol}. Cannot assess liquidity.",
                supporting_indicators={"issues": issues, "observed": observed, "inferred": inferred},
                input_summary={"symbol": symbol, "market": market},
            )

        explanation = (
            f"Order-flow for {symbol} ({market}). "
            f"Observed: {observed or 'none'}. "
            f"Inferred (not used as hard evidence): {inferred or 'none'}. "
            f"Issues: {issues or 'none'}. "
            "Imbalance is top-of-book only; not full depth liquidity map."
        )

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,
            confidence=round(confidence, 3),
            explanation=explanation,
            supporting_indicators={
                "imbalance": imbalance,
                "spread_bps": spread_bps,
                "bid_vol_top10": bid_vol,
                "ask_vol_top10": ask_vol,
                "funding_rate": funding,
                "open_interest": open_interest,
                "observed": observed,
                "inferred": inferred,
                "issues": issues,
                "evidence": evidence,
            },
            input_summary={"symbol": symbol, "market": market},
        )
