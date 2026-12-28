"""Binance PUBLIC market-data adapter for Spot and USDT-M Futures.

Uses only unauthenticated endpoints. NEVER places orders. NEVER requires API keys.

Spot traffic prefers https://data-api.binance.vision which is not geo-blocked
(api.binance.com / fapi.binance.com return HTTP 451 from many cloud regions
including Vercel). When futures is blocked, methods fall back to spot data
so the UI still works for research.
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

# data-api.binance.vision is the public market-data mirror and is reachable from
# restricted regions where api.binance.com returns HTTP 451.
SPOT_BASE = "https://data-api.binance.vision"
SPOT_FALLBACKS = (
    "https://data-api.binance.vision",
    "https://api.binance.com",
    "https://api1.binance.com",
    "https://api2.binance.com",
    "https://api3.binance.com",
)
FUTURES_BASE = "https://fapi.binance.com"
FUTURES_FALLBACKS = (
    "https://fapi.binance.com",
    "https://fapi1.binance.com",
    "https://fapi2.binance.com",
    "https://fapi3.binance.com",
)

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


def _is_geo_error(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return "451" in msg or "restricted location" in msg or "geo-block" in msg


class BinancePublicClient:
    def __init__(self) -> None:
        configured = (settings.binance_api_base or "").rstrip("/")
        # Prefer unrestricted public data host unless user explicitly set another base
        if not configured or configured in ("https://api.binance.com", "http://api.binance.com"):
            self.spot_base = SPOT_BASE
        else:
            self.spot_base = configured
        self.futures_base = getattr(settings, "binance_futures_base", FUTURES_BASE).rstrip("/")
        self._exchange_cache: dict[str, dict[str, Any]] = {}
        self._cache_ttl = 600
        self._lock = asyncio.Lock()
        self._spot_working_base: str | None = None
        self._futures_blocked: bool | None = None  # None=unknown, True=blocked, False=ok

    def _base(self, market: MarketType) -> str:
        if market == "futures":
            return self.futures_base
        return self._spot_working_base or self.spot_base

    def _headers(self) -> dict[str, str]:
        return {"Accept": "application/json", "User-Agent": "GrokTradeAI/2.0 (public-market-data)"}

    def _is_geo_block(self, status: int, body: str) -> bool:
        if status == 451:
            return True
        lower = (body or "").lower()
        return "restricted location" in lower or "eligibility" in lower

    async def _get_once(self, base: str, path: str, params: dict[str, Any] | None = None) -> Any:
        timeout = httpx.Timeout(25.0, connect=10.0)
        url = f"{base}{path}"
        async with httpx.AsyncClient(timeout=timeout, headers=self._headers(), follow_redirects=False) as client:
            response = await client.get(url, params=params or {})
            # fapi1/2/3 redirect to marketing page when blocked
            if response.status_code in (301, 302, 303, 307, 308):
                raise MarketDataError("Binance HTTP 451: restricted location (geo-block)")
            if response.status_code == 429:
                raise MarketDataError("Binance rate limit (429)")
            if response.status_code == 418:
                raise MarketDataError("Binance IP ban (418) — back off")
            if self._is_geo_block(response.status_code, response.text):
                raise MarketDataError(
                    f"Binance HTTP {response.status_code}: restricted location (geo-block)"
                )
            if response.status_code >= 400:
                detail = response.text[:300]
                raise MarketDataError(f"Binance HTTP {response.status_code}: {detail}")
            return response.json()

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=1, min=1, max=6),
        reraise=True,
    )
    async def _get(self, base: str, path: str, params: dict[str, Any] | None = None) -> Any:
        """GET with automatic fallback across hosts when geo-blocked."""
        is_futures = base == self.futures_base or "/fapi/" in path

        if is_futures:
            # If we already know futures is blocked, fail fast so callers can fall back to spot
            if self._futures_blocked is True:
                raise MarketDataError("Binance HTTP 451: restricted location (geo-block)")

            candidates: list[str] = []
            if self.futures_base not in candidates:
                candidates.append(self.futures_base)
            for host in FUTURES_FALLBACKS:
                if host not in candidates:
                    candidates.append(host)

            last_error: Exception | None = None
            for host in candidates:
                try:
                    data = await self._get_once(host, path, params)
                    self._futures_blocked = False
                    self.futures_base = host
                    return data
                except MarketDataError as exc:
                    last_error = exc
                    if _is_geo_error(exc):
                        logger.warning("Binance futures host %s geo-blocked", host)
                        continue
                    raise
                except (httpx.HTTPError, httpx.TimeoutException) as exc:
                    last_error = exc
                    logger.warning("Binance futures host %s failed: %s", host, exc)
                    continue

            self._futures_blocked = True
            if last_error:
                raise MarketDataError(
                    f"Binance futures unreachable from this region. Last error: {last_error}"
                ) from last_error
            raise MarketDataError("Binance futures unreachable")

        # Spot: try working base first, then fallbacks
        candidates = []
        if self._spot_working_base:
            candidates.append(self._spot_working_base)
        if base not in candidates:
            candidates.append(base)
        for host in SPOT_FALLBACKS:
            if host not in candidates:
                candidates.append(host)

        last_error = None
        for host in candidates:
            try:
                data = await self._get_once(host, path, params)
                if host != self.spot_base:
                    logger.info("Binance spot switched to %s", host)
                self._spot_working_base = host
                self.spot_base = host
                return data
            except MarketDataError as exc:
                last_error = exc
                if _is_geo_error(exc):
                    logger.warning("Binance host %s geo-blocked, trying next", host)
                    continue
                raise
            except (httpx.HTTPError, httpx.TimeoutException) as exc:
                last_error = exc
                logger.warning("Binance host %s failed: %s", host, exc)
                continue

        if last_error:
            raise MarketDataError(
                f"Binance unreachable from this region (tried {len(candidates)} hosts). "
                f"Last error: {last_error}"
            ) from last_error
        raise MarketDataError("Binance unreachable")

    async def ping(self, market: MarketType = "spot") -> bool:
        try:
            path = "/fapi/v1/ping" if market == "futures" else "/api/v3/ping"
            await self._get(self._base(market), path)
            return True
        except Exception as exc:
            logger.warning("Binance %s ping failed: %s", market, exc)
            if market == "futures" and _is_geo_error(exc):
                self._futures_blocked = True
            return False

    async def get_exchange_info(self, market: MarketType = "spot", force: bool = False) -> dict[str, Any]:
        async with self._lock:
            cached = self._exchange_cache.get(market)
            if cached and not force and (time.time() - cached["fetched_at"]) < self._cache_ttl:
                return cached["data"]

        used_market = market
        fallback_source = None
        try:
            path = "/fapi/v1/exchangeInfo" if market == "futures" else "/api/v3/exchangeInfo"
            raw = await self._get(self._base(market), path)
        except MarketDataError as exc:
            if market == "futures" and _is_geo_error(exc):
                logger.warning("Futures exchangeInfo blocked — falling back to spot pairs")
                path = "/api/v3/exchangeInfo"
                raw = await self._get(self._base("spot"), path)
                used_market = "spot"
                fallback_source = "spot"
            else:
                raise

        symbols_raw = raw.get("symbols") or []
        pairs: list[dict[str, Any]] = []
        for s in symbols_raw:
            status = s.get("status") or s.get("contractStatus") or ""
            if status not in ("TRADING",):
                continue
            if s.get("quoteAsset") != "USDT":
                continue
            if used_market == "spot":
                perms = s.get("permissions") or []
                if perms and "SPOT" not in perms:
                    continue
            if used_market == "futures" and market == "futures":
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
                "market": market,  # keep requested market label for UI
            })

        data = {
            "market": market,
            "count": len(pairs),
            "symbols": pairs,
            "provider": "binance_public",
            "trading": False,
            "fallback_source": fallback_source,
            "note": (
                "Futures API geo-blocked from this server; serving spot USDT pairs as reference."
                if fallback_source
                else None
            ),
        }
        async with self._lock:
            self._exchange_cache[market] = {"data": data, "fetched_at": time.time()}
        logger.info("Cached %s exchangeInfo: %s USDT pairs (fallback=%s)", market, len(pairs), fallback_source)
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

        async def _fetch(mkt: MarketType) -> list[dict[str, Any]]:
            path = "/fapi/v1/klines" if mkt == "futures" else "/api/v3/klines"
            raw = await self._get(self._base(mkt), path, {"symbol": pair, "interval": interval, "limit": limit})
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

        try:
            return await _fetch(market)
        except MarketDataError as exc:
            if market == "futures" and _is_geo_error(exc):
                logger.warning("Futures klines blocked for %s — falling back to spot", pair)
                return await _fetch("spot")
            raise

    async def get_depth(self, symbol: str, limit: int = 20, market: MarketType = "spot") -> dict[str, Any]:
        pair = to_binance_symbol(symbol)
        if limit not in {5, 10, 20, 50, 100, 500, 1000}:
            limit = 20

        async def _fetch(mkt: MarketType) -> dict[str, Any]:
            path = "/fapi/v1/depth" if mkt == "futures" else "/api/v3/depth"
            raw = await self._get(self._base(mkt), path, {"symbol": pair, "limit": limit})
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
                "fallback_source": "spot" if mkt != market else None,
            }

        try:
            return await _fetch(market)
        except MarketDataError as exc:
            if market == "futures" and _is_geo_error(exc):
                logger.warning("Futures depth blocked for %s — falling back to spot", pair)
                return await _fetch("spot")
            raise

    async def get_ticker_24h(self, symbol: str | None = None, market: MarketType = "spot") -> dict[str, Any] | list[dict[str, Any]]:
        async def _fetch(mkt: MarketType) -> dict[str, Any] | list[dict[str, Any]]:
            path = "/fapi/v1/ticker/24hr" if mkt == "futures" else "/api/v3/ticker/24hr"
            params: dict[str, Any] = {}
            if symbol:
                params["symbol"] = to_binance_symbol(symbol)
            raw = await self._get(self._base(mkt), path, params or None)

            def _norm(r: dict) -> dict[str, Any]:
                return {
                    "symbol": r.get("symbol"),
                    "price": float(r["lastPrice"]) if r.get("lastPrice") is not None else None,
                    "price_change_pct": float(r["priceChangePercent"]) if r.get("priceChangePercent") is not None else None,
                    "high": float(r["highPrice"]) if r.get("highPrice") is not None else None,
                    "low": float(r["lowPrice"]) if r.get("lowPrice") is not None else None,
                    "volume": float(r["volume"]) if r.get("volume") is not None else None,
                    "quote_volume": float(r["quoteVolume"]) if r.get("quoteVolume") is not None else None,
                    "market": market,
                    "provider": "binance_public",
                    "fallback_source": "spot" if mkt != market else None,
                }

            if isinstance(raw, list):
                return [_norm(r) for r in raw if str(r.get("symbol", "")).endswith("USDT")]
            return _norm(raw)

        try:
            return await _fetch(market)
        except MarketDataError as exc:
            if market == "futures" and _is_geo_error(exc):
                logger.warning("Futures ticker blocked — falling back to spot")
                return await _fetch("spot")
            raise

    async def get_funding_rate(self, symbol: str) -> dict[str, Any]:
        pair = to_binance_symbol(symbol)
        try:
            raw = await self._get(self.futures_base, "/fapi/v1/premiumIndex", {"symbol": pair})
        except MarketDataError as exc:
            if _is_geo_error(exc):
                return {
                    "symbol": pair,
                    "mark_price": None,
                    "index_price": None,
                    "last_funding_rate": None,
                    "next_funding_time": None,
                    "market": "futures",
                    "provider": "binance_public",
                    "unavailable": True,
                    "note": "Futures API geo-blocked from this server",
                }
            raise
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
        try:
            raw = await self._get(self.futures_base, "/fapi/v1/openInterest", {"symbol": pair})
        except MarketDataError as exc:
            if _is_geo_error(exc):
                return {
                    "symbol": pair,
                    "open_interest": None,
                    "market": "futures",
                    "provider": "binance_public",
                    "unavailable": True,
                    "note": "Futures API geo-blocked from this server",
                }
            raise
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
            "futures": {
                "base_url": self.futures_base,
                "healthy": fut_ok,
                "geo_blocked": self._futures_blocked is True,
                "fallback": "spot" if self._futures_blocked else None,
            },
            "auth_required": False,
            "trading_enabled": False,
        }


binance_public = BinancePublicClient()
