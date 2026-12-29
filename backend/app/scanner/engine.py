"""Market scanner for Binance Spot & USDT-M Futures + Forex majors. Deterministic TA only."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Literal, Union

from ..config import settings
from ..indicators import (
    atr, adx, bollinger_bands, macd, rsi,
    swing_support_resistance, trend_direction, volume_sma, vwap,
)
from ..market_data.binance_public import binance_public, to_binance_symbol, MarketType as BinanceMarketType
from ..market_data.forex_public import forex_public, to_forex_symbol
from ..signal_engine.levels import build_trade_plan

MarketType = Union[BinanceMarketType, Literal["forex"]]
logger = logging.getLogger("groktrade.scanner")
SetupClass = Literal["bullish", "bearish", "neutral", "waiting", "invalidated", "no_trade"]


@dataclass
class ScannerResult:
    symbol: str
    market: str
    interval: str
    price: float | None = None
    change_24h_pct: float | None = None
    volume_24h_quote: float | None = None
    setup: SetupClass = "neutral"
    score: float = 0.0
    trend: str = "neutral"
    trend_strength: float = 0.0
    rsi: float | None = None
    macd_hist: float | None = None
    adx: float | None = None
    atr: float | None = None
    atr_pct: float | None = None
    bb_bandwidth: float | None = None
    volume_ratio: float | None = None
    vwap: float | None = None
    support: float | None = None
    resistance: float | None = None
    ema9: float | None = None
    ema21: float | None = None
    ema50: float | None = None
    ema200: float | None = None
    entry: float | None = None
    stop_loss: float | None = None
    take_profit_1: float | None = None
    take_profit_2: float | None = None
    take_profit_3: float | None = None
    risk_reward: float | None = None
    bias: str = "NONE"
    explanation: str = ""
    confirmation: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    multi_tf: dict[str, Any] = field(default_factory=dict)
    funding_rate: float | None = None
    open_interest: float | None = None
    analyzed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    research_only: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _classify_setup(trend, rsi_v, macd_h, adx_v, volume_ratio, price, vwap_v):
    conf, conflicts, score = [], [], 0.0
    direction = (trend or {}).get("direction") or "neutral"
    strength = float((trend or {}).get("strength") or 0)
    if direction == "up":
        score += 0.25 + min(strength, 0.25); conf.append("Uptrend structure")
    elif direction == "down":
        score -= 0.25 + min(strength, 0.25); conf.append("Downtrend structure")
    if rsi_v is not None:
        if rsi_v >= 55: score += 0.12; conf.append(f"RSI supportive ({rsi_v:.1f})")
        elif rsi_v <= 45: score -= 0.12; conf.append(f"RSI weak ({rsi_v:.1f})")
        if rsi_v > 72: conflicts.append("RSI overbought"); score -= 0.08
        if rsi_v < 28: conflicts.append("RSI oversold"); score += 0.05
    if macd_h is not None:
        if macd_h > 0: score += 0.1; conf.append("MACD histogram positive")
        else: score -= 0.1; conf.append("MACD histogram negative")
    if adx_v is not None and adx_v >= 22:
        conf.append(f"ADX trend strength ({adx_v:.1f})")
        score *= 1.08 if abs(score) > 0.1 else 1.0
    if volume_ratio is not None and volume_ratio >= 1.3:
        conf.append(f"Volume above average ({volume_ratio:.2f}x)"); score *= 1.05
    elif volume_ratio is not None and volume_ratio < 0.7:
        conflicts.append("Low volume")
    if price is not None and vwap_v is not None:
        if price > vwap_v: score += 0.05; conf.append("Price above VWAP")
        else: score -= 0.05; conf.append("Price below VWAP")
    score = max(-1.0, min(1.0, score))
    if abs(score) < 0.18: setup = "neutral"
    elif abs(score) < 0.32: setup = "waiting"
    elif score >= 0.32: setup = "bullish"
    else: setup = "bearish"
    if adx_v is not None and adx_v < 18 and abs(score) > 0.2:
        setup = "waiting"; conflicts.append("ADX too low for reliable directional setup")
    return setup, round(score, 4), conf, conflicts


async def analyze_pair(symbol, *, market="spot", interval="1h", multi_tf=True, include_futures_meta=True):
    pair = to_forex_symbol(symbol) if market == "forex" else to_binance_symbol(symbol)
    result = ScannerResult(symbol=pair, market=market, interval=interval)
    try:
        if market == "forex":
            candles = await forex_public.get_klines(pair, interval=interval, limit=200)
        else:
            # Prefer spot candles even for futures label when futures is geo-blocked
            candles = await binance_public.get_klines(pair, interval=interval, limit=200, market=market)
    except Exception as exc:
        result.setup = "no_trade"
        result.explanation = f"Failed to load candles: {exc}"
        return result
    if len(candles) < 50:
        result.setup = "no_trade"
        result.explanation = f"Insufficient candles ({len(candles)})"
        return result
    closes = [c["close"] for c in candles]
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    volumes = [c["volume"] for c in candles]
    price = closes[-1]
    result.price = price
    result.rsi = rsi(closes, 14)
    m = macd(closes)
    result.macd_hist = m.get("histogram")
    a = adx(highs, lows, closes, 14)
    result.adx = a.get("adx")
    atr_v = atr(highs, lows, closes, 14)
    result.atr = atr_v
    if atr_v and price:
        result.atr_pct = round(atr_v / price * 100, 4)
    bb = bollinger_bands(closes, 20)
    result.bb_bandwidth = bb.get("bandwidth")
    vsma = volume_sma(volumes, 20)
    if vsma and vsma > 0:
        result.volume_ratio = round(volumes[-1] / vsma, 3)
    result.vwap = vwap(highs, lows, closes, volumes)
    sr = swing_support_resistance(highs, lows, closes)
    result.support = sr.get("support")
    result.resistance = sr.get("resistance")
    td = trend_direction(closes)
    result.trend = td["direction"]
    result.trend_strength = td["strength"]
    result.ema9 = td.get("ema9")
    result.ema21 = td.get("ema21")
    result.ema50 = td.get("ema50")
    result.ema200 = td.get("ema200")
    setup, score, conf, conflicts = _classify_setup(
        td, result.rsi, result.macd_hist, result.adx, result.volume_ratio, price, result.vwap
    )
    result.setup = setup
    result.score = score
    result.confirmation = conf
    result.conflicts = conflicts
    signal = "BUY" if setup == "bullish" else ("SELL" if setup == "bearish" else "HOLD")
    asset = {
        "symbol": pair if market == "forex" else pair.replace("USDT", ""),
        "price_usd": price,
        "sparkline_7d": closes,
        "high_24h_usd": max(highs[-24:]) if len(highs) >= 24 else max(highs),
        "low_24h_usd": min(lows[-24:]) if len(lows) >= 24 else min(lows),
        "ohlcv": {"closes": closes, "highs": highs, "lows": lows},
    }
    plan = build_trade_plan(signal, asset)
    result.entry = plan.get("suggested_entry")
    result.stop_loss = plan.get("stop_loss")
    result.take_profit_1 = plan.get("take_profit_1")
    result.take_profit_2 = plan.get("take_profit_2")
    if result.entry and result.stop_loss and result.take_profit_2:
        risk = abs(result.entry - result.stop_loss)
        if risk > 0:
            if plan.get("bias") == "LONG":
                result.take_profit_3 = round(result.entry + risk * 3.5, 8)
            elif plan.get("bias") == "SHORT":
                result.take_profit_3 = round(result.entry - risk * 3.5, 8)
    result.risk_reward = plan.get("risk_reward_1")
    result.bias = plan.get("bias") or "NONE"
    parts = [f"{pair} ({market}/{interval}): setup={setup}, score={score:.3f} (not profit probability)."]
    if conf:
        parts.append("Evidence: " + "; ".join(conf[:4]))
    if conflicts:
        parts.append("Conflicts: " + "; ".join(conflicts[:3]))
    if setup in ("neutral", "waiting", "no_trade"):
        parts.append("No reliable directional setup — NO TRADE.")
    result.explanation = " ".join(parts)
    if multi_tf:
        mtf = {}
        for tf in ("15m", "4h", "1d"):
            if tf == interval:
                continue
            try:
                if market == "forex":
                    c2 = await forex_public.get_klines(pair, interval=tf, limit=120)
                else:
                    c2 = await binance_public.get_klines(pair, interval=tf, limit=120, market=market)
                if len(c2) >= 50:
                    cl = [x["close"] for x in c2]
                    td2 = trend_direction(cl)
                    mtf[tf] = {"trend": td2.get("direction"), "strength": td2.get("strength"), "last": cl[-1]}
            except Exception as exc:
                mtf[tf] = {"error": str(exc)}
        result.multi_tf = mtf
        for tf, info in mtf.items():
            if not isinstance(info, dict) or "trend" not in info:
                continue
            ht = info.get("trend")
            if setup == "bullish" and ht == "bearish":
                result.conflicts.append(f"Higher TF ({tf}) bearish — setup reduced")
                result.score *= 0.6
                if abs(result.score) < 0.25:
                    result.setup = "waiting"
            elif setup == "bearish" and ht == "bullish":
                result.conflicts.append(f"Higher TF ({tf}) bullish — setup reduced")
                result.score *= 0.6
                if abs(result.score) < 0.25:
                    result.setup = "waiting"
    if result.setup not in ("bullish", "bearish") or (market == "spot" and result.setup == "bearish"):
        result.entry = result.stop_loss = result.take_profit_1 = result.take_profit_2 = result.take_profit_3 = None
        result.risk_reward = None
        result.bias = "NONE"
        if market == "spot" and result.setup == "bearish":
            result.explanation += " Spot does not support short positions; bearish bias is informational only."
    if market == "futures" and include_futures_meta:
        try:
            fr = await binance_public.get_funding_rate(pair)
            result.funding_rate = fr.get("last_funding_rate")
        except Exception:
            pass
        try:
            oi = await binance_public.get_open_interest(pair)
            result.open_interest = oi.get("open_interest")
        except Exception:
            pass
    if market != "forex":
        try:
            t = await binance_public.get_ticker_24h(pair, market=market)
            if isinstance(t, dict):
                result.change_24h_pct = t.get("price_change_pct")
                result.volume_24h_quote = t.get("quote_volume")
        except Exception:
            pass
    else:
        if len(closes) >= 24 and closes[-24]:
            result.change_24h_pct = round((closes[-1] / closes[-24] - 1) * 100, 4)
    return result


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

    async def _build_crypto_universe(self, market: str, min_quote_volume: float, cap: int) -> tuple[list[str], dict[str, float], dict[str, float]]:
        """Build symbol universe from 24h tickers only (avoids 18MB exchangeInfo on serverless)."""
        # Always pull volume ranking from spot data-api host (works where fapi is 451)
        tick_market: BinanceMarketType = "spot" if market == "futures" else market  # type: ignore[assignment]
        try:
            tickers = await binance_public.get_ticker_24h(None, market=tick_market)
        except Exception as exc:
            # Last resort: try the other market label
            other: BinanceMarketType = "futures" if tick_market == "spot" else "spot"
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
            # Skip leveraged tokens / weird bases that break TA
            base = str(sym)[:-4]
            if any(x in base for x in ("UP", "DOWN", "BULL", "BEAR")) and base not in ("BTC", "ETH"):
                if base.endswith(("UP", "DOWN")) or "BULL" in base or "BEAR" in base:
                    continue
            vol_map[sym] = float(t.get("quote_volume") or 0)
            change_map[sym] = float(t.get("price_change_pct") or 0)

        eligible = [s for s, v in vol_map.items() if v >= min_quote_volume]
        if len(eligible) < 8:
            eligible = sorted(vol_map.keys(), key=lambda s: vol_map.get(s, 0), reverse=True)
        else:
            eligible.sort(key=lambda s: vol_map.get(s, 0), reverse=True)
        return eligible[:cap], vol_map, change_map

    async def scan_universe(self, market="spot", interval="1h", max_pairs=None, min_quote_volume=500_000):
        if market == "forex":
            pairs = [p["symbol"] for p in forex_public.list_pairs()]
            cap = min(max_pairs or 30, 40)
            pairs = pairs[:cap]

            async def _fx(sym):
                try:
                    return await self.get_cached_or_analyze(sym, market="forex", interval=interval)
                except Exception as exc:
                    logger.warning("Forex scan skip %s: %s", sym, exc)
                    return None

            batch = await asyncio.gather(*[_fx(s) for s in pairs])
            results = [r for r in batch if r is not None]
            bullish = sorted([r for r in results if r.setup == "bullish"], key=lambda x: x.score, reverse=True)
            bearish = sorted([r for r in results if r.setup == "bearish"], key=lambda x: x.score)
            payload = {
                "status": "ok", "market": "forex", "interval": interval, "scanned": len(results),
                "eligible_cap": cap, "duration_sec": 0,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "bullish": [r.to_dict() for r in bullish], "bearish": [r.to_dict() for r in bearish],
                "waiting": [r.to_dict() for r in results if r.setup == "waiting"][:20],
                "neutral": [r.to_dict() for r in results if r.setup == "neutral"][:20],
                "high_volume": [],
                "high_volatility": sorted([r for r in results if r.atr_pct], key=lambda x: x.atr_pct or 0, reverse=True)[:10],
                "trending": sorted(results, key=lambda x: abs(x.change_24h_pct or 0), reverse=True)[:10],
                "disclaimer": "Forex research (Yahoo/FCS). Scores are technical consensus only — not profit probability.",
            }
            self._last_rankings = payload
            return payload

        if self._scanning:
            cached = self._last_rankings
            if cached and cached.get("status") == "ok":
                return {**cached, "status": "busy", "message": "Scan already in progress — showing last results"}
            return {"status": "busy", "message": "Scan already in progress", "market": market,
                    "bullish": [], "bearish": [], "waiting": [], "neutral": [], "high_volume": [],
                    "high_volatility": [], "trending": []}

        self._scanning = True
        started = time.time()
        try:
            # Serverless-safe defaults: fewer pairs, lower concurrency
            cap = min(max_pairs or 20, 25)
            min_vol = max(float(min_quote_volume or 0), 1_000_000)
            eligible, vol_map, change_map = await self._build_crypto_universe(market, min_vol, cap)
            if not eligible:
                raise MarketDataError("No USDT pairs found from Binance public tickers")

            # Keep concurrency low so Vercel/serverless doesn't time out or rate-limit
            sem = asyncio.Semaphore(4)

            async def _one(sym):
                async with sem:
                    try:
                        # multi_tf off during universe scan for speed
                        r = await analyze_pair(
                            sym, market=market, interval=interval,
                            multi_tf=False, include_futures_meta=False,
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
            results = [r for r in batch if r is not None and r.setup != "no_trade"]
            soft_fail = [r for r in batch if r is not None and r.setup == "no_trade"]

            bullish = sorted([r for r in results if r.setup == "bullish"], key=lambda x: x.score, reverse=True)
            bearish = sorted([r for r in results if r.setup == "bearish"], key=lambda x: x.score)
            waiting = [r for r in results if r.setup == "waiting"]
            neutral = [r for r in results if r.setup == "neutral"]

            status = "ok"
            message = None
            if not results and soft_fail:
                status = "error"
                message = soft_fail[0].explanation if soft_fail else "All pairs failed to load candles"
            elif len(results) < max(3, len(eligible) // 4):
                status = "degraded"
                message = f"Only {len(results)}/{len(eligible)} pairs analyzed successfully"

            payload = {
                "status": status,
                "market": market,
                "interval": interval,
                "scanned": len(results),
                "eligible_cap": cap,
                "attempted": len(eligible),
                "failed": len(soft_fail),
                "min_quote_volume": min_vol,
                "duration_sec": round(time.time() - started, 2),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "bullish": [r.to_dict() for r in bullish[:30]],
                "bearish": [r.to_dict() for r in bearish[:30]],
                "waiting": [r.to_dict() for r in waiting[:20]],
                "neutral": [r.to_dict() for r in neutral[:20]],
                "high_volume": [r.to_dict() for r in sorted(results, key=lambda x: x.volume_24h_quote or 0, reverse=True)[:20]],
                "high_volatility": [r.to_dict() for r in sorted([r for r in results if r.atr_pct], key=lambda x: x.atr_pct or 0, reverse=True)[:20]],
                "trending": [r.to_dict() for r in sorted(results, key=lambda x: abs(x.change_24h_pct or 0), reverse=True)[:20]],
                "message": message,
                "disclaimer": "Scores are directional technical consensus, NOT probability of profit. Research only — no live orders. Uses Binance public data-api (geo-safe).",
            }
            self._last_rankings = payload
            return payload
        except Exception as exc:
            logger.exception("scan_universe failed")
            msg = str(exc)
            if "451" in msg or "restricted" in msg.lower():
                msg = (
                    "Binance blocked this region (HTTP 451). "
                    "Spot uses data-api.binance.vision; if that also fails, deploy backend outside restricted regions. "
                    "Forex mode still works."
                )
            payload = {
                "status": "error", "market": market, "interval": interval, "scanned": 0,
                "bullish": [], "bearish": [], "waiting": [], "neutral": [], "high_volume": [],
                "high_volatility": [], "trending": [], "message": msg,
                "disclaimer": "Scan failed. Try Rescan or switch to Forex.",
            }
            self._last_rankings = payload
            return payload
        finally:
            self._scanning = False

    def last_rankings(self):
        return self._last_rankings or {"status": "empty", "message": "No scan run yet", "bullish": [], "bearish": [], "waiting": [], "neutral": [], "high_volume": [], "high_volatility": [], "trending": []}


# late import to avoid circular typing issues in messages
from ..core.exceptions import MarketDataError  # noqa: E402

scanner_engine = ScannerEngine()
