"""News & Fundamental Intelligence Agent.

Configurable legitimate news provider. Returns INSUFFICIENT_DATA when
provider is unavailable. Never fabricates headlines or calendar events.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from ..config import settings
from .base import AgentResult, BaseAgent

logger = logging.getLogger("groktrade.agents.news")


class NewsFundamentalAgent(BaseAgent):
    agent_id = "news_fundamental"
    agent_name = "News & Fundamental Intelligence"
    weight = 0.05

    async def analyze(self, market_data: dict[str, Any], **kwargs: Any) -> AgentResult:
        asset = kwargs.get("asset") or (market_data.get("assets") or [None])[0]
        symbol = (asset or {}).get("symbol") or (asset or {}).get("id") or kwargs.get("symbol") or "unknown"
        market = ((asset or {}).get("market") or kwargs.get("market") or "crypto").lower()

        news_items = kwargs.get("news_items") or (asset or {}).get("news_items") or []
        provider = kwargs.get("news_provider") or getattr(settings, "news_provider", "") or ""

        if not news_items and provider:
            news_items = await self._fetch_news(symbol, market, provider)

        if not news_items:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation=(
                    f"No news provider data available for {symbol}. "
                    "Set NEWS_PROVIDER / NEWS_API_KEY or pass news_items. "
                    "INSUFFICIENT_DATA — no fabricated headlines or calendar events."
                ),
                supporting_indicators={
                    "provider": provider or None,
                    "items_count": 0,
                    "status": "INSUFFICIENT_DATA",
                },
                input_summary={"symbol": symbol, "market": market},
            )

        now = datetime.now(timezone.utc)
        scored: list[dict[str, Any]] = []
        for item in news_items[:20]:
            if not isinstance(item, dict):
                continue
            title = item.get("title") or item.get("headline")
            source = item.get("source") or item.get("publisher") or "unknown"
            ts = item.get("published_at") or item.get("timestamp")
            relevance = float(item.get("relevance") or 0.5)
            if not title:
                continue
            age_hours = None
            if ts:
                try:
                    if isinstance(ts, (int, float)):
                        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
                    else:
                        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                    age_hours = (now - dt).total_seconds() / 3600.0
                except Exception:
                    age_hours = None
            scored.append({
                "title": title[:200],
                "source": source,
                "age_hours": age_hours,
                "relevance": relevance,
                "sentiment_hint": item.get("sentiment"),
            })

        if not scored:
            return AgentResult(
                agent_id=self.agent_id,
                agent_name=self.agent_name,
                status="skipped",
                signal="INSUFFICIENT_DATA",
                explanation="News payload present but no usable items with titles.",
                supporting_indicators={"items_count": 0},
                input_summary={"symbol": symbol},
            )

        sentiments = [s.get("sentiment_hint") for s in scored if s.get("sentiment_hint")]
        bullish = sum(1 for s in sentiments if str(s).lower() in ("positive", "bullish", "up"))
        bearish = sum(1 for s in sentiments if str(s).lower() in ("negative", "bearish", "down"))

        signal = "HOLD"
        confidence = 0.25
        if sentiments and (bullish + bearish) >= 2:
            if bullish > bearish * 1.5:
                signal = "BUY"
                confidence = 0.4
            elif bearish > bullish * 1.5:
                signal = "SELL"
                confidence = 0.4

        recent = [s for s in scored if s.get("age_hours") is not None and s["age_hours"] < 24]
        explanation = (
            f"News items={len(scored)} (last 24h={len(recent)}) for {symbol}. "
            f"Provider sentiment votes: bullish={bullish}, bearish={bearish}. "
            "Only provider-supplied fields used; no invented calendar or headlines."
        )

        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.agent_name,
            signal=signal,
            confidence=round(confidence, 3),
            explanation=explanation,
            supporting_indicators={
                "items_count": len(scored),
                "recent_24h": len(recent),
                "bullish_votes": bullish,
                "bearish_votes": bearish,
                "sample_headlines": [s["title"] for s in scored[:5]],
                "sources": list({s["source"] for s in scored}),
            },
            input_summary={"symbol": symbol, "market": market, "provider": provider or "injected"},
        )

    async def _fetch_news(self, symbol: str, market: str, provider: str) -> list[dict[str, Any]]:
        api_key = getattr(settings, "news_api_key", "") or ""
        if not api_key:
            return []
        try:
            if provider.lower() in ("newsapi", "newsapi.org"):
                q = symbol.replace("USDT", "").replace("USD", "")
                url = "https://newsapi.org/v2/everything"
                params = {"q": q, "pageSize": 10, "sortBy": "publishedAt", "apiKey": api_key}
                async with httpx.AsyncClient(timeout=8.0) as client:
                    r = await client.get(url, params=params)
                    if r.status_code != 200:
                        logger.warning("NewsAPI status %s", r.status_code)
                        return []
                    data = r.json()
                    articles = data.get("articles") or []
                    return [
                        {
                            "title": a.get("title"),
                            "source": (a.get("source") or {}).get("name"),
                            "published_at": a.get("publishedAt"),
                            "relevance": 0.5,
                        }
                        for a in articles
                        if a.get("title")
                    ]
            logger.info("News provider %s not implemented; returning empty", provider)
            return []
        except Exception as exc:
            logger.warning("News fetch failed: %s", exc)
            return []
