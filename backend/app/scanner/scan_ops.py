"""Scanner universe scan operations (200-pair capable)."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone

from ..config import settings
from ..core.exceptions import MarketDataError
from ..market_data.binance_public import binance_public, to_binance_symbol, MarketType as BinanceMarketType
from ..market_data.forex_public import forex_public, to_forex_symbol
from .analysis import analyze_pair

logger = logging.getLogger("groktrade.scanner")


class ScannerEngine:
    def __init__(self):
        self._cache = {}
        self._ttl = max(30, settings.scanner_cache_ttl_seconds)
        self._lock = asyncio.Lock()
        self._scanning = False
        self._last_rankings = None

    @staticmethod
    def _key(symbol, market, interval):
        return f"{market}:{symbol}:{interval}"

    async def get_cached_or_analyze(self, symbol, market="spot", interval="1h", force=False):
        norm = to_forex_symbol(symbol) if market == "forex" else to_binance_symbol(symbol)
        k = self._key(norm, market, interval)
        now = time.time()
        if not force:
            hit = self._cache.get(k)
            if hit and (now - hit[0]) < self._ttl:
                return hit[1]
        result = await analyze_pair(symbol, market=market, interval=interval)
        async with self._lock:
            self._cache[k] = (now, result)
        return result

    async def _build_crypto_universe(self, market: str, min_quote_volume: float, cap: int):
        tick_market: BinanceMarketType = "futures" if market == "futures" else "spot"
        try:
            tickers = await binance_public.get_ticker_24h(None, market=tick_market)
        except Exception as exc:
            other: BinanceMarketType = "spot" if tick_market == "futures" else "futures"
            logger.warning("Ticker list failed on %s (%s); trying %s", tick_market, exc, other)
            tickers = await binance_public.get_ticker_24h(None, market=other)
        vol_map: dict[str, float] = {}
        change_map: dict[str, float] = {}
        if not isinstance(tickers, list):
            raise MarketDataError("Unexpected ticker list response from Binance")
        for t in tickers:
            sym = t.get("symbol")
            if not sym or not str(sym).endswith("USDT"):
                continue
            vol_map[sym] = float(t.get("quote_volume") or 0)
            change_map[sym] = float(t.get("price_change_pct") or 0)
        by_vol = sorted(vol_map.keys(), key=lambda s: vol_map.get(s, 0), reverse=True)
        eligible = [s for s in by_vol if vol_map.get(s, 0) >= min_quote_volume]
        if len(eligible) < cap:
            extras = [s for s in by_vol if s not in eligible]
            eligible.extend(extras[: max(0, cap - len(eligible))])
        return eligible[:cap], vol_map, change_map

    async def scan_universe(self, market="spot", interval="1h", max_pairs=None, min_quote_volume=100_000):
        if market == "forex":
            pairs = [p["symbol"] for p in forex_public.list_pairs()][: min(max_pairs or 30, 40)]
            batch = await asyncio.gather(
                *[self.get_cached_or_analyze(s, market="forex", interval=interval) for s in pairs],
                return_exceptions=True,
            )
            results = [r for r in batch if r is not None and not isinstance(r, Exception)]
            bullish = sorted([r for r in results if r.setup == "bullish"], key=lambda x: x.score, reverse=True)
            bearish = sorted([r for r in results if r.setup == "bearish"], key=lambda x: x.score)
            payload = {
                "status": "ok", "market": "forex", "interval": interval, "scanned": len(results),
                "eligible_cap": len(pairs), "attempted": len(pairs), "failed": 0,
                "bullish": [r.to_dict() for r in bullish], "bearish": [r.to_dict() for r in bearish],
                "consider_long": [], "consider_short": [],
                "waiting": [r.to_dict() for r in results if r.setup == "waiting"][:20],
                "neutral": [r.to_dict() for r in results if r.setup == "neutral"][:20],
                "high_volume": [], "high_volatility": [], "trending": [],
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "disclaimer": "Forex research only.",
            }
            self._last_rankings = payload
            return payload

        if self._scanning:
            cached = self._last_rankings
            if cached and cached.get("status") == "ok":
                return {**cached, "status": "busy", "message": "Scan already in progress — showing last results"}
            return {"status": "busy", "message": "Scan already in progress", "market": market,
                    "bullish": [], "bearish": [], "waiting": [], "neutral": [], "high_volume": [],
                    "high_volatility": [], "trending": [], "consider_long": [], "consider_short": []}

        self._scanning = True
        started = time.time()
        try:
            requested = int(max_pairs) if max_pairs is not None else settings.scanner_max_pairs
            # Hard cap at settings.scanner_max_pairs (default 200)
            cap = max(5, min(requested, settings.scanner_max_pairs))
            min_vol = float(min_quote_volume) if min_quote_volume is not None else 100_000.0
            eligible, vol_map, change_map = await self._build_crypto_universe(market, min_vol, cap)
            if not eligible:
                raise MarketDataError("No USDT pairs found from Binance public tickers")
            # Moderate concurrency: high enough for 200 pairs, low enough to avoid 429/418
            sem = asyncio.Semaphore(16)

            async def _one(sym):
                async with sem:
                    try:
                        # Fast path for universe scan: no multi-TF, no funding/OI, fewer candles
                        r = await analyze_pair(
                            sym,
                            market=market,
                            interval=interval,
                            multi_tf=False,
                            include_futures_meta=False,
                            candle_limit=120,
                        )
                        r.change_24h_pct = change_map.get(sym)
                        r.volume_24h_quote = vol_map.get(sym)
                        async with self._lock:
                            self._cache[self._key(sym, market, interval)] = (time.time(), r)
                        return r
                    except Exception as exc:
                        logger.debug("Scan skip %s: %s", sym, exc)
                        return None

            batch = await asyncio.gather(*[_one(s) for s in eligible])
            hard_fail = sum(1 for r in batch if r is None)
            soft_fail = [r for r in batch if r is not None and r.setup == "no_trade"]
            results = [r for r in batch if r is not None and r.setup != "no_trade"]
            all_ok = [r for r in batch if r is not None]
            bullish = sorted([r for r in results if r.setup == "bullish"], key=lambda x: x.score, reverse=True)
            bearish = sorted([r for r in results if r.setup == "bearish"], key=lambda x: x.score)
            by_score = sorted(results, key=lambda x: x.score, reverse=True)
            consider_long = [r for r in by_score if (r.score or 0) > 0.08][:25]
            consider_short = [r for r in sorted(results, key=lambda x: x.score) if (r.score or 0) < -0.08][:25]
            status = "ok"
            message = None
            if not all_ok:
                status = "error"
                message = "All pairs failed to load candles (rate limit or geo-block). Try Rescan or Forex."
            elif len(all_ok) < max(5, len(eligible) // 3):
                status = "degraded"
                message = f"Only {len(all_ok)}/{len(eligible)} pairs analyzed successfully (rate limits possible)"
            elif hard_fail > 0:
                message = f"Scanned {len(all_ok)}/{len(eligible)}; {hard_fail} hard failures (network/rate limit)"
            payload = {
                "status": status, "market": market, "interval": interval, "scanned": len(all_ok),
                "eligible_cap": cap, "attempted": len(eligible), "failed": hard_fail + len(soft_fail),
                "hard_failed": hard_fail, "soft_failed": len(soft_fail),
                "min_quote_volume": min_vol, "duration_sec": round(time.time() - started, 2),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "bullish": [r.to_dict() for r in bullish[:50]],
                "bearish": [r.to_dict() for r in bearish[:50]],
                "consider_long": [r.to_dict() for r in consider_long],
                "consider_short": [r.to_dict() for r in consider_short],
                "waiting": [r.to_dict() for r in results if r.setup == "waiting"][:30],
                "neutral": [r.to_dict() for r in results if r.setup == "neutral"][:30],
                "high_volume": [r.to_dict() for r in sorted(results, key=lambda x: x.volume_24h_quote or 0, reverse=True)[:30]],
                "high_volatility": [r.to_dict() for r in sorted([r for r in results if r.atr_pct], key=lambda x: x.atr_pct or 0, reverse=True)[:30]],
                "trending": [r.to_dict() for r in sorted(results, key=lambda x: abs(x.change_24h_pct or 0), reverse=True)[:30]],
                "message": message,
                "disclaimer": "Scores are directional technical consensus, NOT probability of profit. Research only. UI lists top setups; full scan count is Analyzed/attempted.",
            }
            self._last_rankings = payload
            return payload
        except Exception as exc:
            logger.exception("scan_universe failed")
            msg = str(exc)
            if "451" in msg or "restricted" in msg.lower():
                msg = "Binance blocked this region (HTTP 451). Try Forex mode or host backend outside restricted regions."
            payload = {
                "status": "error", "market": market, "interval": interval, "scanned": 0,
                "attempted": 0, "eligible_cap": 0, "failed": 0,
                "bullish": [], "bearish": [], "consider_long": [], "consider_short": [],
                "waiting": [], "neutral": [], "high_volume": [], "high_volatility": [], "trending": [],
                "message": msg, "disclaimer": "Scan failed. Try Rescan or switch to Forex.",
            }
            self._last_rankings = payload
            return payload
        finally:
            self._scanning = False

    def last_rankings(self):
        return self._last_rankings or {
            "status": "empty", "message": "No scan run yet",
            "bullish": [], "bearish": [], "waiting": [], "neutral": [],
            "high_volume": [], "high_volatility": [], "trending": [],
        }


scanner_engine = ScannerEngine()
