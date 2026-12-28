"""Market data collector with retry, stale detection, and optional Supabase persistence."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from ..config import settings
from ..core.exceptions import MarketDataError
from ..database import persist_market_snapshot

logger = logging.getLogger("groktrade.market")

COINGECKO_MARKETS_URL = "https://api.coingecko.com/api/v3/coins/markets"


class MarketDataService:
    def __init__(self) -> None:
        self.assets: list[dict[str, Any]] = []
        self.last_updated: str | None = None
        self.last_error: str | None = None
        self.last_success_at: datetime | None = None
        self._lock = asyncio.Lock()

    def _headers(self) -> dict[str, str]:
        headers = {"accept": "application/json"}
        if settings.coingecko_demo_api_key:
            headers["x-cg-demo-api-key"] = settings.coingecko_demo_api_key
        return headers

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        reraise=True,
    )
    async def _fetch_raw(self) -> list[dict[str, Any]]:
        params = {
            "vs_currency": "usd",
            "order": "market_cap_desc",
            "per_page": min(max(settings.top_asset_count, 1), 50),
            "page": 1,
            "sparkline": "true",
            "price_change_percentage": "24h",
        }
        timeout = httpx.Timeout(25.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout, headers=self._headers()) as client:
            response = await client.get(COINGECKO_MARKETS_URL, params=params)
            if response.status_code == 429:
                raise MarketDataError("CoinGecko rate limit (429)")
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, list):
                raise MarketDataError("Unexpected CoinGecko response shape")
            return data

    @staticmethod
    def _normalize(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized = []
        for item in raw:
            normalized.append({
                "id": item.get("id"),
                "symbol": (item.get("symbol") or "").upper(),
                "name": item.get("name"),
                "image": item.get("image"),
                "rank": item.get("market_cap_rank"),
                "price_usd": item.get("current_price"),
                "market_cap_usd": item.get("market_cap"),
                "volume_24h_usd": item.get("total_volume"),
                "change_24h_pct": item.get("price_change_percentage_24h"),
                "high_24h_usd": item.get("high_24h"),
                "low_24h_usd": item.get("low_24h"),
                "sparkline_7d": (item.get("sparkline_in_7d") or {}).get("price", []),
                "provider_updated_at": item.get("last_updated"),
            })
        return normalized

    def _is_stale(self) -> bool:
        if self.last_success_at is None:
            return True
        age = (datetime.now(timezone.utc) - self.last_success_at).total_seconds()
        return age > settings.stale_data_seconds

    def _status(self) -> str:
        if not self.assets:
            return "waiting" if self.last_error is None else "unavailable"
        if self._is_stale():
            return "stale"
        if self.last_error:
            return "degraded"
        return "live"

    async def refresh(self) -> list[dict[str, Any]]:
        try:
            raw = await self._fetch_raw()
            normalized = self._normalize(raw)
            if not normalized:
                raise MarketDataError("Empty asset list from provider")

            updated = datetime.now(timezone.utc)
            async with self._lock:
                self.assets = normalized
                self.last_updated = updated.isoformat()
                self.last_success_at = updated
                self.last_error = None

            # Best-effort persistence; never blocks the feed
            try:
                await persist_market_snapshot(normalized, collected_at=self.last_updated)
            except Exception:
                logger.exception("Snapshot persistence failed (non-fatal)")

            return normalized
        except Exception as exc:
            message = str(exc)
            logger.exception("Market refresh failed")
            async with self._lock:
                self.last_error = message
            raise MarketDataError(message) from exc

    async def snapshot(self) -> dict[str, Any]:
        async with self._lock:
            return {
                "assets": list(self.assets),
                "count": len(self.assets),
                "updated_at": self.last_updated,
                "status": self._status(),
                "error": self.last_error,
                "stale": self._is_stale(),
            }

    async def set_error(self, message: str) -> None:
        async with self._lock:
            self.last_error = message

    async def health(self) -> dict[str, Any]:
        snap = await self.snapshot()
        status = snap["status"]
        healthy = status == "live"
        return {
            "status": status,
            "healthy": healthy,
            "assets_loaded": snap["count"],
            "updated_at": snap["updated_at"],
            "stale": snap["stale"],
            "error": snap["error"],
            "provider": "coingecko",
        }


market_data_service = MarketDataService()
