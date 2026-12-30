"""Market scanner for Binance Spot & USDT-M Futures + Forex majors. Deterministic TA only."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Literal, Union

from ..config import settings
from ..core.exceptions import MarketDataError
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
    if abs(score) < 0.12: setup = "neutral"
    elif abs(score) < 0.22: setup = "waiting"
    elif score >= 0.22: setup = "bullish"
    else: setup = "bearish"
    if adx_v is not None and adx_v < 16 and abs(score) > 0.15:
        setup = "waiting"; conflicts.append("ADX too low for reliable directional setup")
    return setup, round(score, 4), conf, conflicts
