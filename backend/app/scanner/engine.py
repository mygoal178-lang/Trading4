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
