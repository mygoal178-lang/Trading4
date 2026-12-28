"""Research-only entry / stop / take-profit level helpers."""

from __future__ import annotations

from typing import Any, Literal

import numpy as np

from ..indicators import atr as true_atr, bollinger_bands, ema
from ..research.sizing import position_size

Bias = Literal["LONG", "SHORT", "NONE"]


def _safe_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def estimate_atr_proxy(spark: list[float], period: int = 14) -> float | None:
    if not spark or len(spark) < period + 1:
        return None
    arr = np.asarray(spark, dtype=float)
    tr = np.abs(np.diff(arr))
    if len(tr) < period:
        return None
    return float(np.mean(tr[-period:]))


def build_trade_plan(
    signal: str,
    asset: dict[str, Any] | None,
    *,
    stop_atr_mult: float = 1.5,
    tp_atr_mult: float = 2.5,
    min_rr: float = 1.5,
    account_equity: float = 1000.0,
    risk_percent: float = 0.5,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "bias": "NONE",
        "action": "NO_TRADE",
        "symbol": None,
        "reference_price": None,
        "suggested_entry": None,
        "stop_loss": None,
        "take_profit_1": None,
        "take_profit_2": None,
        "risk_reward_1": None,
        "risk_reward_2": None,
        "atr": None,
        "atr_source": None,
        "support": None,
        "resistance": None,
        "position_sizing": None,
        "method": None,
        "notes": [],
        "research_only": True,
        "disclaimer": (
            "RESEARCH ONLY. Not financial advice. Levels use public market data. "
            "This system never places live orders."
        ),
    }

    if not asset:
        base["notes"].append("No asset selected; pass ?symbol=BTC for levels.")
        return base

    symbol = asset.get("symbol")
    price = _safe_float(asset.get("price_usd"))
    spark = list(asset.get("sparkline_7d") or [])
    high_24h = _safe_float(asset.get("high_24h_usd"))
    low_24h = _safe_float(asset.get("low_24h_usd"))
    ohlcv = asset.get("ohlcv") or {}

    base["symbol"] = symbol
    base["reference_price"] = price

    if price is None or price <= 0:
        base["notes"].append("Missing reference price.")
        return base

    support = min(spark) if spark else low_24h
    resistance = max(spark) if spark else high_24h
    if low_24h is not None and (support is None or low_24h < support):
        support = low_24h
    if high_24h is not None and (resistance is None or high_24h > resistance):
        resistance = high_24h

    atr_val: float | None = None
    atr_source = None
    highs = ohlcv.get("highs") or []
    lows = ohlcv.get("lows") or []
    closes = ohlcv.get("closes") or spark
    if highs and lows and closes and len(highs) == len(lows) == len(closes):
        atr_val = true_atr(highs, lows, closes, 14)
        if atr_val is not None:
            atr_source = "binance_ohlcv_atr14"
            base["notes"].append("ATR from Binance OHLCV (14).")

    if atr_val is None:
        atr_val = estimate_atr_proxy(closes if closes else spark)
        atr_source = "close_to_close_proxy"
        if atr_val is None:
            atr_val = price * 0.015
            atr_source = "pct_fallback_1_5"
            base["notes"].append("ATR unavailable; used 1.5% of price.")

    series = closes if closes else spark
    bb = bollinger_bands(series, 20) if len(series) >= 20 else {}
    e20 = ema(series, 20) if len(series) >= 20 else None

    base["atr"] = round(atr_val, 8)
    base["atr_source"] = atr_source
    base["atr_proxy"] = base["atr"]  # back-compat for UI
    base["support"] = round(support, 8) if support is not None else None
    base["resistance"] = round(resistance, 8) if resistance is not None else None

    sig = (signal or "").upper()
    if sig not in ("BUY", "SELL"):
        base["notes"].append(f"Signal is {sig or 'empty'}; no directional plan.")
        return base

    if sig == "BUY":
        bias: Bias = "LONG"
        entry = price
        if e20 is not None and e20 < price:
            entry = (price + e20) / 2
        elif bb.get("middle") is not None and bb["middle"] < price:
            entry = (price + float(bb["middle"])) / 2

        stop = entry - stop_atr_mult * atr_val
        if support is not None and support < entry:
            structural_stop = support * 0.998
            if entry - structural_stop >= 0.8 * atr_val:
                stop = max(stop, structural_stop)

        risk = entry - stop
        if risk <= 0:
            base["notes"].append("Could not form a valid long stop.")
            base["bias"] = bias
            base["action"] = "LONG_IDEA_INVALID"
            return base

        tp1 = entry + max(tp_atr_mult * atr_val, min_rr * risk)
        tp2 = entry + max(tp_atr_mult * 1.6 * atr_val, (min_rr + 0.5) * risk)
        if resistance is not None and resistance > entry:
            if (resistance - entry) / risk >= min_rr:
                tp1 = min(tp1, resistance * 0.998)

        base.update({
            "bias": bias,
            "action": "CONSIDER_LONG",
            "suggested_entry": round(entry, 8),
            "stop_loss": round(stop, 8),
            "take_profit_1": round(tp1, 8),
            "take_profit_2": round(tp2, 8),
            "risk_reward_1": round((tp1 - entry) / risk, 2),
            "risk_reward_2": round((tp2 - entry) / risk, 2),
            "method": f"LONG SL~{stop_atr_mult}xATR TP~{tp_atr_mult}xATR source={atr_source}",
        })
    else:
        bias = "SHORT"
        entry = price
        if e20 is not None and e20 > price:
            entry = (price + e20) / 2
        elif bb.get("middle") is not None and bb["middle"] > price:
            entry = (price + float(bb["middle"])) / 2

        stop = entry + stop_atr_mult * atr_val
        if resistance is not None and resistance > entry:
            structural_stop = resistance * 1.002
            if structural_stop - entry >= 0.8 * atr_val:
                stop = min(stop, structural_stop)

        risk = stop - entry
        if risk <= 0:
            base["notes"].append("Could not form a valid short stop.")
            base["bias"] = bias
            base["action"] = "SHORT_IDEA_INVALID"
            return base

        tp1 = entry - max(tp_atr_mult * atr_val, min_rr * risk)
        tp2 = entry - max(tp_atr_mult * 1.6 * atr_val, (min_rr + 0.5) * risk)
        if support is not None and support < entry:
            if (entry - support) / risk >= min_rr:
                tp1 = max(tp1, support * 1.002)

        base.update({
            "bias": bias,
            "action": "CONSIDER_SHORT",
            "suggested_entry": round(entry, 8),
            "stop_loss": round(stop, 8),
            "take_profit_1": round(tp1, 8),
            "take_profit_2": round(tp2, 8),
            "risk_reward_1": round((entry - tp1) / risk, 2),
            "risk_reward_2": round((entry - tp2) / risk, 2),
            "method": f"SHORT SL~{stop_atr_mult}xATR TP~{tp_atr_mult}xATR source={atr_source}",
        })

    sizing = position_size(
        account_equity=account_equity,
        risk_percent=risk_percent,
        entry=float(base["suggested_entry"]),
        stop=float(base["stop_loss"]),
        side=base["bias"],  # type: ignore
    )
    base["position_sizing"] = sizing
    base["notes"].append(
        f"Suggested size for ${account_equity:.0f} equity @ {risk_percent}% risk: "
        f"qty={sizing.get('suggested_qty')} (research only)."
    )
    return base
