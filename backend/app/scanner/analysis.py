"""Pair analysis helpers for the market scanner."""
from __future__ import annotations

from typing import Any

from ..indicators import (
    atr, adx, bollinger_bands, macd, rsi,
    swing_support_resistance, trend_direction, volume_sma, vwap,
)
from ..market_data.binance_public import binance_public, to_binance_symbol
from ..market_data.forex_public import forex_public, to_forex_symbol
from ..signal_engine.levels import build_trade_plan
from .engine import ScannerResult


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
    if abs(score) < 0.12: setup = "neutral"
    elif abs(score) < 0.22: setup = "waiting"
    elif score >= 0.22: setup = "bullish"
    else: setup = "bearish"
    if adx_v is not None and adx_v < 16 and abs(score) > 0.15:
        setup = "waiting"; conflicts.append("ADX too low for reliable directional setup")
    return setup, round(score, 4), conf, conflicts


async def analyze_pair(
    symbol,
    *,
    market="spot",
    interval="1h",
    multi_tf=True,
    include_futures_meta=True,
    candle_limit: int = 200,
):
    pair = to_forex_symbol(symbol) if market == "forex" else to_binance_symbol(symbol)
    result = ScannerResult(symbol=pair, market=market, interval=interval)
    # Universe scan uses a lower limit for speed/reliability; single-pair analysis keeps 200.
    limit = max(80, min(int(candle_limit or 200), 500))
    try:
        if market == "forex":
            candles = await forex_public.get_klines(pair, interval=interval, limit=limit)
        else:
            candles = await binance_public.get_klines(pair, interval=interval, limit=limit, market=market)
    except Exception as exc:
        result.setup = "no_trade"; result.explanation = f"Failed to load candles: {exc}"; return result
    if len(candles) < 50:
        result.setup = "no_trade"; result.explanation = f"Insufficient candles ({len(candles)})"; return result
    closes = [c["close"] for c in candles]
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    volumes = [c["volume"] for c in candles]
    price = closes[-1]; result.price = price
    result.rsi = rsi(closes, 14)
    m = macd(closes); result.macd_hist = m.get("histogram")
    a = adx(highs, lows, closes, 14); result.adx = a.get("adx")
    atr_v = atr(highs, lows, closes, 14); result.atr = atr_v
    if atr_v and price: result.atr_pct = round(atr_v / price * 100, 4)
    bb = bollinger_bands(closes, 20); result.bb_bandwidth = bb.get("bandwidth")
    vsma = volume_sma(volumes, 20)
    if vsma and vsma > 0: result.volume_ratio = round(volumes[-1] / vsma, 3)
    result.vwap = vwap(highs, lows, closes, volumes)
    sr = swing_support_resistance(highs, lows, closes)
    result.support = sr.get("support"); result.resistance = sr.get("resistance")
    td = trend_direction(closes)
    result.trend = td["direction"]; result.trend_strength = td["strength"]
    result.ema9 = td.get("ema9"); result.ema21 = td.get("ema21")
    result.ema50 = td.get("ema50"); result.ema200 = td.get("ema200")
    setup, score, conf, conflicts = _classify_setup(td, result.rsi, result.macd_hist, result.adx, result.volume_ratio, price, result.vwap)
    result.setup = setup; result.score = score; result.confirmation = conf; result.conflicts = conflicts
    signal = "BUY" if setup == "bullish" else ("SELL" if setup == "bearish" else "HOLD")
    asset = {"symbol": pair if market == "forex" else pair.replace("USDT", ""), "price_usd": price, "sparkline_7d": closes,
             "high_24h_usd": max(highs[-24:]) if len(highs) >= 24 else max(highs),
             "low_24h_usd": min(lows[-24:]) if len(lows) >= 24 else min(lows),
             "ohlcv": {"closes": closes, "highs": highs, "lows": lows}}
    plan = build_trade_plan(signal, asset)
    result.entry = plan.get("suggested_entry"); result.stop_loss = plan.get("stop_loss")
    result.take_profit_1 = plan.get("take_profit_1"); result.take_profit_2 = plan.get("take_profit_2")
    if result.entry and result.stop_loss and result.take_profit_2:
        risk = abs(result.entry - result.stop_loss)
        if risk > 0:
            if plan.get("bias") == "LONG": result.take_profit_3 = round(result.entry + risk * 3.5, 8)
            elif plan.get("bias") == "SHORT": result.take_profit_3 = round(result.entry - risk * 3.5, 8)
    result.risk_reward = plan.get("risk_reward_1"); result.bias = plan.get("bias") or "NONE"
    parts = [f"{pair} ({market}/{interval}): setup={setup}, score={score:.3f} (not profit probability)."]
    if conf: parts.append("Evidence: " + "; ".join(conf[:4]))
    if conflicts: parts.append("Conflicts: " + "; ".join(conflicts[:3]))
    if setup in ("neutral", "waiting", "no_trade"): parts.append("No reliable directional setup — NO TRADE.")
    result.explanation = " ".join(parts)
    if multi_tf:
        mtf = {}
        for tf in ("15m", "4h", "1d"):
            if tf == interval: continue
            try:
                c2 = await forex_public.get_klines(pair, interval=tf, limit=120) if market == "forex" else await binance_public.get_klines(pair, interval=tf, limit=120, market=market)
                if len(c2) >= 50:
                    cl = [x["close"] for x in c2]; td2 = trend_direction(cl)
                    mtf[tf] = {"trend": td2.get("direction"), "strength": td2.get("strength"), "last": cl[-1]}
            except Exception as exc:
                mtf[tf] = {"error": str(exc)}
        result.multi_tf = mtf
    if result.setup not in ("bullish", "bearish") or (market == "spot" and result.setup == "bearish"):
        result.entry = result.stop_loss = result.take_profit_1 = result.take_profit_2 = result.take_profit_3 = None
        result.risk_reward = None; result.bias = "NONE"
        if market == "spot" and result.setup == "bearish":
            result.explanation += " Spot does not support short positions; bearish bias is informational only."
    if market == "futures" and include_futures_meta:
        try:
            fr = await binance_public.get_funding_rate(pair); result.funding_rate = fr.get("last_funding_rate")
        except Exception: pass
        try:
            oi = await binance_public.get_open_interest(pair); result.open_interest = oi.get("open_interest")
        except Exception: pass
    if market != "forex":
        try:
            t = await binance_public.get_ticker_24h(pair, market=market)
            if isinstance(t, dict):
                result.change_24h_pct = t.get("price_change_pct"); result.volume_24h_quote = t.get("quote_volume")
        except Exception: pass
    else:
        if len(closes) >= 24 and closes[-24]:
            result.change_24h_pct = round((closes[-1] / closes[-24] - 1) * 100, 4)
    return result
