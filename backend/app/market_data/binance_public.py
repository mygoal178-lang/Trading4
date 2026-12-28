"""Binance PUBLIC market-data adapter for Spot and USDT-M Futures.

Uses only unauthenticated endpoints. NEVER places orders. NEVER requires API keys.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Literal

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from ..config import settings
from ..core.exceptions import MarketDataError

logger = logging.getLogger("groktrade.binance")

MarketType = Literal["spot", "futures"]

SPOT_BASE = "https://api.binance.com"
FUTURES_BASE = "https://fapi.binance.com"

VALID_INTERVALS = {
    "1m", "3m", "5m", "15m", "30m",
    "1h", "2h", "4h", "6h", "8h", "12h",
    "1d", "3d", "1w", "1M",
}


def to_binance_symbol(symbol: str) -> str:
    s = (symbol or "").strip().upper().replace("-", "").replace("_", "").replace("/", "")
    if not s:
        raise MarketDataError("Empty symbol")
    if s.endswith(("USDT", "USDC", "BUSD")) and len(s) >= 6:
        return s
    if s in ("USDT", "USDC"):
        raise MarketDataError("Quote asset is not a base symbol")
    return f"{s}USDT"


class BinancePublicClient:
    def __init__(self) -> None:
        self.spot_base = (settings.binance_api_base or SPOT_BASE).rstrip("/")
        self.futures_base = getattr(settings, "binance_futures_base", FUTURES_BASE).rstrip("/")
        self._exchange_cache: dict[str, dict[str, Any]] = {}
        self._cache_ttl = 600
        self._lock = asyncio.Lock()

    def _base(self, market: MarketType) -> str:
        return self.futures_base if market == "futures" else self.spot_base

    def _headers(self) -> dict[str, str]:
        return {"Accept": "application/json", "User-Agent": "GrokTradeAI/2.0 (public-market-data)"}

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        reraise=True,
    )
    async def _get(self, base: str, path: str, params: dict[str, Any] | None = None) -> Any:
        timeout = httpx.Timeout(25.0, connect=10.0)
        url = f"{base}{path}"
        async with httpx.AsyncClient(timeout=timeout, headers=self._headers()) as client:
            response = await client.get(url, params=params or {})
            if response.status_code == 429:
                raise MarketDataError("Binance rate limit (429)")
            if response.status_code == 418:
                raise MarketDataError("Binance IP ban (418) — back off")
            if response.status_code >= 400:
                detail = response.text[:300]
                raise MarketDataError(f"Binance HTTP {response.status_code}: {detail}")
            return response.json()

    async def ping(self, market: MarketType = "spot") -> bool:
        try:
            path = "/fapi/v1/ping" if market == "futures" else "/api/v3/ping"
            await self._get(self._base(market), path)
            return True
        except Exception as exc:
            logger.warning("Binance %s ping failed: %s", market, exc)
            return False

    async def get_exchange_info(self, market: MarketType = "spot", force: bool = False) -> dict[str, Any]:
        async with self._lock:
            cached = self._exchange_cache.get(market)
            if cached and not force and (time.time() - cached["fetched_at"]) < self._cache_ttl:
                return cached["data"]

        path = "/fapi/v1/exchangeInfo" if market == "futures" else "/api/v3/exchangeInfo"
        raw = await self._get(self._base(market), path)
        symbols_raw = raw.get("symbols") or []
        pairs: list[dict[str, Any]] = []
        for s in symbols_raw:
            status = s.get("status") or s.get("contractStatus") or ""
            if status not in ("TRADING",):
                continue
            if s.get("quoteAsset") != "USDT":
                continue
            if market == "spot":
                perms = s.get("permissions") or []
                if perms and "SPOT" not in perms:
                    continue
            if market == "futures":
                ctype = (s.get("contractType") or "").upper()
                if ctype and ctype not in ("PERPETUAL",):
                    continue
            filters = {f["filterType"]: f for f in (s.get("filters") or [])}
            price_f = filters.get("PRICE_FILTER", {})
            lot_f = filters.get("LOT_SIZE", {})
            notional = filters.get("NOTIONAL") or filters.get("MIN_NOTIONAL") or {}
            pairs.append({
                "symbol": s.get("symbol"),
                "base_asset": s.get("baseAsset"),
                "quote_asset": s.get("quoteAsset"),
                "status": status,
                "tick_size": price_f.get("tickSize"),
                "step_size": lot_f.get("stepSize"),
                "min_qty": lot_f.get("minQty"),
                "min_notional": notional.get("minNotional") or notional.get("notional"),
                "contract_type": s.get("contractType"),
                "market": market,
            })

        data = {
            "market": market,
            "count": len(pairs),
            "symbols": pairs,
            "provider": "binance_public",
            "trading": False,
        }
        async with self._lock:
            self._exchange_cache[market] = {"data": data, "fetched_at": time.time()}
        logger.info("Cached %s exchangeInfo: %s USDT pairs", market, len(pairs))
        return data

    async def list_usdt_symbols(self, market: MarketType = "spot") -> list[str]:
        info = await self.get_exchange_info(market)
        return [p["symbol"] for p in info.get("symbols") or []]

    async def get_klines(
        self,
        symbol: str,
        interval: str = "1h",
        limit: int = 200,
        market: MarketType = "spot",
    ) -> list[dict[str, Any]]:
        pair = to_binance_symbol(symbol)
        if interval not in VALID_INTERVALS:
            raise MarketDataError(f"Invalid interval '{interval}'. Allowed: {sorted(VALID_INTERVALS)}")
        limit = max(1, min(int(limit), 1500 if market == "futures" else 1000))
        path = "/fapi/v1/klines" if market == "futures" else "/api/v3/klines"
        raw = await self._get(self._base(market), path, {"symbol": pair, "interval": interval, "limit": limit})
        if not isinstance(raw, list):
            raise MarketDataError("Unexpected klines response")
        candles: list[dict[str, Any]] = []
        for row in raw:
            candles.append({
                "open_time": int(row[0]),
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "volume": float(row[5]),
                "close_time": int(row[6]),
                "quote_volume": float(row[7]),
                "trades": int(row[8]) if len(row) > 8 else 0,
            })
        return candles

    async def get_depth(self, symbol: str, limit: int = 20, market: MarketType = "spot") -> dict[str, Any]:
        pair = to_binance_symbol(symbol)
        if limit not in {5, 10, 20, 50, 100, 500, 1000}:
            limit = 20
        path = "/fapi/v1/depth" if market == "futures" else "/api/v3/depth"
        raw = await self._get(self._base(market), path, {"symbol": pair, "limit": limit})
        bids = [[float(p), float(q)] for p, q in (raw.get("bids") or [])]
        asks = [[float(p), float(q)] for p, q in (raw.get("asks") or [])]
        best_bid = bids[0][0] if bids else None
        best_ask = asks[0][0] if asks else None
        mid = spread = spread_bps = None
        if best_bid is not None and best_ask is not None and best_bid > 0:
            mid = (best_bid + best_ask) / 2
            spread = best_ask - best_bid
            spread_bps = (spread / mid) * 10_000 if mid else None
        return {
            "symbol": pair, "market": market, "last_update_id": raw.get("lastUpdateId"),
            "bids": bids, "asks": asks, "best_bid": best_bid, "best_ask": best_ask,
            "mid": mid, "spread": spread,
            "spread_bps": round(spread_bps, 4) if spread_bps is not None else None,
            "bid_depth_base": sum(q for _, q in bids), "ask_depth_base": sum(q for _, q in asks),
            "levels": limit, "provider": "binance_public",
        }

    async def get_ticker_24h(self, symbol: str | None = None, market: MarketType = "spot") -> dict[str, Any] | list[dict[str, Any]]:
        path = "/fapi/v1/ticker/24hr" if market == "futures" else "/api/v3/ticker/24hr"
        params: dict[str, Any] = {}
        if symbol:
            params["symbol"] = to_binance_symbol(symbol)
        raw = await self._get(self._base(market), path, params or None)

        def _norm(r: dict) -> dict[str, Any]:
            return {
                "symbol": r.get("symbol"),
                "price": float(r["lastPrice"]) if r.get("lastPrice") is not None else None,
                "price_change_pct": float(r["priceChangePercent"]) if r.get("priceChangePercent") is not None else None,
                "high": float(r["highPrice"]) if r.get("highPrice") is not None else None,
                "low": float(r["lowPrice"]) if r.get("lowPrice") is not None else None,
                "volume": float(r["volume"]) if r.get("volume") is not None else None,
                "quote_volume": float(r["quoteVolume"]) if r.get("quoteVolume") is not None else None,
                "market": market, "provider": "binance_public",
            }

        if isinstance(raw, list):
            return [_norm(r) for r in raw if str(r.get("symbol", "")).endswith("USDT")]
        return _norm(raw)

    async def get_funding_rate(self, symbol: str) -> dict[str, Any]:
        pair = to_binance_symbol(symbol)
        raw = await self._get(self.futures_base, "/fapi/v1/premiumIndex", {"symbol": pair})
        return {
            "symbol": pair,
            "mark_price": float(raw["markPrice"]) if raw.get("markPrice") is not None else None,
            "index_price": float(raw["indexPrice"]) if raw.get("indexPrice") is not None else None,
            "last_funding_rate": float(raw["lastFundingRate"]) if raw.get("lastFundingRate") is not None else None,
            "next_funding_time": raw.get("nextFundingTime"),
            "market": "futures", "provider": "binance_public",
        }

    async def get_open_interest(self, symbol: str) -> dict[str, Any]:
        pair = to_binance_symbol(symbol)
        raw = await self._get(self.futures_base, "/fapi/v1/openInterest", {"symbol": pair})
        return {
            "symbol": pair,
            "open_interest": float(raw["openInterest"]) if raw.get("openInterest") is not None else None,
            "market": "futures",
            "provider": "binance_public",
        }

    async def health(self) -> dict[str, Any]:
        spot_ok = await self.ping("spot")
        fut_ok = await self.ping("futures")
        any_ok = spot_ok or fut_ok
        return {
            "provider": "binance_public",
            "base_url": self.spot_base,
            "status": "healthy" if any_ok else "unavailable",
            "healthy": any_ok,
            "spot": {"base_url": self.spot_base, "healthy": spot_ok},
            "futures": {"base_url": self.futures_base, "healthy": fut_ok},
            "auth_required": False,
            "trading_enabled": False,
        }


binance_public = BinancePublicClient()
