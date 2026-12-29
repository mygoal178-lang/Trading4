"""Forex market-data adapter via FCS API (REST history + ticker).

Replaces the previous Yahoo Finance public chart adapter.
Uses FCS REST: https://api-v4.fcsapi.com/
WebSocket live streaming is available separately (see frontend / docs)
with key FCS_WS_KEY and URL wss://ws-v4.fcsapi.com/ws.

Research-only — never places orders.
Symbols are normalized to 6-letter pairs (EURUSD, GBPUSD, …).
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from ..config import settings
from ..core.exceptions import MarketDataError

logger = logging.getLogger("groktrade.forex")

# Major + liquid crosses
FOREX_PAIRS: dict[str, dict[str, str]] = {
    "EURUSD": {"fcs": "EURUSD", "name": "Euro / US Dollar", "base": "EUR", "quote": "USD"},
    "GBPUSD": {"fcs": "GBPUSD", "name": "British Pound / US Dollar", "base": "GBP", "quote": "USD"},
    "USDJPY": {"fcs": "USDJPY", "name": "US Dollar / Japanese Yen", "base": "USD", "quote": "JPY"},
    "AUDUSD": {"fcs": "AUDUSD", "name": "Australian Dollar / US Dollar", "base": "AUD", "quote": "USD"},
    "USDCAD": {"fcs": "USDCAD", "name": "US Dollar / Canadian Dollar", "base": "USD", "quote": "CAD"},
    "USDCHF": {"fcs": "USDCHF", "name": "US Dollar / Swiss Franc", "base": "USD", "quote": "CHF"},
    "NZDUSD": {"fcs": "NZDUSD", "name": "New Zealand Dollar / US Dollar", "base": "NZD", "quote": "USD"},
    "EURJPY": {"fcs": "EURJPY", "name": "Euro / Japanese Yen", "base": "EUR", "quote": "JPY"},
    "GBPJPY": {"fcs": "GBPJPY", "name": "British Pound / Japanese Yen", "base": "GBP", "quote": "JPY"},
    "EURGBP": {"fcs": "EURGBP", "name": "Euro / British Pound", "base": "EUR", "quote": "GBP"},
    "AUDJPY": {"fcs": "AUDJPY", "name": "Australian Dollar / Japanese Yen", "base": "AUD", "quote": "JPY"},
    "EURAUD": {"fcs": "EURAUD", "name": "Euro / Australian Dollar", "base": "EUR", "quote": "AUD"},
    "EURCHF": {"fcs": "EURCHF", "name": "Euro / Swiss Franc", "base": "EUR", "quote": "CHF"},
    "GBPAUD": {"fcs": "GBPAUD", "name": "British Pound / Australian Dollar", "base": "GBP", "quote": "AUD"},
    "XAUUSD": {"fcs": "XAUUSD", "name": "Gold / US Dollar", "base": "XAU", "quote": "USD"},
    "XAGUSD": {"fcs": "XAGUSD", "name": "Silver / US Dollar", "base": "XAG", "quote": "USD"},
}

# App interval -> FCS period string
FCS_INTERVAL_MAP: dict[str, str] = {
    "1m": "1m",
    "5m": "5m",
    "15m": "15m",
    "30m": "30m",
    "1h": "1h",
    "2h": "2h",
    "4h": "4h",
    "1d": "1D",
    "1w": "1W",
    "1M": "1M",
}

VALID_INTERVALS = set(FCS_INTERVAL_MAP.keys())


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
    """FCS REST client for forex OHLCV and latest price."""

    def __init__(self) -> None:
        self._headers = {
            "Accept": "application/json",
            "User-Agent": "GrokTrade/1.0 (research-only)",
        }

    def _key(self) -> str:
        key = (settings.fcs_api_key or settings.fcs_ws_key or "").strip()
        if not key:
            raise MarketDataError("FCS_API_KEY (or FCS_WS_KEY) is not configured")
        return key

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
                "fcs": meta["fcs"],
            })
        return out

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        reraise=True,
    )
    async def get_klines(
        self,
        symbol: str,
        interval: str = "1h",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        if not settings.fcs_enabled:
            raise MarketDataError("FCS adapter is disabled (FCS_ENABLED=false)")

        pair = to_forex_symbol(symbol)
        meta = FOREX_PAIRS[pair]
        if interval not in FCS_INTERVAL_MAP:
            raise MarketDataError(
                f"Unsupported forex interval '{interval}'. Use one of: {sorted(VALID_INTERVALS)}"
            )

        period = FCS_INTERVAL_MAP[interval]
        length = max(1, min(int(limit or 200), 1000))
        url = f"{settings.fcs_rest_base.rstrip('/')}/forex/history"
        params = {
            "symbol": meta["fcs"],
            "period": period,
            "length": length,
            "access_key": self._key(),
        }
        timeout = httpx.Timeout(30.0, connect=12.0)
        async with httpx.AsyncClient(timeout=timeout, headers=self._headers, follow_redirects=True) as client:
            response = await client.get(url, params=params)
            if response.status_code == 429:
                raise MarketDataError("FCS API rate limit (429)")
            if response.status_code >= 400:
                raise MarketDataError(f"FCS HTTP {response.status_code}: {response.text[:300]}")
            data = response.json()

        # Envelope: status, code, msg, response
        if isinstance(data, dict):
            if data.get("status") is False or data.get("code") not in (None, 200, "200"):
                msg = data.get("msg") or data.get("message") or "FCS history error"
                raise MarketDataError(str(msg))
            raw = data.get("response") or data.get("data") or []
        else:
            raw = data

        if not isinstance(raw, list):
            raise MarketDataError(f"Unexpected FCS history shape for {pair}")

        candles: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            # Common FCS fields: t / time / tm, o, h, l, c, v
            t = item.get("t") or item.get("time") or item.get("tm") or item.get("date")
            o = item.get("o") if item.get("o") is not None else item.get("open")
            h = item.get("h") if item.get("h") is not None else item.get("high")
            l = item.get("l") if item.get("l") is not None else item.get("low")
            c = item.get("c") if item.get("c") is not None else item.get("close")
            v = item.get("v") if item.get("v") is not None else item.get("volume")
            if o is None or h is None or l is None or c is None:
                continue
            try:
                if isinstance(t, str) and t.isdigit():
                    ts = int(t)
                elif isinstance(t, (int, float)):
                    ts = int(t)
                else:
                    # skip unparseable timestamps
                    continue
                # FCS often uses seconds; normalize to ms
                ts_ms = ts * 1000 if ts < 1_000_000_000_000 else ts
                candles.append({
                    "open_time": ts_ms,
                    "open": float(o),
                    "high": float(h),
                    "low": float(l),
                    "close": float(c),
                    "volume": float(v) if v is not None else 0.0,
                    "close_time": ts_ms + 1,
                })
            except (TypeError, ValueError):
                continue

        if not candles:
            raise MarketDataError(f"No candle data returned from FCS for {pair}")

        # Ensure chronological order and apply limit
        candles.sort(key=lambda x: x["open_time"])
        if limit and len(candles) > limit:
            candles = candles[-limit:]

        return candles

    async def get_ticker(self, symbol: str) -> dict[str, Any]:
        pair = to_forex_symbol(symbol)
        meta = FOREX_PAIRS[pair]

        # Prefer dedicated latest endpoint when available
        if settings.fcs_enabled:
            try:
                url = f"{settings.fcs_rest_base.rstrip('/')}/forex/latest"
                params = {"symbol": meta["fcs"], "access_key": self._key()}
                timeout = httpx.Timeout(20.0, connect=10.0)
                async with httpx.AsyncClient(timeout=timeout, headers=self._headers) as client:
                    response = await client.get(url, params=params)
                    if response.status_code < 400:
                        data = response.json()
                        payload = data.get("response") if isinstance(data, dict) else data
                        if isinstance(payload, list) and payload:
                            row = payload[0]
                        elif isinstance(payload, dict):
                            row = payload
                        else:
                            row = None
                        if isinstance(row, dict):
                            price = row.get("c") or row.get("price") or row.get("close") or row.get("last")
                            if price is not None:
                                return {
                                    "symbol": pair,
                                    "price": float(price),
                                    "open": float(row["o"]) if row.get("o") is not None else None,
                                    "high": float(row["h"]) if row.get("h") is not None else None,
                                    "low": float(row["l"]) if row.get("l") is not None else None,
                                    "change_pct_approx": row.get("ch") or row.get("change") or row.get("cp"),
                                    "name": meta["name"],
                                    "market": "forex",
                                    "provider": "fcs_api",
                                    "trading": False,
                                }
            except Exception as exc:
                logger.warning("FCS latest failed for %s, falling back to candles: %s", pair, exc)

        candles = await self.get_klines(symbol, interval="1h", limit=48)
        if not candles:
            raise MarketDataError("No ticker data")
        last = candles[-1]
        first = candles[0]
        change = None
        if first["close"]:
            change = round((last["close"] / first["close"] - 1) * 100, 4)
        return {
            "symbol": pair,
            "price": last["close"],
            "open": last["open"],
            "high": last["high"],
            "low": last["low"],
            "change_pct_approx": change,
            "name": meta["name"],
            "market": "forex",
            "provider": "fcs_api",
            "trading": False,
        }


forex_public = ForexPublicClient()
