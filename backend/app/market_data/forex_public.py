"""Forex market-data adapter.

Primary: FCS REST when a valid REST access key is configured.
Fallback: Yahoo Finance public chart API (no key) — always available.

Note: FCS WebSocket keys (socket plans) are NOT valid for REST history.
Use FCS_API_KEY for REST; FCS_WS_KEY is for live streaming only.

Research-only — never places orders.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from ..config import settings
from ..core.exceptions import MarketDataError

logger = logging.getLogger("groktrade.forex")

FOREX_PAIRS: dict[str, dict[str, str]] = {
    "EURUSD": {"yahoo": "EURUSD=X", "fcs": "EURUSD", "name": "Euro / US Dollar", "base": "EUR", "quote": "USD"},
    "GBPUSD": {"yahoo": "GBPUSD=X", "fcs": "GBPUSD", "name": "British Pound / US Dollar", "base": "GBP", "quote": "USD"},
    "USDJPY": {"yahoo": "USDJPY=X", "fcs": "USDJPY", "name": "US Dollar / Japanese Yen", "base": "USD", "quote": "JPY"},
    "AUDUSD": {"yahoo": "AUDUSD=X", "fcs": "AUDUSD", "name": "Australian Dollar / US Dollar", "base": "AUD", "quote": "USD"},
    "USDCAD": {"yahoo": "USDCAD=X", "fcs": "USDCAD", "name": "US Dollar / Canadian Dollar", "base": "USD", "quote": "CAD"},
    "USDCHF": {"yahoo": "USDCHF=X", "fcs": "USDCHF", "name": "US Dollar / Swiss Franc", "base": "USD", "quote": "CHF"},
    "NZDUSD": {"yahoo": "NZDUSD=X", "fcs": "NZDUSD", "name": "New Zealand Dollar / US Dollar", "base": "NZD", "quote": "USD"},
    "EURJPY": {"yahoo": "EURJPY=X", "fcs": "EURJPY", "name": "Euro / Japanese Yen", "base": "EUR", "quote": "JPY"},
    "GBPJPY": {"yahoo": "GBPJPY=X", "fcs": "GBPJPY", "name": "British Pound / Japanese Yen", "base": "GBP", "quote": "JPY"},
    "EURGBP": {"yahoo": "EURGBP=X", "fcs": "EURGBP", "name": "Euro / British Pound", "base": "EUR", "quote": "GBP"},
    "AUDJPY": {"yahoo": "AUDJPY=X", "fcs": "AUDJPY", "name": "Australian Dollar / Japanese Yen", "base": "AUD", "quote": "JPY"},
    "EURAUD": {"yahoo": "EURAUD=X", "fcs": "EURAUD", "name": "Euro / Australian Dollar", "base": "EUR", "quote": "AUD"},
    "EURCHF": {"yahoo": "EURCHF=X", "fcs": "EURCHF", "name": "Euro / Swiss Franc", "base": "EUR", "quote": "CHF"},
    "GBPAUD": {"yahoo": "GBPAUD=X", "fcs": "GBPAUD", "name": "British Pound / Australian Dollar", "base": "GBP", "quote": "AUD"},
    "XAUUSD": {"yahoo": "GC=F", "fcs": "XAUUSD", "name": "Gold / US Dollar", "base": "XAU", "quote": "USD"},
    "XAGUSD": {"yahoo": "SI=F", "fcs": "XAGUSD", "name": "Silver / US Dollar", "base": "XAG", "quote": "USD"},
}

FCS_INTERVAL_MAP: dict[str, str] = {
    "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m",
    "1h": "1h", "2h": "2h", "4h": "4h", "1d": "1D", "1w": "1W", "1M": "1M",
}

YAHOO_INTERVAL_MAP: dict[str, tuple[str, str]] = {
    "1m": ("1m", "1d"), "5m": ("5m", "5d"), "15m": ("15m", "5d"),
    "30m": ("30m", "1mo"), "1h": ("60m", "1mo"), "2h": ("60m", "1mo"),
    "4h": ("60m", "3mo"), "1d": ("1d", "1y"), "1w": ("1wk", "5y"), "1M": ("1mo", "10y"),
}

VALID_INTERVALS = set(YAHOO_INTERVAL_MAP.keys())
CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"


def to_forex_symbol(symbol: str) -> str:
    s = (symbol or "").strip().upper().replace("-", "").replace("_", "").replace("/", "").replace("=", "")
    if s.startswith("FX:"):
        s = s[3:]
    if s.endswith("X") and len(s) == 7:
        s = s[:-1]
    if s in FOREX_PAIRS:
        return s
    if len(s) >= 6:
        candidate = s[:6]
        if candidate in FOREX_PAIRS:
            return candidate
    raise MarketDataError(
        f"Unknown forex pair '{symbol}'. Supported: {', '.join(sorted(FOREX_PAIRS.keys()))}"
    )


class ForexPublicClient:
    def __init__(self) -> None:
        self._headers = {
            "User-Agent": "Mozilla/5.0 (compatible; GrokTrade/1.0; research-only)",
            "Accept": "application/json",
        }
        self._provider_used = "yahoo_finance"

    def list_pairs(self) -> list[dict[str, Any]]:
        out = []
        for sym, meta in FOREX_PAIRS.items():
            out.append({
                "symbol": sym,
                "base_asset": meta["base"],
                "quote_asset": meta["quote"],
                "name": meta["name"],
                "market": "forex",
                "status": "TRADING",
                "yahoo": meta["yahoo"],
                "fcs": meta["fcs"],
            })
        return out

    def _rest_key(self) -> str:
        # Prefer explicit REST key; WS key is often invalid for REST
        return (settings.fcs_api_key or "").strip()

    async def _klines_fcs(self, pair: str, interval: str, limit: int) -> list[dict[str, Any]]:
        key = self._rest_key()
        if not key or not settings.fcs_enabled:
            raise MarketDataError("FCS REST key not configured")
        meta = FOREX_PAIRS[pair]
        period = FCS_INTERVAL_MAP.get(interval)
        if not period:
            raise MarketDataError(f"Unsupported interval for FCS: {interval}")
        length = max(1, min(int(limit or 200), 1000))
        url = f"{settings.fcs_rest_base.rstrip('/')}/forex/history"
        params = {"symbol": meta["fcs"], "period": period, "length": length, "access_key": key}
        timeout = httpx.Timeout(25.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout, headers=self._headers, follow_redirects=True) as client:
            response = await client.get(url, params=params)
            if response.status_code >= 400:
                raise MarketDataError(f"FCS HTTP {response.status_code}: {response.text[:200]}")
            data = response.json()
        if isinstance(data, dict):
            if data.get("status") is False:
                raise MarketDataError(str(data.get("msg") or "FCS history rejected"))
            raw = data.get("response") or data.get("data") or []
        else:
            raw = data
        if not isinstance(raw, list) or not raw:
            raise MarketDataError("Empty FCS history")
        candles: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            t = item.get("t") or item.get("time") or item.get("tm")
            o = item.get("o", item.get("open"))
            h = item.get("h", item.get("high"))
            l = item.get("l", item.get("low"))
            c = item.get("c", item.get("close"))
            v = item.get("v", item.get("volume"))
            if None in (o, h, l, c) or t is None:
                continue
            try:
                ts = int(t) if not isinstance(t, str) else int(t)
                ts_ms = ts * 1000 if ts < 1_000_000_000_000 else ts
                candles.append({
                    "open_time": ts_ms,
                    "open": float(o), "high": float(h), "low": float(l), "close": float(c),
                    "volume": float(v) if v is not None else 0.0,
                    "close_time": ts_ms + 1,
                })
            except (TypeError, ValueError):
                continue
        if not candles:
            raise MarketDataError("No parseable FCS candles")
        candles.sort(key=lambda x: x["open_time"])
        if limit and len(candles) > limit:
            candles = candles[-limit:]
        self._provider_used = "fcs_api"
        return candles

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        reraise=True,
    )
    async def _klines_yahoo(self, pair: str, interval: str, limit: int) -> list[dict[str, Any]]:
        meta = FOREX_PAIRS[pair]
        if interval not in YAHOO_INTERVAL_MAP:
            raise MarketDataError(f"Unsupported forex interval '{interval}'. Use one of: {sorted(VALID_INTERVALS)}")
        y_interval, y_range = YAHOO_INTERVAL_MAP[interval]
        url = CHART_URL.format(ticker=meta["yahoo"])
        params = {"interval": y_interval, "range": y_range, "includePrePost": "false", "events": "div,splits"}
        timeout = httpx.Timeout(25.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout, headers=self._headers, follow_redirects=True) as client:
            response = await client.get(url, params=params)
            if response.status_code == 429:
                raise MarketDataError("Yahoo Finance rate limit (429)")
            if response.status_code >= 400:
                raise MarketDataError(f"Yahoo Finance HTTP {response.status_code}: {response.text[:200]}")
            data = response.json()
        try:
            result = data["chart"]["result"][0]
            timestamps = result["timestamp"]
            quote = result["indicators"]["quote"][0]
            opens = quote.get("open") or []
            highs = quote.get("high") or []
            lows = quote.get("low") or []
            closes = quote.get("close") or []
            volumes = quote.get("volume") or []
        except (KeyError, IndexError, TypeError) as exc:
            raise MarketDataError(f"Unexpected Yahoo chart shape for {pair}: {exc}") from exc

        candles: list[dict[str, Any]] = []
        n = min(len(timestamps), len(opens), len(highs), len(lows), len(closes))
        for i in range(n):
            o, h, l, c = opens[i], highs[i], lows[i], closes[i]
            if o is None or h is None or l is None or c is None:
                continue
            ts_ms = int(timestamps[i]) * 1000
            vol = volumes[i] if i < len(volumes) and volumes[i] is not None else 0.0
            candles.append({
                "open_time": ts_ms,
                "open": float(o), "high": float(h), "low": float(l), "close": float(c),
                "volume": float(vol),
                "close_time": ts_ms + 1,
            })
        if not candles:
            raise MarketDataError(f"No candle data returned for {pair}")
        if limit and len(candles) > limit:
            candles = candles[-limit:]
        self._provider_used = "yahoo_finance"
        return candles

    async def get_klines(self, symbol: str, interval: str = "1h", limit: int = 200) -> list[dict[str, Any]]:
        pair = to_forex_symbol(symbol)
        # Try FCS REST first only if a distinct REST key is present
        if settings.fcs_enabled and self._rest_key():
            try:
                return await self._klines_fcs(pair, interval, limit)
            except Exception as exc:
                logger.warning("FCS forex history failed for %s (%s); falling back to Yahoo", pair, exc)
        return await self._klines_yahoo(pair, interval, limit)

    async def get_ticker(self, symbol: str) -> dict[str, Any]:
        candles = await self.get_klines(symbol, interval="1h", limit=48)
        if not candles:
            raise MarketDataError("No ticker data")
        last = candles[-1]
        first = candles[0]
        change = None
        if first["close"]:
            change = round((last["close"] / first["close"] - 1) * 100, 4)
        pair = to_forex_symbol(symbol)
        meta = FOREX_PAIRS[pair]
        return {
            "symbol": pair,
            "price": last["close"],
            "open": last["open"],
            "high": last["high"],
            "low": last["low"],
            "change_pct_approx": change,
            "name": meta["name"],
            "market": "forex",
            "provider": self._provider_used,
            "trading": False,
        }


forex_public = ForexPublicClient()
