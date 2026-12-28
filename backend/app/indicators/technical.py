"""Deterministic technical indicators. Pure functions over numeric series."""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np


def _to_array(values: Sequence[float]) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    return arr[~np.isnan(arr)]


def sma(values: Sequence[float], period: int) -> float | None:
    arr = _to_array(values)
    if len(arr) < period:
        return None
    return float(np.mean(arr[-period:]))


def ema(values: Sequence[float], period: int) -> float | None:
    arr = _to_array(values)
    if len(arr) < period:
        return None
    alpha = 2 / (period + 1)
    result = float(arr[0])
    for v in arr[1:]:
        result = alpha * float(v) + (1 - alpha) * result
    return float(result)


def ema_series(values: Sequence[float], period: int) -> list[float | None]:
    arr = _to_array(values)
    if len(arr) == 0:
        return []
    alpha = 2 / (period + 1)
    out: list[float | None] = [None] * len(arr)
    if len(arr) < period:
        return out
    seed = float(np.mean(arr[:period]))
    out[period - 1] = seed
    prev = seed
    for i in range(period, len(arr)):
        prev = alpha * float(arr[i]) + (1 - alpha) * prev
        out[i] = prev
    return out


def rsi(values: Sequence[float], period: int = 14) -> float | None:
    arr = _to_array(values)
    if len(arr) < period + 1:
        return None
    deltas = np.diff(arr)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = float(np.mean(gains[-period:]))
    avg_loss = float(np.mean(losses[-period:]))
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return float(100 - (100 / (1 + rs)))


def macd(
    values: Sequence[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> dict[str, float | None]:
    arr = _to_array(values)
    if len(arr) < slow + signal:
        return {"macd": None, "signal": None, "histogram": None}

    def _ema_series(data: np.ndarray, period: int) -> np.ndarray:
        alpha = 2 / (period + 1)
        out = np.empty_like(data)
        out[0] = data[0]
        for i in range(1, len(data)):
            out[i] = alpha * data[i] + (1 - alpha) * out[i - 1]
        return out

    ema_fast = _ema_series(arr, fast)
    ema_slow = _ema_series(arr, slow)
    macd_line = ema_fast - ema_slow
    signal_line = _ema_series(macd_line, signal)
    hist = macd_line - signal_line
    return {
        "macd": float(macd_line[-1]),
        "signal": float(signal_line[-1]),
        "histogram": float(hist[-1]),
    }


def atr(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> float | None:
    h = _to_array(highs)
    l = _to_array(lows)
    c = _to_array(closes)
    n = min(len(h), len(l), len(c))
    if n < period + 1:
        return None
    h, l, c = h[-n:], l[-n:], c[-n:]
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    return float(np.mean(tr[-period:]))


def bollinger_bands(
    values: Sequence[float],
    period: int = 20,
    num_std: float = 2.0,
) -> dict[str, float | None]:
    arr = _to_array(values)
    if len(arr) < period:
        return {"upper": None, "middle": None, "lower": None, "bandwidth": None}
    window = arr[-period:]
    middle = float(np.mean(window))
    std = float(np.std(window, ddof=0))
    upper = middle + num_std * std
    lower = middle - num_std * std
    bandwidth = (upper - lower) / middle if middle else None
    return {
        "upper": upper,
        "middle": middle,
        "lower": lower,
        "bandwidth": float(bandwidth) if bandwidth is not None else None,
    }


def stochastic_rsi(values: Sequence[float], period: int = 14) -> float | None:
    arr = _to_array(values)
    if len(arr) < period * 2:
        return None
    rsi_vals = []
    for i in range(period, len(arr)):
        window = arr[i - period : i + 1]
        r = rsi(window, period)
        if r is not None:
            rsi_vals.append(r)
    if len(rsi_vals) < period:
        return None
    recent = rsi_vals[-period:]
    lo, hi = min(recent), max(recent)
    if hi == lo:
        return 50.0
    return float((recent[-1] - lo) / (hi - lo) * 100)


def volume_sma(volumes: Sequence[float], period: int = 20) -> float | None:
    arr = _to_array(volumes)
    if len(arr) < period:
        return None
    return float(np.mean(arr[-period:]))


def adx(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> dict[str, float | None]:
    h = _to_array(highs)
    l = _to_array(lows)
    c = _to_array(closes)
    n = min(len(h), len(l), len(c))
    if n < period * 2:
        return {"adx": None, "plus_di": None, "minus_di": None}
    h, l, c = h[-n:], l[-n:], c[-n:]

    up = h[1:] - h[:-1]
    down = l[:-1] - l[1:]
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))

    def _smooth(x: np.ndarray, p: int) -> np.ndarray:
        out = np.empty(len(x))
        out[0] = np.sum(x[:p])
        for i in range(1, len(x)):
            out[i] = out[i - 1] - out[i - 1] / p + x[i]
        return out

    if len(tr) < period:
        return {"adx": None, "plus_di": None, "minus_di": None}

    atr_s = _smooth(tr, period)
    plus_s = _smooth(plus_dm, period)
    minus_s = _smooth(minus_dm, period)

    plus_di = 100 * plus_s / np.where(atr_s == 0, 1, atr_s)
    minus_di = 100 * minus_s / np.where(atr_s == 0, 1, atr_s)
    dx = 100 * np.abs(plus_di - minus_di) / np.where((plus_di + minus_di) == 0, 1, plus_di + minus_di)

    if len(dx) < period:
        return {"adx": None, "plus_di": float(plus_di[-1]), "minus_di": float(minus_di[-1])}

    return {
        "adx": float(np.mean(dx[-period:])),
        "plus_di": float(plus_di[-1]),
        "minus_di": float(minus_di[-1]),
    }


def vwap(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    volumes: Sequence[float],
) -> float | None:
    h = _to_array(highs)
    l = _to_array(lows)
    c = _to_array(closes)
    v = _to_array(volumes)
    n = min(len(h), len(l), len(c), len(v))
    if n < 2:
        return None
    typical = (h[-n:] + l[-n:] + c[-n:]) / 3.0
    vol = v[-n:]
    total_vol = float(np.sum(vol))
    if total_vol <= 0:
        return None
    return float(np.sum(typical * vol) / total_vol)


def swing_support_resistance(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    lookback: int = 50,
    swing: int = 3,
) -> dict[str, float | None]:
    h = _to_array(highs)
    l = _to_array(lows)
    c = _to_array(closes)
    n = min(len(h), len(l), len(c), lookback)
    if n < swing * 2 + 1:
        return {
            "support": float(np.min(l[-n:])) if n else None,
            "resistance": float(np.max(h[-n:])) if n else None,
            "nearest_support": None,
            "nearest_resistance": None,
        }
    h, l, c = h[-n:], l[-n:], c[-n:]
    price = float(c[-1])

    swing_highs: list[float] = []
    swing_lows: list[float] = []
    for i in range(swing, n - swing):
        window_h = h[i - swing : i + swing + 1]
        window_l = l[i - swing : i + swing + 1]
        if h[i] == np.max(window_h):
            swing_highs.append(float(h[i]))
        if l[i] == np.min(window_l):
            swing_lows.append(float(l[i]))

    support = float(np.min(l)) if len(l) else None
    resistance = float(np.max(h)) if len(h) else None
    if swing_lows:
        below = [x for x in swing_lows if x < price]
        support = max(below) if below else min(swing_lows)
    if swing_highs:
        above = [x for x in swing_highs if x > price]
        resistance = min(above) if above else max(swing_highs)

    return {
        "support": support,
        "resistance": resistance,
        "nearest_support": support,
        "nearest_resistance": resistance,
    }


def trend_direction(
    closes: Sequence[float],
    ema_fast: int = 9,
    ema_mid: int = 21,
    ema_slow: int = 50,
) -> dict[str, Any]:
    c = _to_array(closes)
    e9 = ema(c, ema_fast)
    e21 = ema(c, ema_mid)
    e50 = ema(c, ema_slow)
    e200 = ema(c, 200) if len(c) >= 200 else None
    price = float(c[-1]) if len(c) else None

    direction = "neutral"
    strength = 0.0
    if e9 is not None and e21 is not None and e50 is not None and price is not None:
        if price > e9 > e21 > e50:
            direction = "bullish"
            strength = 0.7
            if e200 is not None and price > e200:
                strength = 0.9
        elif price < e9 < e21 < e50:
            direction = "bearish"
            strength = 0.7
            if e200 is not None and price < e200:
                strength = 0.9
        elif price > e50:
            direction = "bullish"
            strength = 0.4
        elif price < e50:
            direction = "bearish"
            strength = 0.4

    return {
        "direction": direction,
        "strength": strength,
        "ema9": e9,
        "ema21": e21,
        "ema50": e50,
        "ema200": e200,
        "price": price,
    }
