from __future__ import annotations

from typing import Any

from .base import AgentResult, BaseAgent


class LiquidityAnalystAgent(BaseAgent):
    agent_id = "liquidity_analyst"
    agent_name = "Liquidity Analyst"
    weight = 0.10

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        assets = market_data.get("assets") or []

        if asset and asset.get("order_book"):
            book = asset["order_book"]
            spread_bps = book.get("spread_bps")
            bid_depth = book.get("bid_depth_base") or 0
            ask_depth = book.get("ask_depth_base") or 0
            thin = (spread_bps is not None and spread_bps > 15) or (bid_depth + ask_depth) < 1

            signal = "NO_TRADE" if thin else "HOLD"
            confidence = 0.55 if thin else 0.4
            explanation = (
                f"Binance public book: spread={spread_bps} bps, "
                f"bid_depth={bid_depth:.4f}, ask_depth={ask_depth:.4f}. "
                + ("Thin / wide spread — caution." if thin else "Book looks tradeable for small size.")
            )
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                signal=signal,  # type: ignore
                confidence=round(confidence, 3),
                explanation=explanation,
                supporting_indicators={
                    "spread_bps": spread_bps,
                    "best_bid": book.get("best_bid"),
                    "best_ask": book.get("best_ask"),
                    "bid_depth_base": bid_depth,
                    "ask_depth_base": ask_depth,
                    "order_book_source": "binance_public",
                },
                input_summary={"symbol": asset.get("symbol")},
                timeframe="book",
            )

        if not asset and not assets:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="No assets available",
            )

        if asset:
            vol = asset.get("volume_24h_usd") or 0
            mcap = asset.get("market_cap_usd") or 1
            turnover = vol / mcap if mcap else 0
            thin = vol < 1_000_000
            signal = "NO_TRADE" if thin else "HOLD"
            confidence = 0.5 if thin else 0.35
            explanation = (
                f"Proxy liquidity via 24h volume ${vol:,.0f}. "
                + ("Thin liquidity — elevated slippage risk." if thin else "Adequate volume for paper sizing.")
                + " Order book not attached for this run."
            )
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                signal=signal,  # type: ignore
                confidence=round(confidence, 3),
                explanation=explanation,
                supporting_indicators={
                    "volume_24h_usd": vol,
                    "turnover": turnover,
                    "thin_liquidity": thin,
                    "order_book": None,
                    "note": "order_book_unavailable",
                },
                input_summary={"symbol": asset.get("symbol")},
                timeframe="24h",
            )

        thin_count = sum(1 for a in assets if (a.get("volume_24h_usd") or 0) < 1_000_000)
        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal="HOLD",
            confidence=0.3,
            explanation=f"{thin_count}/{len(assets)} assets below $1M 24h volume proxy threshold.",
            supporting_indicators={"thin_count": thin_count, "assets": len(assets), "order_book": None},
            timeframe="24h",
        )
